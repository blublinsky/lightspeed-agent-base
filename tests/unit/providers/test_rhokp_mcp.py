"""Contract tests for the host-independent RHOKP adapter."""

import json
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import ToolMessage

from lightspeed_agent_core.providers.rhokp_mcp import get_openshift_docs_tool


@pytest.mark.asyncio
async def test_search_preserves_filters_citations_and_tool_name() -> None:
    entry = {"title": "Virtualization", "online_source_url": "https://example.org/docs"}
    remote = AsyncMock()
    remote.ainvoke.return_value = {"results": [entry, entry]}
    tool = get_openshift_docs_tool(
        search_tool=remote, cluster_version="4.19.0", rosa_product=" rosa ", max_results=12
    )
    message = await tool.ainvoke(
        {"type": "tool_call", "name": "search", "id": "docs", "args": {"query": "live migration"}}
    )
    assert isinstance(message, ToolMessage)
    assert message.tool_call_id == "docs"
    blocks, artifact = message.content, message.artifact
    remote.ainvoke.assert_awaited_once_with(
        {
            "query": "live migration",
            "products": [
                {"product": "openshift_container_platform", "versions": ["4.19"]},
                {"product": "rosa", "versions": ["4.19"]},
            ],
            "rows": 12,
        }
    )
    assert json.loads(blocks[0]["text"])["results"][0]["docs_url"] == entry["online_source_url"]
    assert artifact["referenced_documents"] == [
        {"text": "", "doc_url": entry["online_source_url"], "doc_title": "Virtualization"}
    ]
    assert tool.name == "search"
    assert tool.metadata == {"annotations": {"readOnlyHint": True}}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("version", "detail"),
    [("invalid", "cluster_version_unavailable"), ("4.19", "mcp_search_failed")],
)
async def test_search_fails_closed(version: str, detail: str) -> None:
    remote = AsyncMock()
    remote.ainvoke.side_effect = RuntimeError("search failed")
    tool = get_openshift_docs_tool(search_tool=remote, cluster_version=version, max_results=12)
    message = await tool.ainvoke(
        {"type": "tool_call", "name": "search", "id": "docs", "args": {"query": "migration"}}
    )
    assert isinstance(message, ToolMessage)
    assert message.artifact == {}
    blocks = message.content
    assert json.loads(blocks[0]["text"]) == {
        "error": "documentation_search_failed",
        "detail": detail,
    }
    assert remote.ainvoke.await_count == (1 if version == "4.19" else 0)
