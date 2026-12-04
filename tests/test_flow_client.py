"""End-to-end test of pipeline.flow.FlowClient against a mock flow-mcp server.

Run: .venv/bin/python tests/test_flow_client.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.flow import FlowClient, FlowError  # noqa: E402

TOKEN = "test-token-123"
state = {"output_dir": None, "wait_calls": 0}


class MockFlow(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _json(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/health":
            return self._json(200, {"name": "flow-mcp"})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        auth = self.headers.get("x-flow-token")
        if auth != TOKEN:
            return self._json(401, {"error": "Missing or wrong token."})
        length = int(self.headers.get("content-length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        method = self.path.removeprefix("/api/")

        if method == "status":
            return self._json(200, {
                "flow": {"plan": "Free (mock)", "credits": 47},
                "output_root": "/tmp/mock-flow-out",
                "jobs": [],
            })
        if method == "generate":
            scene = payload["scenes"][0]
            assert scene["type"] == "video"
            assert scene["aspect_ratio"] == "9:16"
            assert 3 <= scene["duration"] <= 15
            out = Path(tempfile.mkdtemp(prefix="flowmock-"))
            state["output_dir"] = str(out)
            return self._json(200, {
                "output_dir": str(out),
                "jobs": [{"id": "job-1", "status": "queued"}],
            })
        if method == "wait":
            state["wait_calls"] += 1
            out = Path(state["output_dir"])
            (out / "scene-01.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42-mock")
            return self._json(200, {
                "finished": True,
                "jobs": [{"id": "job-1", "status": "done"}],
            })
        return self._json(404, {"error": f"unknown method {method}"})


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockFlow)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    url = f"http://127.0.0.1:{port}"
    os.environ["FLOW_MCP_TOKEN"] = TOKEN  # token via env, no ~/.flow-mcp needed

    # 1. health
    client = FlowClient(url=url)
    assert client.health(), "health should succeed against mock"
    assert not FlowClient(url="http://127.0.0.1:1").health(), "health should fail on dead port"
    print("  health ............ ok")

    # 2. status
    st = client.status()
    assert st["flow"]["credits"] == 47
    print("  status ............ ok (credits=47)")

    # 3. full generate → wait → files
    res = client.generate_video(
        prompt="A glass serum bottle on a pastel pedestal, slow orbital camera, soft studio light.",
        project="GlowFinds",
        duration=5,
        max_credits=10,
    )
    assert res["job_ids"] == ["job-1"], res
    assert res["files"] and res["files"][0].endswith("scene-01.mp4"), res
    assert Path(res["files"][0]).exists()
    print(f"  generate_video .... ok ({Path(res['files'][0]).name})")

    # 4. wrong token rejected
    bad = FlowClient(url=url, token="nope")
    try:
        bad.status()
        raise AssertionError("wrong token should raise FlowError")
    except FlowError as e:
        assert "wrong token" in str(e).lower()
    print("  bad token ......... ok (rejected)")

    # 5. unreachable server → helpful error
    down = FlowClient(url="http://127.0.0.1:9")
    try:
        down.generate("x", [{"prompt": "y"}])
        raise AssertionError("dead server should raise FlowError")
    except FlowError as e:
        assert "YOUR machine" in str(e)
    print("  dead server ....... ok (clear error)")

    server.shutdown()
    print("\nALL FLOW CLIENT TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
