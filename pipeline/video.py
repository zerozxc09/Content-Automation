"""Stage 5 — Video: bake scene text with Pillow, assemble with moviepy.

Vertical 9:16, slow zoom per scene, optional voiceover. Output: video.mp4
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .images import get_font

TEXT_SPECS = [
    # (scene role, vertical anchor as fraction of height, max width fraction)
    ("hook", 0.50, 0.86),
    ("point", 0.74, 0.84),
    ("cta", 0.50, 0.84),
]


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for wd in words:
        trial = f"{cur} {wd}".strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def compose_scene(src: Path, text: str, role: str, idx: int, cfg: dict[str, Any], out: Path) -> Path:
    """Cover-fit the image, then draw the text overlay onto it."""
    v = cfg["video"]
    w, h = int(v["width"]), int(v["height"])

    img = Image.open(src).convert("RGB")
    scale = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    img = img.crop((left, top, left + w, top + h))

    _, anchor, max_frac = TEXT_SPECS[0] if role == "hook" else TEXT_SPECS[1] if role == "point" else TEXT_SPECS[2]
    max_w = int(w * max_frac)
    fsize = 84 if role == "hook" else 64 if role == "point" else 72
    font = get_font(fsize)
    lines = _wrap(ImageDraw.Draw(img), text, font, max_w)
    while len(lines) > 5 and fsize > 40:  # shrink to fit
        fsize -= 8
        font = get_font(fsize)
        lines = _wrap(ImageDraw.Draw(img), text, font, max_w)

    line_h = fsize + 18
    block_h = len(lines) * line_h + 56
    cy = int(h * anchor)
    box = [int(w * (1 - max_frac) / 2) - 24, cy - block_h // 2, int(w - w * (1 - max_frac) / 2) + 24, cy + block_h // 2]
    scrim = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    sd.rounded_rectangle(box, radius=28, fill=(15, 10, 12, 165))
    img = Image.alpha_composite(img.convert("RGBA"), scrim).convert("RGB")
    draw = ImageDraw.Draw(img)

    y = cy - (len(lines) * line_h) // 2 + 6
    for line in lines:
        draw.text(
            (w // 2, y),
            line,
            font=font,
            fill=(255, 255, 255),
            anchor="ma",
            stroke_width=2,
            stroke_fill=(0, 0, 0),
        )
        y += line_h

    # small brand chip top-left
    brand = str(cfg.get("brand", {}).get("name", "")).strip()
    if brand:
        f_chip = get_font(34)
        tw = draw.textlength(brand, font=f_chip)
        draw.rounded_rectangle([48, 56, 48 + tw + 48, 56 + 60], radius=30, fill=(255, 255, 255))
        draw.text((48 + tw / 2 + 24, 56 + 30), brand, font=f_chip, fill=(30, 20, 25), anchor="mm")

    img.save(out)
    return out


def _scene_texts(script: dict[str, Any], product: dict[str, Any]) -> list[tuple[str, str]]:
    """Return [(role, text), …] — hook, points…, cta."""
    scenes: list[tuple[str, str]] = [("hook", script["hook"])]
    for pt in script["points"]:
        scenes.append(("point", pt))
    scenes.append(("cta", script["cta"]))
    return scenes


def build_video(
    product: dict[str, Any],
    script: dict[str, Any],
    image_paths: list[Path],
    cfg: dict[str, Any],
    outdir: Path,
    audio_path: Path | None = None,
) -> Path:
    from moviepy import AudioFileClip, CompositeVideoClip, ImageClip, concatenate_videoclips

    v = cfg["video"]
    w, h, fps = int(v["width"]), int(v["height"]), int(v.get("fps", 24))
    zoom = float(v.get("zoom", 0.06))
    frames_dir = outdir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    scenes = _scene_texts(script, product)
    # generate/extend images to cover every scene
    imgs = list(image_paths)
    while len(imgs) < len(scenes):
        imgs.append(imgs[-1])

    clips = []
    for i, ((role, text), img_path) in enumerate(zip(scenes, imgs)):
        if role == "hook":
            dur = float(v.get("hook_seconds", 3.0))
        elif role == "cta":
            dur = float(v.get("cta_seconds", 3.0))
        else:
            dur = float(v.get("scene_seconds", 3.5))
        frame = compose_scene(img_path, text, role, i, cfg, frames_dir / f"frame_{i}.png")
        clip = ImageClip(str(frame)).with_duration(dur)
        if zoom > 0:
            clip = clip.resized(lambda t, d=dur: 1.0 + zoom * (t / d))
            clip = CompositeVideoClip([clip], size=(w, h)).with_position(("center", "center")).with_duration(dur)
        clips.append(clip)

    video = concatenate_videoclips(clips, method="chain")

    if audio_path and audio_path.exists():
        audio = AudioFileClip(str(audio_path))
        video = video.with_audio(audio)

    out = outdir / "video.mp4"
    video.write_videofile(
        str(out),
        fps=fps,
        codec="libx264",
        audio_codec="aac",
        preset="medium",
        logger=None,
    )
    return out
