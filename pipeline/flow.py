"""Google Flow client — talks to a LOCAL flow-mcp instance (Flow Studio HTTP API).

flow-mcp (github.com/GTAI-1/flow-mcp) opens its own Chrome window on YOUR
machine, signs into flow.google.com as you, and spends your Google account's
Flow credits (50/day free; more on a paid Google AI plan). This module is the
client half:

    GET  /api/health          → {name: "flow-mcp"}          (no auth)
    POST /api/status          → plan, credit balance, jobs
    POST /api/generate        → {output_dir, jobs}          (queues scenes)
    POST /api/wait            → {finished, jobs}            (poll until done)
    POST /api/download|outputs|…

Auth: x-flow-token header; token lives in ~/.flow-mcp/token
(env FLOW_MCP_HOME overrides the folder). Server: http://127.0.0.1:8787
(env FLOW_MCP_PORT / FLOW_MCP_URL).

IMPORTANT: the server must run on the user's own machine with a display and a
Chrome signed into Flow — it cannot run headless or in a cloud sandbox.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

DEFAULT_PORT = 8787
CHUNK_SECONDS = 120  # keep each HTTP request short, like the reference client


class FlowError(RuntimeError):
    """Any failure talking to flow-mcp (down, wrong token, rejected call)."""


def default_url() -> str:
    if url := os.environ.get("FLOW_MCP_URL"):
        return url.rstrip("/")
    port = os.environ.get("FLOW_MCP_PORT", str(DEFAULT_PORT))
    return f"http://127.0.0.1:{port}"


def default_token() -> str:
    if token := os.environ.get("FLOW_MCP_TOKEN"):
        return token.strip()
    home = Path(os.environ.get("FLOW_MCP_HOME") or Path.home() / ".flow-mcp")
    token_file = home / "token"
    if token_file.exists():
        return token_file.read_text(encoding="utf-8").strip()
    raise FlowError(
        f"No Flow token found at {token_file}. Install and sign in to flow-mcp "
        "first: git clone https://github.com/GTAI-1/flow-mcp && cd flow-mcp && "
        "npm install && npm run build && npm run login"
    )


class FlowClient:
    def __init__(self, url: str | None = None, token: str | None = None, timeout: int = 180):
        self.url = (url or default_url()).rstrip("/")
        self._token = token  # lazily resolved so --health works without a token
        self.timeout = timeout

    @property
    def token(self) -> str:
        if self._token is None:
            self._token = default_token()
        return self._token

    def health(self) -> bool:
        """True when a flow-mcp server answers on this URL (no auth needed)."""
        import requests

        try:
            r = requests.get(f"{self.url}/api/health", timeout=3)
            return r.ok and r.json().get("name") == "flow-mcp"
        except Exception:  # noqa: BLE001
            return False

    def _post(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        import requests

        try:
            r = requests.post(
                f"{self.url}/api/{method}",
                headers={
                    "content-type": "application/json",
                    "x-flow-token": self.token,
                },
                json=payload,
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001
            raise FlowError(
                f"Cannot reach flow-mcp at {self.url} ({exc.__class__.__name__}: {exc}). "
                "It must be running on YOUR machine: cd flow-mcp && npm start (or open "
                "Flow Studio), with Chrome signed into flow.google.com — `npm run login` once."
            ) from exc

        try:
            data = r.json()
        except json.JSONDecodeError:
            raise FlowError(f"flow-mcp answered {r.status} with non-JSON body") from None
        if not r.ok:
            raise FlowError(str(data.get("error") or f"flow-mcp answered {r.status}"))
        return data

    # ── session ──────────────────────────────────────────────────────────
    def status(self, detailed: bool = True) -> dict[str, Any]:
        return self._post("status", {"detailed": detailed})

    # ── generation ───────────────────────────────────────────────────────
    def generate(self, project: str, scenes: list[dict[str, Any]]) -> dict[str, Any]:
        return self._post("generate", {"project": project, "scenes": scenes})

    def wait(self, job_ids: list[str] | None = None, timeout_seconds: int = 900) -> dict[str, Any]:
        """Poll until every job finishes — split into short requests like remote.ts."""
        deadline = time.time() + timeout_seconds
        while True:
            left = int(deadline - time.time())
            if left <= 0:
                raise FlowError(f"Timed out after {timeout_seconds}s waiting for Flow jobs")
            out = self._post(
                "wait",
                {"job_ids": job_ids, "timeout_seconds": max(5, min(left, CHUNK_SECONDS))},
            )
            if out.get("finished") or left <= CHUNK_SECONDS:
                return out

    def outputs(self) -> dict[str, Any]:
        return self._post("outputs", {})

    def download(self, project: str, assets: list[str], quality: str = "original") -> dict[str, Any]:
        return self._post(
            "download", {"project": project, "assets": assets, "quality": quality}
        )

    # ── high-level: one prompt → local clip file(s) ──────────────────────
    def generate_video(
        self,
        prompt: str,
        project: str,
        duration: int = 5,
        aspect_ratio: str = "9:16",
        resolution: str = "360p",
        max_credits: int = 15,
        model: str | None = None,
        variants: int = 1,
        wait: bool = True,
        timeout_seconds: int = 900,
    ) -> dict[str, Any]:
        scene: dict[str, Any] = {
            "prompt": prompt,
            "type": "video",
            "aspect_ratio": aspect_ratio,
            "duration": int(duration),
            "resolution": resolution,
            "max_credits": int(max_credits),
            "variants": int(variants),
        }
        if model:
            scene["model"] = model

        started_at = time.time()
        queued = self.generate(project, [scene])
        job_ids = [str(j["id"]) for j in queued.get("jobs", []) if isinstance(j, dict) and j.get("id")]
        result: dict[str, Any] = {"queued": queued, "job_ids": job_ids}

        if wait and job_ids:
            waited = self.wait(job_ids, timeout_seconds=timeout_seconds)
            result["waited"] = waited
            failed = [
                j for j in waited.get("jobs", [])
                if isinstance(j, dict) and str(j.get("status", "")).lower() in ("failed", "error")
            ]
            if failed:
                raise FlowError(
                    "Flow job failed: "
                    + "; ".join(str(j.get("error") or j.get("status")) for j in failed)
                )

        output_dir = queued.get("output_dir") or str(
            Path.home() / "flow-mcp-out" / project.replace(r"[^\w.-]", "_")
        )
        # Only clips produced by THIS job (ignore stale mp4s from earlier runs)
        newest_first: list[Path] = []
        if Path(output_dir).exists():
            newest_first = sorted(
                Path(output_dir).glob("*.mp4"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        files = [str(p) for p in newest_first if p.stat().st_mtime >= started_at - 5]
        result["output_dir"] = output_dir
        result["files"] = files
        return result
