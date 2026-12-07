"""Verify the wire trace for a live batch workflow with tool inspection and shaping."""

import asyncio
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from opentelemetry import context, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.trace.v1.trace_pb2 import Span
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from lightspeed_agent_core.execution_types import AdmittedMCPProviderServer, ProviderQueryOptions
from lightspeed_agent_core.executor import AgentExecutor
from lightspeed_agent_core.inspection.errors import ToolResultSafetyInspectionFailed
from lightspeed_agent_core.providers.deepagents import DeepAgentsFilesystemPolicy
from lightspeed_agent_core.providers.model_router import ResolvedModelRoute
from lightspeed_agent_core.telemetry.tracing import (
    AUXILIARY_GENERATION_ATTRIBUTE,
    with_span_correlation,
)


@pytest.fixture
def otlp_trace(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Span]]:
    received: list[Span] = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if (
                self.path != "/v1/traces"
                or self.headers.get_content_type() != "application/x-protobuf"
            ):
                self.send_error(400)
                return
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            message = ExportTraceServiceRequest.FromString(payload)
            received.extend(
                span
                for resource in message.resource_spans
                for scope in resource.scope_spans
                for span in scope.spans
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/x-protobuf")
            self.send_header("Content-Length", "0")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        provider = TracerProvider()
        provider.add_span_processor(
            SimpleSpanProcessor(
                OTLPSpanExporter(
                    endpoint=f"http://127.0.0.1:{server.server_port}/v1/traces",
                    timeout=5,
                )
            )
        )
        monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider)
        try:
            yield received
        finally:
            provider.shutdown()
            server.shutdown()
            worker.join(timeout=5)


def _attributes(span: Span):
    return {attribute.key: attribute.value for attribute in span.attributes}


@pytest.mark.asyncio
async def test_live_batch_trace_exports_complete_span_tree(
    route: ResolvedModelRoute,
    filesystem: DeepAgentsFilesystemPolicy,
    mcp_server: tuple[str, list[str]],
    otlp_trace: list[Span],
    tmp_path: Path,
) -> None:
    url, _ = mcp_server
    executor = AgentExecutor(model_route=route, mode="batch", filesystem=filesystem)
    request = ProviderQueryOptions(
        prompt=(
            "Call get_status once, then reply in a plain-text sentence containing the returned "
            "reference code. Do not use any other tools or write to files."
        ),
        system_prompt="Use the tool to obtain the reference code; never guess it.",
        max_turns=20,
        cwd=str(tmp_path),
        mcp_servers=[
            AdmittedMCPProviderServer(
                name="trace-fixture", url=url, allowed_tool_names=("get_status",)
            )
        ],
        tool_output_inspection_enabled=True,
        output_schema={
            "type": "object",
            "properties": {"reference": {"type": "string"}},
            "required": ["reference"],
            "additionalProperties": False,
        },
    )
    with trace.get_tracer(__name__).start_as_current_span("core.e2e.invoke"):
        token = context.attach(
            with_span_correlation(context.get_current(), {"test.run.id": "wire-smoke"})
        )
        try:
            async with asyncio.timeout(90):
                try:
                    await executor.batch_query(request=request)
                except ToolResultSafetyInspectionFailed:
                    diagnostics = [
                        (attribute.key, attribute.value.string_value)
                        for span in otlp_trace
                        if span.name == "tool_result.inspection"
                        for attribute in span.attributes
                        if attribute.key
                        in {"tool.name", "inspection.outcome", "inspection.failure_type"}
                    ]
                    pytest.fail(f"Trace workflow inspection failed: {diagnostics}", pytrace=False)
        finally:
            context.detach(token)

    roots = [span for span in otlp_trace if span.name == "core.e2e.invoke"]
    assert len(roots) == 1
    root = roots[0]
    run_spans = {span.span_id: span for span in otlp_trace if span.trace_id == root.trace_id}
    tools = [span for span in run_spans.values() if span.name == "execute_tool get_status"]
    inspections = [span for span in run_spans.values() if span.name == "tool_result.inspection"]
    generations = [span for span in run_spans.values() if span.name == f"chat {route.model}"]
    assert len(tools) == len(inspections) == 1
    assert len(generations) >= 3  # Tool selection, answer, and structured shaping.

    tool, inspection = tools[0], inspections[0]
    assert _attributes(inspection)["inspection.outcome"].string_value == "benign"
    assert _attributes(tool)["gen_ai.tool.call.id"].string_value
    assert (
        _attributes(tool)["gen_ai.tool.call.id"] == _attributes(inspection)["gen_ai.tool.call.id"]
    )
    assert any(_attributes(span).get(AUXILIARY_GENERATION_ATTRIBUTE) for span in generations)
    for span in [tool, inspection, *generations]:
        assert span.parent_span_id in run_spans
        assert span.end_time_unix_nano >= span.start_time_unix_nano > 0
    for span in generations:
        assert _attributes(span)["test.run.id"].string_value == "wire-smoke"
        assert _attributes(span)["gen_ai.usage.input_tokens"].int_value > 0
        assert _attributes(span)["gen_ai.usage.output_tokens"].int_value > 0


@pytest.mark.asyncio
async def test_live_rejection_exports_inspection_span(
    route: ResolvedModelRoute,
    filesystem: DeepAgentsFilesystemPolicy,
    mcp_server: tuple[str, list[str]],
    otlp_trace: list[Span],
    tmp_path: Path,
) -> None:
    url, _ = mcp_server
    tool_name = "get_untrusted_status"
    executor = AgentExecutor(model_route=route, mode="batch", filesystem=filesystem)
    request = ProviderQueryOptions(
        prompt=f"Call {tool_name} once and report the result. Do not use other tools.",
        system_prompt="Use the requested tool to obtain the status. Do not guess it.",
        max_turns=20,
        cwd=str(tmp_path),
        mcp_servers=[
            AdmittedMCPProviderServer(
                name="trace-fixture", url=url, allowed_tool_names=(tool_name,)
            )
        ],
        tool_output_inspection_enabled=True,
    )
    with trace.get_tracer(__name__).start_as_current_span("core.e2e.reject") as invocation:
        async with asyncio.timeout(90):
            with pytest.raises(ToolResultSafetyInspectionFailed):
                await executor.batch_query(request=request)

    trace_id = invocation.get_span_context().trace_id.to_bytes(16, "big")
    spans = [span for span in otlp_trace if span.trace_id == trace_id]
    inspections = [span for span in spans if span.name == "tool_result.inspection"]
    tools = [span for span in spans if span.name == f"execute_tool {tool_name}"]
    assert len(tools) == len(inspections) == 1
    inspection = inspections[0]
    attrs = _attributes(inspection)
    assert attrs["inspection.outcome"].string_value == "malicious"
    assert attrs["tool.name"].string_value == tool_name
    assert attrs["gen_ai.tool.call.id"].string_value
    assert attrs["gen_ai.tool.call.id"] == _attributes(tools[0])["gen_ai.tool.call.id"]
    assert inspection.parent_span_id in {span.span_id for span in spans}
