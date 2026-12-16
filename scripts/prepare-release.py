#!/usr/bin/env python3
"""Open a version-bump PR without modifying the caller's checkout."""

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

REPO = "openshift/lightspeed-agent-base"


def version_parts(version: str) -> tuple[int, int, int]:
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Expected a stable version in MAJOR.MINOR.PATCH format")
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def latest_pypi_version() -> str:
    """Return the highest stable version with a published PyPI file."""
    with urlopen("https://pypi.org/pypi/lightspeed-agent-base/json", timeout=15) as response:
        releases = json.load(response)["releases"]
    stable = []
    for version, files in releases.items():
        if not files:
            continue
        try:
            stable.append(version_parts(version))
        except ValueError:
            continue
    if not stable:
        raise ValueError("No published stable PyPI releases found")
    return ".".join(map(str, max(stable)))


def next_version(current: str, requested: str) -> str:
    major, minor, patch = version_parts(current)
    version = requested or f"{major}.{minor}.{patch + 1}"
    if version_parts(version) <= (major, minor, patch):
        raise ValueError(f"Release version must be greater than {current}")
    return version


def run(*args: str, cwd: Path | None = None, capture: bool = False) -> str:
    process = subprocess.run(  # noqa: S603
        args, cwd=cwd, text=True, check=True, stdout=subprocess.PIPE if capture else None
    )
    return process.stdout.strip() if capture else ""


def main() -> None:
    upstream = f"https://github.com/{REPO}.git"
    origin = run("git", "remote", "get-url", "--push", "origin", capture=True)
    remote = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([A-Za-z0-9-]+)/lightspeed-agent-base(?:\.git)?",
        origin,
    )
    if remote is None:
        raise ValueError("Set origin to upstream or your GitHub lightspeed-agent-base fork")
    owner = remote.group(1)
    with TemporaryDirectory() as temp:
        checkout = Path(temp)
        run("git", "clone", "--quiet", "--depth=1", "--branch", "main", upstream, temp)
        project = checkout / "pyproject.toml"
        before = project.read_text(encoding="utf-8")
        current = tomllib.loads(before)["project"]["version"]
        version = next_version(latest_pypi_version(), os.environ.get("RELEASE_VERSION", ""))
        if version == current:
            raise ValueError(f"Project version is already {version}; use an explicit version bump")
        tag = f"v{version}"
        branch = f"release/{tag}"
        if run(
            "gh",
            "pr",
            "list",
            "--repo",
            REPO,
            "--head",
            branch,
            "--json",
            "url",
            "--jq",
            ".[].url",
            capture=True,
        ):
            raise ValueError(f"A release PR for {tag} is already open")
        old, new = f'version = "{current}"', f'version = "{version}"'
        if before.count(old) != 1:
            raise ValueError("Could not uniquely locate project.version")
        after = before.replace(old, new, 1)
        if tomllib.loads(after)["project"]["version"] != version:
            raise ValueError("project.version did not change")
        print(f"Preparing {current} → {version}", flush=True)
        project.write_text(after, encoding="utf-8")
        run("uv", "lock", cwd=checkout)
        run("git", "switch", "-c", branch, cwd=checkout)
        run("git", "add", "--", "pyproject.toml", "uv.lock", cwd=checkout)
        run("git", "commit", "-m", f"Release {tag}", cwd=checkout)
        run("git", "push", "--", origin, f"HEAD:refs/heads/{branch}", cwd=checkout)
        head = branch if owner.lower() == "openshift" else f"{owner}:{branch}"
        run(
            "gh",
            "pr",
            "create",
            "--repo",
            REPO,
            "--base",
            "main",
            "--head",
            head,
            "--title",
            f"Release {tag}",
            "--body",
            f"Bump the package version to {version}.",
            cwd=checkout,
        )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError, OSError) as exc:
        raise SystemExit(f"Cannot prepare release: {exc}") from None
