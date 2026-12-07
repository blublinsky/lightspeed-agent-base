"""Publish a verified sdist to its existing upstream tag via a GitHub draft."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO = "openshift/lightspeed-agent-base"
API = f"https://api.github.com/repos/{REPO}"


def request(
    url: str,
    *,
    data: bytes | None = None,
    method: str = "GET",
    content_type: str = "application/json",
    accept: str = "application/vnd.github+json",
) -> bytes:
    """Call GitHub without forwarding authorization on an asset download redirect."""
    if not url.startswith((f"{API}/", f"https://uploads.github.com/repos/{REPO}/")):
        raise ValueError("Unexpected GitHub API URL")
    req = Request(  # noqa: S310
        url, data=data, method=method, headers={"Accept": accept, "Content-Type": content_type}
    )
    req.add_unredirected_header("Authorization", f"Bearer {os.environ['GH_TOKEN']}")
    with urlopen(req, timeout=60) as response:  # noqa: S310
        return response.read()


def find_release(tag: str) -> dict | None:
    """Find an existing release, including drafts omitted by GitHub's tag lookup."""
    page = 1
    matches = []
    while True:
        releases = json.loads(request(f"{API}/releases?per_page=100&page={page}"))
        matches.extend(release for release in releases if release["tag_name"] == tag)
        if len(releases) < 100:
            break
        page += 1
    if len(matches) > 1:
        raise ValueError(f"Multiple releases found for {tag}; refusing to pick a draft")
    return matches[0] if matches else None


def main(tag: str, commit: str, archive: Path) -> None:
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Expected a vMAJOR.MINOR.PATCH release tag")
    if archive.name != f"lightspeed_agent_base-{tag[1:]}.tar.gz":
        raise ValueError("Archive does not match release tag")
    ref = json.loads(request(f"{API}/git/ref/tags/{tag}"))["object"]
    while ref["type"] == "tag":
        ref = json.loads(request(f"{API}/git/tags/{ref['sha']}"))["object"]
    if ref["type"] != "commit" or ref["sha"] != commit:
        raise ValueError("Upstream release tag no longer points at the verified commit")
    payload = archive.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    expected = {
        archive.name: (payload, "application/gzip"),
        archive.name + ".sha256": (f"{digest}  {archive.name}\n".encode(), "text/plain"),
    }
    release = find_release(tag)
    if release is None:
        release = json.loads(
            request(
                f"{API}/releases",
                method="POST",
                data=json.dumps({"tag_name": tag, "name": tag, "draft": True}).encode(),
            )
        )
    seen: set[str] = set()
    verified: set[str] = set()
    empty_uploads: list[str] = []
    for asset in release["assets"]:
        name = asset["name"]
        if name not in expected or name in seen:
            raise ValueError(f"Unexpected asset on {tag}: {name}; inspect the release")
        seen.add(name)
        if release["draft"] and asset["state"] == "starter" and asset["size"] == 0:
            empty_uploads.append(asset["url"])
            continue
        if asset["state"] != "uploaded":
            raise ValueError(f"Unexpected asset on {tag}: {name}; inspect the release")
        downloaded = request(asset["url"], accept="application/octet-stream")
        if hashlib.sha256(downloaded).digest() != hashlib.sha256(expected[name][0]).digest():
            raise ValueError(f"Existing asset checksum mismatch: {name}; refusing to replace it")
        verified.add(name)

    missing = expected.keys() - verified
    if not release["draft"]:
        if missing:
            raise ValueError(f"Published release {tag} is missing expected assets")
        print(f"Already published and verified: {release['html_url']}")
        return

    # GitHub can leave an empty starter asset after a failed upload.
    for url in empty_uploads:
        request(url, method="DELETE")

    upload_url = release["upload_url"].split("{", 1)[0]
    for name, (data, media_type) in expected.items():
        if name not in missing:
            continue
        asset = json.loads(
            request(f"{upload_url}?name={name}", method="POST", data=data, content_type=media_type)
        )
        downloaded = request(asset["url"], accept="application/octet-stream")
        if hashlib.sha256(downloaded).digest() != hashlib.sha256(data).digest():
            raise ValueError(f"Uploaded asset checksum mismatch: {name}")
    published = json.loads(
        request(f"{API}/releases/{release['id']}", method="PATCH", data=b'{"draft":false}')
    )
    print(f"Published {published['html_url']}")
    print(f"SHA-256: {digest}")


if __name__ == "__main__":
    try:
        main(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
    except HTTPError as exc:
        raise SystemExit(f"GitHub release API returned HTTP {exc.code}") from None
