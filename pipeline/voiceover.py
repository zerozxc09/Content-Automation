"""Stage 4 — Voiceover via edge-tts (optional, free, needs internet)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


def spoken_text(script: dict[str, Any]) -> str:
    parts = [script["hook"], *script["points"], script["cta"]]
    return " ".join(parts)


def synthesize(script: dict[str, Any], cfg: dict[str, Any], outdir: Path) -> Path | None:
    """Create voiceover.mp3; returns None when unavailable (pipeline continues silent)."""
    vo = cfg.get("voiceover", {})
    if str(vo.get("enabled", "auto")).lower() in ("never", "off", "false", "no"):
        return None
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        print("  ! edge-tts not installed — skipping voiceover (pip install edge-tts)")
        return None

    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / "voiceover.mp3"
    voice = vo.get("voice", "en-US-AriaNeural")
    text = spoken_text(script)

    try:
        import asyncio

        import edge_tts

        async def _run() -> None:
            await edge_tts.Communicate(text, voice).save(str(out))

        asyncio.run(_run())
        if out.exists() and out.stat().st_size > 0:
            return out
    except Exception as exc:  # noqa: BLE001 — offline / blocked network / etc.
        print(f"  ! Voiceover unavailable ({exc.__class__.__name__}); video will be silent")
        if out.exists():
            out.unlink()
    return None
