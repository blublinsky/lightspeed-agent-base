"""Chat approval policy across request modes."""

import pytest

from lightspeed_agent_core.interaction.tool_approval import (
    ApprovalType,
    ToolApprovalDecision,
    check_tool_approval,
)


@pytest.mark.parametrize("strategy", [*ApprovalType, "unknown"])
@pytest.mark.parametrize(
    ("annotation", "read_only"),
    [
        (None, False),
        ({"readOnlyHint": False}, False),
        ({"readOnlyHint": "true"}, False),
        ({"readOnlyHint": 1}, False),
        ({"readOnlyHint": True}, True),
        ({"annotations": {"readOnlyHint": True}}, True),
        ({"readOnlyHint": True, "annotations": {}}, False),
    ],
)
def test_chat_policy(
    strategy: ApprovalType | str, annotation: dict[str, object] | None, *, read_only: bool
) -> None:
    assert check_tool_approval(
        streaming=False, approval_type=strategy, tool_annotation=annotation
    ) == (ToolApprovalDecision.ALLOW if read_only else ToolApprovalDecision.DENY)

    requires_approval = strategy == ApprovalType.ALWAYS or (
        strategy != ApprovalType.NEVER and not read_only
    )
    assert check_tool_approval(
        streaming=True, approval_type=strategy, tool_annotation=annotation
    ) == (
        ToolApprovalDecision.REQUIRE_APPROVAL if requires_approval else ToolApprovalDecision.ALLOW
    )


@pytest.mark.parametrize("annotation", [{}, {"readOnlyHint": True}, {"readOnlyHint": False}])
def test_unknown_strategy_uses_annotation_default(annotation: dict[str, bool]) -> None:
    assert check_tool_approval(
        streaming=True, approval_type="alway", tool_annotation=annotation
    ) == check_tool_approval(
        streaming=True, approval_type=ApprovalType.TOOL_ANNOTATIONS, tool_annotation=annotation
    )
