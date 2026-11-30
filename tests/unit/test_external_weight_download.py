import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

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


def _seed_partial(tmp_path, weight_id, payload, url, *, offset, total=None, etag="v1"):
    from platform_core import external_weight_download as module
    root = tmp_path / "external_weight_downloads" / weight_id
    root.mkdir(parents=True, exist_ok=True)
    part = root / "weight.pt.part"
    part.write_bytes(payload[:offset])
    module._write_status(root / "weight.pt.part.json", {
        "schema": module.CHECKPOINT_SCHEMA, "weight_id": weight_id,
        "file_name": "model.pt", "url_sha256": module._url_identity(url),
        "etag": etag, "last_modified": "", "total_bytes": total or len(payload),
        "size_bytes": offset, "remote_sha256": hashlib.sha256(payload).hexdigest(),
        "expected_size": len(payload),
    })
    return root


def test_download_weight_streams_and_reuses_local_file(tmp_path):
    payload = b"model-bytes" * 1000
    server, state = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = {"weight_id": "w1", "file_name": "model.pt", "file_size": len(payload),
              "file_sha256": hashlib.sha256(payload).hexdigest()}
    try:
        first = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
        second = download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert first["status"] == "DOWNLOADED"
    assert first["remote_sha256_verified"] is True
    assert second["sha256"] == first["sha256"]
    assert state["requests"] == 1


def test_download_weight_rejects_sha_mismatch(tmp_path):
    payload = b"wrong-content"
    server, _ = _server(payload)
    url = f"http://127.0.0.1:{server.server_port}/model.pt"
    weight = {"weight_id": "w2", "file_name": "model.pt", "file_size": len(payload),
              "file_sha256": "0" * 64}
    try:
        with pytest.raises(WeightDownloadError):
            download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
    assert not (tmp_path / "external_weight_downloads" / "w2" / "weight.pt").exists()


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
    weight = {"weight_id": "w4", "file_name": "model.pt", "file_size": len(payload),
              "file_sha256": hashlib.sha256(payload).hexdigest()}
    root = _seed_partial(tmp_path, "w4", payload, url, offset=400)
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
    weight = {"weight_id": "w5", "file_name": "model.pt", "file_size": len(payload),
              "file_sha256": hashlib.sha256(payload).hexdigest()}
    root = _seed_partial(tmp_path, "w5", payload, url, offset=400)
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
    weight = {"weight_id": "w6", "file_name": "model.pt", "file_size": len(payload),
              "file_sha256": hashlib.sha256(payload).hexdigest()}
    root = _seed_partial(tmp_path, "w6", payload, url, offset=400)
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
    weight = {"weight_id": "w7", "file_name": "model.pt", "file_size": len(payload),
              "file_sha256": hashlib.sha256(payload).hexdigest()}
    root = tmp_path / "external_weight_downloads" / "w7"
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
    weight = {"weight_id": "w8", "file_name": "model.pt", "file_size": len(payload),
              "file_sha256": hashlib.sha256(payload).hexdigest()}
    root = tmp_path / "external_weight_downloads" / "w8"
    root.mkdir(parents=True)
    (root / "download.lock").write_text("other", encoding="utf-8")
    try:
        with pytest.raises(WeightDownloadError, match="already in progress"):
            download_weight(data_dir=tmp_path, weight=weight, url=url, allow_private=True)
    finally:
        server.shutdown()
