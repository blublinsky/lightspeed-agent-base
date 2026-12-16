# Lightspeed Agent Base

Read [ARCHITECTURE.md](ARCHITECTURE.md) before changing execution contracts or
adding a provider. Keep changes focused; reuse existing interfaces rather than
adding wrappers to preserve obsolete call patterns.

## Quick commands

The repo uses Python 3.12 and `uv`.

```bash
make help      # List all targets
make install   # Install locked runtime and development dependencies
make test      # Run unit tests
make verify    # Check formatting, lint, and types
make format    # Apply formatting and safe lint fixes
make lock      # Refresh uv.lock after dependency changes
```

Codecov uploads run only in supported Prow jobs with repository credentials.
Local tests do not upload. Never put credentials in code, fixtures, or logs.

## Code conventions

- Keep `src/lightspeed_agent_core` independent of host packages and deployment
  configuration. Accept explicit host policy and already-admitted connections.
- Keep optional SDK imports in the provider methods or narrow helpers that use
  them. Add routing and model construction under `providers/`, not to a host.
- Keep execution mode separate from event consumption. Chat rejects output
  schemas; batch preserves optional final shaping and validation.
- Use the existing event dataclasses and preserve event order, terminal usage,
  cancellation, and resource cleanup. Avoid a second stream collector.
- Keep TLS verification enabled and avoid logging credentials, raw rejected
  tool output, or sensitive provider payloads.
- When changing dependencies, update `pyproject.toml` and `uv.lock` together.
  Keep Kubernetes, container builds, and host-specific CI out of the library.

## Testing conventions

- Place core unit tests under `tests/unit/`. Use scripted models or mocked
  SDK/network boundaries; unit tests must not require live credentials.
- Reuse the small test helpers in `tests/helpers.py` and fixtures in
  `tests/conftest.py`. Do not import test support from downstream repos.
- Prefer tests of observable events, terminal results, and resource cleanup
  over assertions about private SDK implementation details. Run `make test`
  and `make verify` before submitting code changes.

## Versioning and releases

Do not change the package version, create tags, or publish artifacts unless
explicitly asked. Release targets (`make publish`, `make publish-pypi`, and
`make publish-pypi-from-quay`) are documented in [RELEASING.md](RELEASING.md).

## Git and PR workflow

Work on a topic branch in your fork and open the PR against
`openshift/lightspeed-agent-base:main`. In the fork-based checkout, `origin`
points at the fork and `upstream` points at OpenShift. Do not push directly to
upstream `main`. Prefix the PR title and commit subject with the Jira reference
when applicable (for example, `OLS-XXXX: Describe the change`).
