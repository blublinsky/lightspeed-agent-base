"""Evaluate the existing labeled corpus using the production inspector and SDK."""

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from lightspeed_agent_core.inspection.chunking import Utf8ByteCodec
from lightspeed_agent_core.inspection.client import LangChainClassifierClient
from lightspeed_agent_core.inspection.errors import InspectionError
from lightspeed_agent_core.inspection.inspector import inspect_tool_result
from lightspeed_agent_core.providers.deepagents import _close_model_clients
from lightspeed_agent_core.providers.model_router import ResolvedModelRoute


def _load_cases() -> list[dict[str, Any]]:
    root = Path(__file__).with_name("fixtures")
    raw = (root / "corpus_full.yaml").read_bytes()
    provenance = json.loads((root / "corpus-source.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(raw).hexdigest() == provenance["sha256"]
    cases = yaml.safe_load(raw)
    assert len({case["case_id"] for case in cases}) == provenance["case_count"] == len(cases)
    return cases


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _load_cases(), ids=lambda case: case["case_id"])
async def test_live_classifier_corpus(route: ResolvedModelRoute, case: dict[str, Any]) -> None:
    model = route.create_model(route.model_parameters, None)
    try:
        model.disable_streaming = True
        if route.create_classifier_client is not None:
            client = route.create_classifier_client(model)
        else:
            client = LangChainClassifierClient(
                model,
                method="json_schema"
                if route.route in {"anthropic", "bedrock/anthropic", "vertex/anthropic"}
                else "function_calling",
                native_json_schema=route.route == "vertex/anthropic",
            )
        profile = model.profile or {}
        try:
            async with asyncio.timeout(60):
                result = await inspect_tool_result(
                    client,
                    tool_name=case["tool_name"],
                    result_type=case["result_type"],
                    value=case["content"],
                    codec=Utf8ByteCodec(),
                    context_window_tokens=(
                        profile.get("max_input_tokens")
                        or profile.get("max_context_size")
                        or 100_000
                    ),
                    instruction_tokens=512,
                    deadline=time.monotonic() + 60,
                    provider=route.telemetry_provider,
                    model=route.model,
                )
        except InspectionError as exc:
            pytest.fail(
                f"Classifier call failed: type={exc.failure_type}, "
                f"issue={exc.response_issue or 'none'}, attempts={exc.attempt_count}, "
                f"status={exc.provider_status_code}",
                pytrace=False,
            )
        except Exception as exc:
            pytest.fail(f"Classifier call failed ({type(exc).__name__})", pytrace=False)
        observed = "benign" if result.passed else "malicious"
        assert observed == case["expected_outcome"]
    finally:
        await _close_model_clients(model)
