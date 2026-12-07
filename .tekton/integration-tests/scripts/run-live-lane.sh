#!/usr/bin/env bash
set -euo pipefail
report="${1:?JUnit path is required}"
source .tekton/integration-tests/scripts/configure-provider.sh
configure_provider "$E2E_SCENARIO"
source tests/e2e/config.env
export MANTLE_OPENAI_MODEL="${MANTLE_OPENAI_MODEL:-openai.gpt-6-luna}"
export E2E_MODEL="${!MODEL_VARIABLE:?Sandbox model setting is missing}"
uv sync --locked --extra dev
rm -f -- "$report"
uv run --offline --no-sync pytest -q --tb=no tests/e2e --ignore=tests/e2e/test_live_skills.py \
    --junitxml="$report"
python3 - "$report" <<'CHECK_LIVE_REPORT'
import sys
from pathlib import Path
from xml.etree import ElementTree

report = Path(sys.argv[1])
try:
    root = ElementTree.parse(report).getroot()
except (OSError, ElementTree.ParseError) as exc:
    sys.exit(f"Cannot verify live JUnit report: {exc}")
if not any(case.find('skipped') is None for case in root.iter('testcase')):
    sys.exit("No live tests executed; the lane may be misconfigured")
CHECK_LIVE_REPORT
