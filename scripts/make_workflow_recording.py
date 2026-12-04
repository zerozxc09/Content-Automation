#!/usr/bin/env python3
"""Screen-record the TikTok affiliate workflow as a terminal demo video.

Runs the real commands (trending → flow-video), captures their real output,
renders a terminal window frame-by-frame with Pillow, and encodes to MP4
with ffmpeg (imageio-ffmpeg). Output: output/workflow_demo/*.mp4
"""

from __future__ import annotations

import shutil
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1280, 720, 15
TITLE_H = 34
PAD = 14
FONT_SIZE = 15
LINE_H = 20
ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "output" / "workflow_demo"

PROMPT_PREFIX = "$ Content-Automation "
C_BG = (13, 17, 23)
C_TITLE = (22, 27, 34)
C_TEXT = (201, 209, 217)
C_DIM = (139, 148, 158)
C_GREEN = (35, 209, 139)
C_BLUE = (88, 166, 255)
C_YELLOW = (210, 153, 34)
C_OK = (63, 185, 80)
C_BORDER = (48, 54, 61)

EMOJI = {
    "🧵": "~", "✅": "[+]", "⚠️": "[!]", "⚠": "[!]", "⏳": "[..]",
    "↓": "v", "👇": "v", "📈": "^", "🔎": ">", "🎬": ">", "🚀": "^",
    "👉": ">", "✨": "*", "🌊": "~", "🩺": "+", "📊": "#", "🎬": ">",
    "🔎": ">", "🎬": ">",
}


def deemoji(s: str) -> str:
    for k, v in EMOJI.items():
        s = s.replace(k, v)
    return "".join(ch if ord(ch) < 0x2500 or ch in "₱—…“”‘’·×─│" else "?" for ch in s)


def line_color(s: str) -> tuple[int, int, int]:
    if "↓ https" in s:
        return C_BLUE
    if s.lstrip().startswith(("[!]", "⚠")):
        return C_YELLOW
    if "[+]" in s or "✅" in s:
        return C_OK
    if s.startswith(("ID ", "────")) or "Trending in" in s or s.startswith("🔎"):
        return C_DIM
    if s.startswith(("caption", "prompt", "checklist", "manifest", "pending", "video")):
        return C_BLUE
    return C_TEXT


class Terminal:
    def __init__(self, font: ImageFont.FreeTypeFont):
        self.font = font
        self.char_w = font.getlength("M")
        self.cols = int((W - 2 * PAD) / self.char_w)
        self.rows = int((H - TITLE_H - 2 * PAD) / LINE_H)
        self.lines: list[str] = []          # committed output lines
        self.typing = ""                    # current input line (None = no prompt shown)

    def wrap(self, s: str) -> list[str]:
        s = deemoji(s)
        if not s:
            return [""]
        return textwrap.wrap(s, width=self.cols, replace_whitespace=False,
                             drop_whitespace=False) or [""]

    def emit(self, text: str) -> None:
        for raw in text.split("\n"):
            self.lines.extend(self.wrap(raw))

    def frame(self) -> Image.Image:
        img = Image.new("RGB", (W, H), C_BG)
        d = ImageDraw.Draw(img)
        # title bar
        d.rectangle([0, 0, W, TITLE_H], fill=C_TITLE)
        for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
            d.ellipse([14 + i * 20, 12, 24 + i * 20, 22], fill=c)
        d.text((W / 2, TITLE_H / 2), "Content-Automation — TikTok affiliate workflow",
               font=self.font, fill=C_DIM, anchor="mm")
        # visible window: keep the tail; last row = prompt when typing
        body = self.lines[:]
        show_prompt = self.typing is not None
        avail = self.rows - (1 if show_prompt else 0)
        body = body[-avail:]
        y = TITLE_H + PAD
        for ln in body:
            d.text((PAD, y), ln, font=self.font, fill=line_color(ln))
            y += LINE_H
        if show_prompt:
            d.text((PAD, y), PROMPT_PREFIX, font=self.font, fill=C_GREEN)
            d.text((PAD + self.char_w * len(PROMPT_PREFIX), y), deemoji(self.typing),
                   font=self.font, fill=C_TEXT)
        # subtle bottom border
        d.line([0, H - 1, W, H - 1], fill=C_BORDER)
        return img


def run_cmd(argv: list[str]) -> str:
    p = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
    return (p.stdout + p.stderr).rstrip("\n")


def record() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_mp4 = OUT_DIR / "tiktok-affiliate-workflow.mp4"

    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", FONT_SIZE)
    term = Terminal(font)

    # Real commands, real output
    cmd1 = [".venv/bin/python", "run.py", "trending", "--from-file",
            "tests/fixtures/findniche_beauty_ph.md", "--out", "data/findniche_products.csv"]
    cmd2 = [".venv/bin/python", "run.py", "flow-video",
            "--data", "data/findniche_products.csv", "--product", "FN-001"]
    out1 = run_cmd(cmd1)
    out2 = run_cmd(cmd2)

    # Stream frames straight to ffmpeg (keeps memory flat)
    import imageio_ffmpeg
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    proc = subprocess.Popen(
        [ffmpeg, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "22",
         "-pix_fmt", "yuv420p", str(out_mp4)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    assert proc.stdin
    n_frames = 0

    def push(img: Image.Image, n: int = 1) -> None:
        nonlocal n_frames
        raw = img.tobytes()
        for _ in range(n):
            proc.stdin.write(raw)
            n_frames += 1

    def type_cmd(cmd: str) -> None:
        term.typing = ""
        push(term.frame(), 8)
        i = 0
        while i < len(cmd):
            step = 3 + (i % 3)          # 3–5 chars per frame, human-ish
            i = min(len(cmd), i + step)
            term.typing = cmd[:i]
            push(term.frame(), 1)
        push(term.frame(), 6)

    def exec_cmd(cmd: str, output: str, drama_after: str | None = None) -> None:
        term.typing = None
        term.emit(PROMPT_PREFIX + cmd)   # committed command line
        push(term.frame(), 6)            # "running…" hold
        for line in output.split("\n"):
            term.emit(line)
            push(term.frame(), 2)
            if drama_after and drama_after in line:
                push(term.frame(), 14)   # let the moment land
        push(term.frame(), 10)

    type_cmd(cmd1[0] + " " + " ".join(cmd1[1:]))
    exec_cmd(cmd1[0] + " " + " ".join(cmd1[1:]), out1)

    term.emit("")
    type_cmd(cmd2[0] + " " + " ".join(cmd2[1:]))
    exec_cmd(cmd2[0] + " " + " ".join(cmd2[1:]), out2,
             drama_after="Google Flow generation")

    # closing beat
    term.emit("")
    term.emit("== package ready: caption + prompt + checklist + pending.md (video on your machine) ==")
    push(term.frame(), 45)

    proc.stdin.close()
    proc.wait()

    dur = n_frames / FPS
    print(f"wrote {out_mp4}  ({dur:.1f}s, {n_frames} frames, {out_mp4.stat().st_size/1e6:.1f} MB)")
    return out_mp4


if __name__ == "__main__":
    record()
