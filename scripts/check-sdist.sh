#!/usr/bin/env bash
# Build and smoke-test the source distribution without a checkout on sys.path.
set -euo pipefail

uv_bin="${1:-uv}"
output_dir="${2:-dist}"
work_dir=$(mktemp -d)
trap 'rm -rf -- "$work_dir"' EXIT

"$uv_bin" build --sdist --out-dir "$work_dir/artifacts"
sdists=("$work_dir"/artifacts/*.tar.gz)
if [[ ${#sdists[@]} -ne 1 || ! -f ${sdists[0]} ]]; then
    echo 'Expected exactly one source distribution' >&2
    exit 1
fi
sdist="${sdists[0]}"

# Install the exact archive in a clean environment outside the checkout.
(
    cd "$work_dir"
    "$uv_bin" venv --python 3.12 smoke
    "$uv_bin" pip install --python smoke/bin/python "$sdist"
    smoke/bin/python -I - <<'PY'
import importlib
import importlib.util

from lightspeed_agent_core.executor import AgentExecutor

assert importlib.util.find_spec("lightspeed_agentic") is None
assert callable(AgentExecutor)
for module in (
    "langchain_anthropic",
    "langchain_aws",
    "langchain_google_genai",
    "langchain_google_vertexai",
    "langchain_openai",
    "azure.identity",
    "lightspeed_agent_core.providers.models.anthropic",
    "lightspeed_agent_core.providers.models.gemini",
    "lightspeed_agent_core.providers.models.openai",
):
    importlib.import_module(module)
print("sdist smoke passed: plain install with all runtime providers")
PY
)

mkdir -p -- "$output_dir"
cp -- "$sdist" "$output_dir/"
printf 'Verified sdist: %s/%s\n' "$output_dir" "${sdist##*/}"
