import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from platform_core import external_weight_download as module
from platform_core.external_weight_download import WeightDownloadError, download_weight


def _server(payload: bytes, *, etag: str | None = None, ignore_range: bool = False,
            force_range_start: int | None = None):
    state = {"requests": 0, "headers": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"] += 1
            state["headers"].append(dict(self.headers))
            start = 0
            header = self.headers.get("Range") or ""
            if header.startswith("bytes=") and header.endswith("-") and not ignore_range:
                start = int(header[6:-1] or 0)
            if force_range_start is not None:
                start = force_range_start
            body = payload[start:]
            partial = bool(start) or force_range_start is not None
            self.send_response(206 if partial else 200)
            self.send_header("Content-Length", str(len(body)))
            if etag:
                self.send_header("ETag", etag)
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def _weight(weight_id: str, payload: bytes, *, exact_sha: bool = True) -> dict:
    return {
        "weight_id": weight_id,
        "file_name": "model.pt",
        "file_size": len(payload),
        "file_sha256": hashlib.sha256(payload).hexdigest() if exact_sha else "0" * 64,
    }


def _root(data_dir, weight: dict, *, scope: str = "default"):
    key = module.content_identity(
        remote_sha256=weight.get("file_sha256"), expected_size=weight.get("file_size"),
    )
    return module.cache_root(
        data_dir=data_dir, cache_scope=scope,
        weight_id=weight["weight_id"], content_key=key,
    )


def _seed_partial(tmp_path, weight, payload, url, *, offset, total=None, etag="v1"):
    root = _root(tmp_path, weight)
    root.mkdir(parents=True, exist_ok=True)
    part = root / "weight.pt.part"
    part.write_bytes(payload[:offset])
    module._write_status(root / "weight.pt.part.json", {
        "schema": module.CHECKPOINT_SCHEMA, "weight_id": weight["weight_id"],
        "file_name": "model.pt", "url_sha256": module._url_identity(url),
        "etag": etag, "last_modified": "", "total_bytes": total or len(payload),
        "size_bytes": offset, "remote_sha256": weight.get("file_sha256") or "",
        "expected_size": len(payload),
        "content_key": module.content_identity(
            remote_sha256=weight.get("file_sha256"), expected_size=len(payload),
        ),
    })
    return root


def test_download_weight_streams_and_reuses_local_file(tmp_path):
    payload = b"model-bytes" * 1000
    server, state = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w1", payload)
    try:
        first = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
        second = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert first["status"] == "DOWNLOADED"
    assert first["remote_sha256_verified"] is True
    assert first["cache_layout"] == module.CACHE_LAYOUT_VERSION
    assert second["sha256"] == first["sha256"]
    assert second["cache_origin"] == "content"
    assert state["requests"] == 1


def test_download_weight_rejects_sha_mismatch(tmp_path):
    payload = b"wrong-content"
    server, _ = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w2", payload, exact_sha=False)
    try:
        with pytest.raises(WeightDownloadError):
            download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert not list((tmp_path / "external_weight_downloads").rglob("weight.pt"))


def test_download_weight_blocks_private_network_by_default(tmp_path):
    with pytest.raises(WeightDownloadError):
        download_weight(
            data_dir=tmp_path,
            weight={"weight_id": "w3", "file_name": "model.pt"},
            url="http://127.0.0.1/model.pt",
        )


def test_resume_requires_matching_content_range_and_if_range(tmp_path):
    payload = b"model-bytes" * 100
    server, state = _server(payload, etag="v1")
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w4", payload)
    root = _seed_partial(tmp_path, weight, payload, url, offset=400)
    try:
        result = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert result["status"] == "DOWNLOADED"
    assert (root / "weight.pt").read_bytes() == payload
    assert not (root / "weight.pt.part").exists()
    assert not (root / "weight.pt.part.json").exists()
    assert state["headers"][0]["Range"] == "bytes=400-"
    assert state["headers"][0]["If-Range"] == "v1"


def test_resume_rejects_a_range_that_does_not_start_at_the_local_offset(tmp_path):
    payload = b"model-bytes" * 100
    server, _ = _server(payload, etag="v1", force_range_start=0)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w5", payload)
    root = _seed_partial(tmp_path, weight, payload, url, offset=400)
    try:
        with pytest.raises(WeightDownloadError, match="does not start"):
            download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert not (root / "weight.pt.part").exists()
    assert not (root / "weight.pt").exists()


def test_changed_object_restarts_instead_of_appending(tmp_path):
    payload = b"model-bytes" * 100
    server, state = _server(payload, ignore_range=True)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w6", payload)
    root = _seed_partial(tmp_path, weight, payload, url, offset=400)
    try:
        result = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert result["status"] == "DOWNLOADED"
    assert (root / "weight.pt").read_bytes() == payload
    assert state["requests"] == 1


def test_partial_without_a_trusted_checkpoint_is_restarted(tmp_path):
    payload = b"model-bytes" * 100
    server, state = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w7", payload)
    root = _root(tmp_path, weight)
    root.mkdir(parents=True)
    (root / "weight.pt.part").write_bytes(payload[:400])
    try:
        result = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert result["status"] == "DOWNLOADED"
    assert (root / "weight.pt").read_bytes() == payload
    assert "Range" not in state["headers"][0]


def test_concurrent_download_of_the_same_weight_is_refused(tmp_path):
    payload = b"model-bytes" * 100
    server, _ = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w8", payload)
    root = _root(tmp_path, weight)
    root.mkdir(parents=True)
    (root / "download.lock").write_text("other", encoding="utf-8")
    try:
        with pytest.raises(WeightDownloadError, match="already in progress"):
            download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()


def test_changed_remote_digest_keeps_the_older_file_untouched(tmp_path):
    """A new remote SHA must never overwrite or delete the previous content."""
    old_payload = b"old-model-bytes" * 100
    new_payload = b"new-model-bytes" * 100
    server, state = _server(new_payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    old_weight = _weight("w9", old_payload)
    old_root = _root(tmp_path, old_weight)
    old_root.mkdir(parents=True)
    (old_root / "weight.pt").write_bytes(old_payload)
    new_weight = _weight("w9", new_payload)
    try:
        result = download_weight(data_dir=tmp_path, weight=new_weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    new_root = _root(tmp_path, new_weight)
    assert new_root != old_root
    assert (old_root / "weight.pt").read_bytes() == old_payload
    assert (new_root / "weight.pt").read_bytes() == new_payload
    assert result["path"] == str(new_root / "weight.pt")
    assert state["requests"] == 1


def test_legacy_single_path_cache_is_reused_without_downloading(tmp_path):
    payload = b"legacy-model-bytes" * 100
    server, state = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w10", payload)
    legacy = tmp_path / "external_weight_downloads" / "w10"
    legacy.mkdir(parents=True)
    (legacy / "weight.pt").write_bytes(payload)
    try:
        result = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert result["cache_origin"] == "legacy"
    assert result["path"] == str(legacy / "weight.pt")
    assert state["requests"] == 0
    assert (legacy / "weight.pt").read_bytes() == payload


def test_legacy_cache_of_another_content_is_preserved(tmp_path):
    stale = b"stale-bytes" * 100
    payload = b"current-bytes" * 100
    server, state = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = _weight("w11", payload)
    legacy = tmp_path / "external_weight_downloads" / "w11"
    legacy.mkdir(parents=True)
    (legacy / "weight.pt").write_bytes(stale)
    try:
        result = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert (legacy / "weight.pt").read_bytes() == stale
    assert result["cache_origin"] == "downloaded"
    assert str(tmp_path / "external_weight_downloads" / "default" / "w11") in result["path"]
    assert state["requests"] == 1
