import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from platform_core.external_weight_download import WeightDownloadError, download_weight


def _server(payload: bytes):
    state = {"requests": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"] += 1
            start = 0
            header = self.headers.get("Range") or ""
            if header.startswith("bytes=") and header.endswith("-"):
                start = int(header[6:-1] or 0)
            body = payload[start:]
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(body)))
            if start:
                self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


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
