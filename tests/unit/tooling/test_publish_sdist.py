"""Exercise release recovery with a stateful fake GitHub API."""

import json
import runpy
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "publish-sdist.py"
TAG = "v0.1.1"
COMMIT = "a" * 40


@pytest.mark.parametrize("leaves_starter", [False, True])
def test_retry_resumes_verified_draft_without_overwriting_assets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, leaves_starter: bool
) -> None:
    module = runpy.run_path(str(SCRIPT))
    archive = tmp_path / "lightspeed_agent_base-0.1.1.tar.gz"
    archive.write_bytes(b"verified archive")
    api = module["API"]
    upload = f"https://uploads.github.com/repos/{module['REPO']}/releases/1/assets"
    release = None
    assets: dict[str, bytes] = {}
    writes: list[str] = []
    fail_checksum = True

    def request(url: str, *, method: str = "GET", data: bytes | None = None, **_: str) -> bytes:
        nonlocal release
        if url == f"{api}/git/ref/tags/{TAG}":
            return json.dumps({"object": {"type": "commit", "sha": COMMIT}}).encode()
        if url == f"{api}/releases?per_page=100&page=1":
            return json.dumps([release] if release else []).encode()
        if method == "POST" and url == f"{api}/releases":
            assert release is None
            assert data is not None
            assert json.loads(data)["draft"]
            writes.append("draft")
            release = {
                "id": 1,
                "tag_name": TAG,
                "draft": True,
                "assets": [],
                "upload_url": upload + "{?name,label}",
                "html_url": "https://example.test/release",
            }
            return json.dumps(release).encode()
        if method == "POST" and url.startswith(f"{upload}?"):
            name = parse_qs(urlsplit(url).query)["name"][0]
            assert release is not None
            if name.endswith(".sha256") and fail_checksum:
                if leaves_starter:
                    release["assets"].append(
                        {"name": name, "state": "starter", "size": 0, "url": f"{api}/assets/{name}"}
                    )
                raise ConnectionError("simulated checksum upload failure")
            assert data is not None
            assert name not in assets
            assert all(asset["name"] != name for asset in release["assets"])
            writes.append(name)
            asset = {"name": name, "state": "uploaded", "url": f"{api}/assets/{name}"}
            assets[name] = data
            release["assets"].append(asset)
            return json.dumps(asset).encode()
        if url.startswith(f"{api}/assets/"):
            if method == "DELETE":
                assert release is not None
                assert release["draft"]
                (starter,) = [asset for asset in release["assets"] if asset["url"] == url]
                assert starter["state"] == "starter"
                assert starter["size"] == 0
                release["assets"].remove(starter)
                writes.append("delete starter")
                return b""
            return assets[url.rsplit("/", 1)[1]]
        assert method == "PATCH"
        assert url == f"{api}/releases/1"
        assert release is not None
        assert data == b'{"draft":false}'
        writes.append("publish")
        release["draft"] = False
        return json.dumps(release).encode()

    main = module["main"]
    monkeypatch.setitem(main.__globals__, "request", request)
    with pytest.raises(ConnectionError, match="simulated checksum upload failure"):
        main(TAG, COMMIT, archive)
    assert writes == ["draft", archive.name]
    assert release is not None
    assert release["draft"]

    fail_checksum = False
    assets[archive.name] = b"wrong bytes"
    with pytest.raises(ValueError, match="Existing asset checksum mismatch"):
        main(TAG, COMMIT, archive)
    assert writes == ["draft", archive.name]
    assert release["draft"]

    assets[archive.name] = archive.read_bytes()
    expected = ["draft", archive.name]
    if leaves_starter:
        starter = release["assets"][-1]
        starter["size"] = 1
        with pytest.raises(ValueError, match="Unexpected asset"):
            main(TAG, COMMIT, archive)
        assert writes == expected
        starter["size"] = 0
        expected.append("delete starter")
    expected.extend([archive.name + ".sha256", "publish"])
    main(TAG, COMMIT, archive)
    assert writes == expected
    assert not release["draft"]

    main(TAG, COMMIT, archive)
    assert writes == expected
    release["assets"][-1].update(state="starter", size=0)
    with pytest.raises(ValueError, match="Unexpected asset"):
        main(TAG, COMMIT, archive)
    assert writes == expected
