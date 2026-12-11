"""Tests for request-scoped human responses."""

import asyncio

import pytest

from lightspeed_agent_core.interaction.pending_response import (
    InMemoryPendingResponseStore,
    ResponseSetResult,
)


def test_resolve_once_and_preserve_false() -> None:
    async def scenario() -> None:
        store = InMemoryPendingResponseStore[bool]()
        store.register(request_id="id", owner_id="owner")
        with pytest.raises(ValueError, match="already registered"):
            store.register(request_id="id", owner_id="other")
        assert store.resolve(request_id="id", owner_id="other", response=True) == (
            ResponseSetResult.NOT_FOUND
        )
        assert store.resolve(request_id="id", owner_id="owner", response=False) == (
            ResponseSetResult.APPLIED
        )
        assert store.resolve(request_id="id", owner_id="owner", response=True) == (
            ResponseSetResult.ALREADY_RESOLVED
        )
        assert await store.wait(request_id="id", timeout_seconds=1) is False
        with pytest.raises(KeyError):
            await store.wait(request_id="id", timeout_seconds=1)

    asyncio.run(scenario())


@pytest.mark.parametrize("cancel", [False, True])
def test_wait_cleans_up_on_timeout_or_cancellation(*, cancel: bool) -> None:
    async def scenario() -> None:
        store = InMemoryPendingResponseStore[str]()
        store.register(request_id="id", owner_id="owner")
        task = asyncio.create_task(store.wait(request_id="id", timeout_seconds=10 if cancel else 0))
        if cancel:
            await asyncio.sleep(0)
            task.cancel()
        with pytest.raises(asyncio.CancelledError if cancel else TimeoutError):
            await task
        assert store.resolve(request_id="id", owner_id="owner", response="continue") == (
            ResponseSetResult.NOT_FOUND
        )

    asyncio.run(scenario())
