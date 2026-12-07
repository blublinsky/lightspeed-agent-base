"""Test release preparation without touching a remote branch or GitHub."""

import runpy
import tomllib
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "prepare-release.py"


@pytest.mark.parametrize(
    ("current", "requested", "expected"),
    [("0.2.3", "", "0.2.4"), ("0.2.9", "0.3.0", "0.3.0"), ("1.9.9", "2.0.0", "2.0.0")],
)
def test_next_version(current: str, requested: str, expected: str) -> None:
    assert runpy.run_path(str(SCRIPT))["next_version"](current, requested) == expected


@pytest.mark.parametrize("requested", ["0.2.3", "0.2.2", "v0.3.0", "0.3.0rc1", "00.3.0"])
def test_rejects_old_or_nonstable_versions(requested: str) -> None:
    with pytest.raises(ValueError, match=r"stable version|greater than"):
        runpy.run_path(str(SCRIPT))["next_version"]("0.2.3", requested)


@pytest.mark.parametrize("already_exists", [None, "tag", "pr"])
def test_prepare_release_uses_upstream_version_and_only_pushes_release_branch(
    monkeypatch: pytest.MonkeyPatch, already_exists: str | None
) -> None:
    main = runpy.run_path(str(SCRIPT))["main"]
    invocations: list[tuple[str, ...]] = []

    def fake_run(*args: str, cwd: Path | None = None, capture: bool = False) -> str:
        invocations.append(args)
        if args[:2] == ("git", "remote"):
            assert capture
            return "git@github.com:someone/lightspeed-agent-base.git"
        if args[:2] == ("git", "clone"):
            assert args[-2] == "https://github.com/openshift/lightspeed-agent-base.git"
            (Path(args[-1]) / "pyproject.toml").write_text(
                '[project]\nversion = "0.2.3"\n', encoding="utf-8"
            )
        if args[:2] == ("git", "ls-remote") and already_exists == "tag":
            return "refs/tags/v0.2.4"
        if args[:3] == ("gh", "pr", "list") and already_exists == "pr":
            return "https://github.com/openshift/lightspeed-agent-base/pull/1"
        if args == ("uv", "lock"):
            assert cwd is not None
            with (cwd / "pyproject.toml").open("rb") as project:
                assert tomllib.load(project)["project"]["version"] == "0.2.4"
        return ""

    monkeypatch.delenv("RELEASE_VERSION", raising=False)
    monkeypatch.setitem(main.__globals__, "run", fake_run)
    if already_exists:
        with pytest.raises(ValueError, match="already"):
            main()
        assert not any(args[:2] == ("git", "push") for args in invocations)
    else:
        main()
        push = next(args for args in invocations if args[:2] == ("git", "push"))
        assert push[-1] == "HEAD:refs/heads/release/v0.2.4"
        pr = next(args for args in invocations if args[:3] == ("gh", "pr", "create"))
        assert pr[pr.index("--head") + 1] == "someone:release/v0.2.4"
