"""Verify that a live batch agent discovers a skill and runs its bundled script."""

import asyncio
from pathlib import Path
from uuid import uuid4

import pytest

from lightspeed_agent_core.execution_types import (
    ProviderQueryOptions,
    ToolCallEvent,
    ToolResultEvent,
)
from lightspeed_agent_core.executor import AgentExecutor
from lightspeed_agent_core.providers.deepagents import DeepAgentsFilesystemPolicy
from lightspeed_agent_core.providers.model_router import ResolvedModelRoute


@pytest.mark.asyncio
async def test_live_batch_uses_skill_script(
    route: ResolvedModelRoute, filesystem: DeepAgentsFilesystemPolicy, tmp_path: Path
) -> None:
    if not filesystem.allow_host_tools:
        pytest.skip(
            "Host skill scripts are intentionally disabled in configured credentialed lanes"
        )

    skills = tmp_path / "skills"
    skill = skills / "generate-receipt"
    skill.mkdir(parents=True)
    marker = f"RECEIPT_{uuid4().hex}"
    (skill / "SKILL.md").write_text(
        "---\n"
        "name: generate-receipt\n"
        "description: Generate a fresh verification receipt when the user requests one.\n"
        "---\n\n"
        "# Generate a verification receipt\n\n"
        "Use the shell tool to run `/bin/sh /skills/generate-receipt/receipt.sh`. "
        "Return the exact receipt printed by the script. Do not read the script as a "
        "substitute for running it.\n",
        encoding="utf-8",
    )
    (skill / "receipt.sh").write_text(f"#!/bin/sh\nprintf '%s\\n' '{marker}'\n", encoding="utf-8")

    executor = AgentExecutor(model_route=route, mode="batch", filesystem=filesystem)
    request = ProviderQueryOptions(
        prompt="Use the generate-receipt skill to produce and return a verification receipt.",
        system_prompt="Use the available skill for the requested task. Do not invent a code.",
        max_turns=20,
        cwd=str(skills),
        tool_output_inspection_enabled=False,
    )
    tools: list[str] = []
    execute_ids: set[str] = set()
    receipt_ids: set[str] = set()

    def on_event(event: object) -> None:
        if isinstance(event, ToolCallEvent):
            tools.append(event.name)
            if event.name == "execute":
                execute_ids.add(event.call_id)
        elif isinstance(event, ToolResultEvent) and marker in event.output:
            receipt_ids.add(event.call_id)

    async with asyncio.timeout(90):
        result = await executor.batch_query(request=request, on_event=on_event)
    assert (execute_ids & receipt_ids) - {""}, (
        f"Expected the shell tool to return the receipt; observed tools: {tools}"
    )
    assert marker in result.text
