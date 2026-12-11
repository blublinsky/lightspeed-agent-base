"""Live provider smoke tests through the public core executor, without a host."""

import asyncio
import json
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator, validate

from lightspeed_agent_core.execution_types import (
    ProviderQueryOptions,
    ResultEvent,
    StreamTextEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from lightspeed_agent_core.executor import AgentExecutor
from lightspeed_agent_core.providers.deepagents import DeepAgentsFilesystemPolicy
from lightspeed_agent_core.providers.model_router import ResolvedModelRoute


@pytest.mark.asyncio
async def test_chat_streams_real_model_response(
    route: ResolvedModelRoute, filesystem: DeepAgentsFilesystemPolicy, tmp_path: Path
) -> None:
    executor = AgentExecutor(model_route=route, mode="chat", filesystem=filesystem)
    request = ProviderQueryOptions(
        prompt="Reply with exactly CORE_CHAT_OK and nothing else.",
        system_prompt="Follow the requested output format. Do not use tools.",
        max_turns=20,
        cwd=str(tmp_path),
    )
    async with (
        asyncio.timeout(90),
        aclosing(executor.streaming_query(request=request, streaming=True)) as stream,
    ):
        events = [event async for event in stream]
    assert not any(isinstance(event, (ToolCallEvent, ToolResultEvent)) for event in events)
    terminal = events[-1]
    assert isinstance(terminal, ResultEvent)
    assert terminal.type == "result"
    assert sum(isinstance(event, ResultEvent) for event in events) == 1
    deltas = [event.text for event in events[:-1] if isinstance(event, StreamTextEvent)]
    assert all(event.type == "text" for event in events if isinstance(event, StreamTextEvent))
    assert deltas
    assert "".join(deltas).strip() == terminal.text.strip() == "CORE_CHAT_OK"
    assert terminal.input_tokens
    assert terminal.output_tokens


@pytest.mark.asyncio
async def test_batch_converts_schema_and_shapes_plain_text_draft(
    route: ResolvedModelRoute, filesystem: DeepAgentsFilesystemPolicy, tmp_path: Path
) -> None:
    translate_schema = (
        Mock(wraps=route.translate_output_schema) if route.translate_output_schema else None
    )
    executor = AgentExecutor(
        model_route=replace(route, translate_output_schema=translate_schema),
        mode="batch",
        filesystem=filesystem,
    )
    schema = {
        "type": "object",
        "properties": {
            "checks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "count": {"type": "integer"},
                        "passed": {"type": "boolean"},
                    },
                    "required": ["name", "count", "passed"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["checks"],
        "additionalProperties": False,
    }
    request = ProviderQueryOptions(
        prompt='In one sentence, say that the check "ready_probe_731" passed with count 3.',
        system_prompt="Report the requested facts accurately.",
        max_turns=20,
        cwd=str(tmp_path),
        output_schema=schema,
        tool_output_inspection_enabled=False,
    )
    drafts = []

    def observe(event: object) -> None:
        if isinstance(event, StreamTextEvent):
            drafts.append(event.text)

    async with asyncio.timeout(90):
        terminal = await executor.batch_query(request=request, on_event=observe)
    assert drafts
    try:
        draft = json.loads("".join(drafts))
    except json.JSONDecodeError:
        pass
    else:
        assert not Draft202012Validator(schema).is_valid(draft), "Draft bypassed shaping"
    if translate_schema is not None:
        translate_schema.assert_called_once()
    output = json.loads(terminal.text)
    validate(instance=output, schema=schema)
    assert output == {"checks": [{"name": "ready_probe_731", "count": 3, "passed": True}]}
    assert terminal.input_tokens
    assert terminal.output_tokens
