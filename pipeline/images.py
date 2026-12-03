"""Stage 3 — Images: one visual per scene.

Real AI images via OpenAI Images API when OPENAI_API_KEY is set,
otherwise stylish Pillow-generated product cards so the pipeline still runs.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

# Beauty-toned palettes: (top, bottom, accent)
PALETTES = [
    ((255, 214, 224), (255, 143, 171), (255, 255, 255)),
    ((230, 224, 255), (168, 152, 255), (255, 255, 255)),
    ((214, 245, 255), (122, 203, 240), (255, 255, 255)),
    ((255, 236, 210), (255, 179, 107), (255, 255, 255)),
    ((226, 245, 224), (143, 209, 148), (255, 255, 255)),
]


def get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    scale = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left = (img.width - w) // 2
    top = (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def _placeholder_card(product: dict[str, Any], idx: int, size: tuple[int, int], label: str | None) -> Image.Image:
    w, h = size
    top, bottom, accent = PALETTES[idx % len(PALETTES)]
    img = Image.new("RGB", (w, h), bottom)
    draw = ImageDraw.Draw(img)
    for y in range(h):  # vertical gradient
        t = y / h
        draw.line(
            [(0, y), (w, y)],
            fill=tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)),
        )
    # soft decorative circles
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for i, (cx, cy, r) in enumerate(
        [(w * 0.85, h * 0.12, w * 0.35), (w * 0.1, h * 0.8, w * 0.4), (w * 0.7, h * 0.55, w * 0.22)]
    ):
        alpha = 36 + 14 * ((idx + i) % 3)
        od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*accent, alpha))
    overlay = overlay.filter(ImageFilter.GaussianBlur(60))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    draw = ImageDraw.Draw(img)
    category = str(product.get("category", "beauty")).upper()
    name = str(product.get("name", "Product"))
    price = product.get("price", 0)

    # header (kept below the brand chip that video.compose_scene draws top-left)
    f_header = get_font(40)
    draw.text((72, 170), category, font=f_header, fill=(90, 60, 70))
    draw.line([(72, 232), (300, 232)], fill=(90, 60, 70), width=4)

    # product name, wrapped
    f_name = get_font(96 if len(name) < 24 else 78)
    words, lines, cur = name.split(), [], ""
    for wd in words:
        trial = f"{cur} {wd}".strip()
        if draw.textlength(trial, font=f_name) <= w - 144:
            cur = trial
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    y = h * 0.30 - len(lines) * 55
    for line in lines[:4]:
        draw.text((w // 2, y), line, font=f_name, fill=(70, 40, 55), anchor="mm")
        y += f_name.size + 24

    # optional chip (only the CTA card gets one — nothing internal leaks on screen)
    if label:
        f_chip = get_font(46)
        chip_text = label
        tw = draw.textlength(chip_text, font=f_chip)
        cx, cy = w // 2, h * 0.62
        draw.rounded_rectangle(
            [cx - tw / 2 - 40, cy - 44, cx + tw / 2 + 40, cy + 44],
            radius=44,
            fill=(255, 255, 255),
        )
        draw.text((cx, cy), chip_text, font=f_chip, fill=(70, 40, 55), anchor="mm")

    # price footer
    f_price = get_font(64)
    draw.text((w // 2, h - 140), f"${float(price):.2f}", font=f_price, fill=(255, 255, 255), anchor="mm")
    f_sub = get_font(36)
    draw.text((w // 2, h - 78), "TikTok Shop", font=f_sub, fill=(255, 255, 255), anchor="mm")
    return img


def _openai_image(prompt: str, size: str) -> Image.Image:
    key = os.environ["OPENAI_API_KEY"]
    r = requests.post(
        "https://api.openai.com/v1/images/generations",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": "dall-e-3", "prompt": prompt, "n": 1, "size": size, "response_format": "b64_json"},
        timeout=120,
    )
    r.raise_for_status()
    b64 = r.json()["data"][0]["b64_json"]
    import io

    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def generate_images(
    product: dict[str, Any],
    script: dict[str, Any],
    cfg: dict[str, Any],
    outdir: Path,
    size: tuple[int, int],
) -> tuple[list[Path], str]:
    """Generate one image per scene. Returns (paths, provider_used)."""
    outdir.mkdir(parents=True, exist_ok=True)
    count = int(cfg.get("images", {}).get("count", 5))
    provider = str(cfg.get("images", {}).get("provider", "auto")).lower()

    want_api = provider in ("openai", "auto") and bool(os.environ.get("OPENAI_API_KEY"))
    paths: list[Path] = []

    if want_api:
        name = product.get("name", "product")
        category = product.get("category", "beauty")
        prompts = [
            f"Vertical social video still of a {name} ({category} product), "
            "clean studio setup, soft natural lighting, pastel background, "
            "minimalist e-commerce photography, no text, no words, no logos, high detail."
        ] * count
        try:
            for i in range(count):
                img = _openai_image(prompts[i], "1024x1792")
                img = _cover(img, *size)
                p = outdir / f"scene_{i}.png"
                img.save(p)
                paths.append(p)
            return paths, "openai"
        except Exception as exc:  # noqa: BLE001
            print(f"  ! Image API failed ({exc.__class__.__name__}: {exc}); using placeholder cards")
            paths = []

    for i in range(count):
        label = "GET YOURS" if i == count - 1 else None
        img = _placeholder_card(product, i, size, label)
        p = outdir / f"scene_{i}.png"
        img.save(p)
        paths.append(p)
    return paths, "pillow"
