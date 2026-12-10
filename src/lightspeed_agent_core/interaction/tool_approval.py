"""Pre-execution tool approval policy for chat, not batch."""

from enum import StrEnum


class ApprovalType(StrEnum):
    """Configured approval strategy for streaming chat."""

    NEVER = "never"
    ALWAYS = "always"
    TOOL_ANNOTATIONS = "tool_annotations"


class ToolApprovalDecision(StrEnum):
    """Whether chat may execute a tool or must ask the user first."""

    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


def check_tool_approval(
    *,
    streaming: bool,
    approval_type: ApprovalType | str,
    tool_annotation: dict[str, object] | None = None,
) -> ToolApprovalDecision:
    """Decide whether a chat tool may run, without creating pending state."""
    annotations = tool_annotation or {}
    nested = annotations.get("annotations")
    if isinstance(nested, dict):
        annotations = nested
    # Missing hints and truthy non-booleans do not declare a tool read-only.
    read_only = annotations.get("readOnlyHint") is True

    # /query cannot pause for approval. Enforce read-only even when the
    # streaming approval strategy is disabled; never ask or queue a decision.
    if not streaming:
        return ToolApprovalDecision.ALLOW if read_only else ToolApprovalDecision.DENY

    # Streaming can ask before execution. ALWAYS also asks for read-only
    # tools; TOOL_ANNOTATIONS only exempts tools explicitly marked read-only.
    if approval_type == ApprovalType.ALWAYS or (
        approval_type != ApprovalType.NEVER and not read_only
    ):
        return ToolApprovalDecision.REQUIRE_APPROVAL
    # Preserve the existing streaming behavior for disabled or unknown strategies.
    return ToolApprovalDecision.ALLOW
