# Architecture

See the [unified execution core spec](.ai/spec/what/unified-execution-core.md)
for the target library contract.

## System context

Lightspeed Agent Base is a Python library, not a service. Its distribution is
`lightspeed-agent-base`; callers import `lightspeed_agent_core`. The library
shares DeepAgents execution across chat and batch hosts without importing the
host applications.

Hosts own authentication, credential provisioning, request history and storage,
transport, and publication. The sandbox also owns Kubernetes startup, MCP
server discovery and admission, and Result CR publication. The core accepts
admitted MCP connections and explicit filesystem and shell-environment policy;
it does not decide which connections or privileges to grant.

## Internal architecture

| Module | Responsibility |
|---|---|
| `executor.py`, `execution_types.py` | Public executor, request options, and typed events |
| `providers/deepagents.py` | DeepAgents graph, SDK event mapping, tools, and final output shaping |
| `providers/model_router.py`, `providers/models/` | Resolve provider routes and construct SDK models |
| `providers/token_usage.py` | Collect and summarize model usage |
| `inspection/`, `redaction/` | Inspect and redact tool results before model use |
| `connectivity/` | TLS/client construction and generic secret reading |
| `telemetry/` | Audit, metrics, tracing helpers, and correlation |

## Execution flow

1. The host constructs `AgentExecutor` with a model family or a resolved model
   route, an execution mode, and a filesystem policy.
2. The host supplies `ProviderQueryOptions` with the prompt, system instructions,
   limits, and any admitted MCP connections. Model construction happens during
   query execution rather than executor construction.
3. The provider runs the graph and emits text, reasoning, tool, and terminal
   events. Chat rejects an output schema; batch can shape and validate the final
   response against a non-empty schema.
4. `streaming_query()` returns the async generator directly. A caller that stops
   early must close it. `batch_query()` consumes and closes its own stream,
   optionally notifies the host of each event, and returns the terminal
   `ResultEvent`. It raises `MissingResultError` if the stream ends without one.
5. The host maps the events or result to its own protocol. Core streaming events
   are not an HTTP SSE wire format.

Execution mode and consumption style are independent: mode governs schema
behavior, while the executor method controls how the caller receives events.


## Chat approval host integration

Configure `AgentExecutor` with `ChatExecutionConfig` and a host-owned `PendingResponseStore[bool]` shared with the reply handler. Pass the authenticated caller's ID as `ProviderQueryOptions.owner_id`. The stream defaults to interactive chat; pass `streaming=False` for non-interactive chat so only explicitly read-only tools can run. Batch bypasses the chat policy.

When Base yields `ApprovalRequestedEvent`, the host delivers the prompt without waiting for the stream to finish. Submit the decision separately with `submit_interaction_response(request_id=event.approval_id, owner_id=authenticated_owner_id, response=...)`, using `ToolApprovalResponse.APPROVE` or `REJECT`. `APPLIED` acknowledges submission, not approval. Close the stream if the caller disconnects. The in-memory store is local to one process and event loop; cross-replica replies require routing to the owning process or another store implementation.

Base omits internal `ContentBlockStopEvent` markers from chat streams. `ResultEvent` is the terminal event for a successfully completed chat stream. The OLS adapter consumes its result metadata and converts that terminal event to OLS's existing stream `end` event; it does not forward a separate `result` event. A failed or cancelled stream does not imply successful completion.

OLS retains the existing HTTP/SSE contract. Its adapter and shared inspection quota gate are chat cutover work, not prerequisites for using Base in batch. See the [execution spec](.ai/spec/what/unified-execution-core.md#chat-tool-approval-ols-5059) for approval and inspection invariants.

## Token budgeting and usage reporting

| Concern | Existing OLS execution | Shared Base execution |
| --- | --- | --- |
| Context budgeting | The service tracks categories such as prompt, RAG, history, skills, tool definitions, and tool results and uses those budgets during prompt preparation and tool rounds. | The host still prepares request inputs; DeepAgents manages in-run context, eviction, and summarization. Base does not recreate OLS's per-category budgeting. |
| Usage reporting | OLS passes a `GenericTokenCounter` through execution, receives its counter in `END`, and uses it for client usage reporting and quota debit. | Base collects provider-reported usage through `InvocationUsage` and returns input, output, and reasoning usage in `ResultEvent`. It also reports a main-agent peak-input count and a tool-input estimate when available. Skill reads are included in the tool estimate, not metered separately. No reported usage is not the same as zero usage. |
| Quota and auxiliary calls | The service owns the limiter and quota response. | Base's terminal totals are not a pre-dispatch quota gate. Do not assume they cover every auxiliary call: inspection uses a separate client path and does not currently report through `InvocationUsage`. Per-call usage and the host-supplied gate are tracked in [OLS-5061](https://redhat.atlassian.net/browse/OLS-5061). |

During service cutover, adapt Base usage to the existing OLS response and accounting contract. Do not reconstruct OLS's internal budget categories from the Base estimates or count the tool estimate as additional provider-reported input usage.
