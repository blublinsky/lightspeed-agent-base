"""Single-response rendezvous for human interactions."""

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class ResponseSetResult(StrEnum):
    """Outcome of submitting a response."""

    APPLIED = "applied"
    NOT_FOUND = "not_found"
    ALREADY_RESOLVED = "already_resolved"


class PendingResponseStore[T](Protocol):
    """Store a single owner-bound response per unique request ID."""

    def register(self, *, request_id: str, owner_id: str) -> None:
        """Register before publishing the request. Reject duplicate IDs."""
        ...

    def resolve(self, *, request_id: str, owner_id: str, response: T) -> ResponseSetResult:
        """Accept the first response from the request owner."""
        ...

    async def wait(self, *, request_id: str, timeout_seconds: float) -> T:
        """Wait as the sole consumer and discard the entry on exit."""
        ...

    def discard(self, *, request_id: str) -> bool:
        """Remove an entry, including when publishing failed before waiting."""
        ...


@dataclass(kw_only=True)
class _PendingResponse[T]:
    owner_id: str
    future: asyncio.Future[T]


class InMemoryPendingResponseStore[T]:
    """Pending responses shared by callers running on one event loop."""

    def __init__(self) -> None:
        self._items: dict[str, _PendingResponse[T]] = {}

    def register(self, *, request_id: str, owner_id: str) -> None:
        """Create an unresolved entry on the running loop."""
        if request_id in self._items:
            raise ValueError("Pending response ID already registered")
        self._items[request_id] = _PendingResponse(
            owner_id=owner_id, future=asyncio.get_running_loop().create_future()
        )

    def resolve(self, *, request_id: str, owner_id: str, response: T) -> ResponseSetResult:
        """Resolve once, without exposing entries to another owner."""
        pending = self._items.get(request_id)
        if pending is None or pending.owner_id != owner_id or pending.future.cancelled():
            return ResponseSetResult.NOT_FOUND
        if pending.future.done():
            return ResponseSetResult.ALREADY_RESOLVED
        pending.future.set_result(response)
        return ResponseSetResult.APPLIED

    async def wait(self, *, request_id: str, timeout_seconds: float) -> T:
        """Return the response or propagate timeout or cancellation."""
        pending = self._items[request_id]
        try:
            return await asyncio.wait_for(pending.future, timeout=timeout_seconds)
        finally:
            if self._items.get(request_id) is pending:
                self.discard(request_id=request_id)

    def discard(self, *, request_id: str) -> bool:
        """Remove an entry and wake any active waiter by cancellation."""
        pending = self._items.pop(request_id, None)
        if pending is None:
            return False
        pending.future.cancel()
        return True
