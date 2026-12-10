"""Exercise Base's approval handshake on the direct OpenAI CI lane only."""

import asyncio
import os
from contextlib import aclosing
from pathlib import Path
from typing import Literal

import pytest

from lightspeed_agent_core.execution_types import (
    AdmittedMCPProviderServer,
    ApprovalRequestedEvent,
    ProviderQueryOptions,
    StreamChunkType,
    ToolResultEvent,
)
from lightspeed_agent_core.executor import AgentExecutor, ChatExecutionConfig, ToolApprovalResponse
from lightspeed_agent_core.interaction.pending_response import (
    InMemoryPendingResponseStore,
    ResponseSetResult,
)
from lightspeed_agent_core.interaction.tool_approval import ApprovalType
from lightspeed_agent_core.providers.deepagents import DeepAgentsFilesystemPolicy
from lightspeed_agent_core.providers.model_router import ResolvedModelRoute


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["approve", "reject", "timeout"])
async def test_openai_live_tool_approval(
    route: ResolvedModelRoute,
    filesystem: DeepAgentsFilesystemPolicy,
    mcp_server: tuple[str, list[str]],
    tmp_path: Path,
    decision: Literal["approve", "reject", "timeout"],
) -> None:
    if route.route != "openai" or os.getenv("E2E_SCENARIO") not in (None, "openai-agents"):
        pytest.skip("Approval handshake runs on the direct OpenAI lane only")

    url, calls = mcp_server
    owner = "live-test-owner"
    store = InMemoryPendingResponseStore[bool]()
    executor = AgentExecutor(
        model_route=route,
        mode="chat",
        filesystem=filesystem,
        chat_config=ChatExecutionConfig(
            approval_type=ApprovalType.ALWAYS,
            approval_timeout_seconds=1 if decision == "timeout" else 15,
        ),
        approval_store=store,
    )
    request = ProviderQueryOptions(
        prompt="Call get_status once, then report the status and reference code.",
        system_prompt="Use get_status and do not guess the returned data.",
        max_turns=20,
        cwd=str(tmp_path),
        owner_id=owner,
        mcp_servers=[
            AdmittedMCPProviderServer(
                name="live-fixture", url=url, allowed_tool_names=("get_status",)
            )
        ],
        tool_output_inspection_enabled=False,
    )
    approval = None
    result = None
    async with (
        asyncio.timeout(90),
        aclosing(executor.streaming_query(request=request, streaming=True)) as stream,
    ):
        async for event in stream:
            if isinstance(event, ApprovalRequestedEvent):
                assert approval is None
                assert event.type is StreamChunkType.APPROVAL_REQUIRED
                assert event.tool_name == "get_status"
                assert event.call_id
                assert calls == []
                approval = event
                if decision != "timeout":
                    assert (
                        executor.submit_interaction_response(
                            request_id=event.approval_id,
                            owner_id=owner,
                            response=ToolApprovalResponse(decision),
                        )
                        is ResponseSetResult.APPLIED
                    )
            elif (
                isinstance(event, ToolResultEvent)
                and approval
                and event.call_id == approval.call_id
            ):
                result = event
                break

    assert approval is not None
    assert result is not None
    assert calls == (["get_status"] if decision == "approve" else [])
    if decision == "approve":
        assert "MCP_STATUS_731" in result.output
        assert result.error_type is None
    else:
        assert result.error_type == "tool_error"
    assert (
        executor.submit_interaction_response(
            request_id=approval.approval_id,
            owner_id=owner,
            response=ToolApprovalResponse.APPROVE,
        )
        is ResponseSetResult.NOT_FOUND
    )
