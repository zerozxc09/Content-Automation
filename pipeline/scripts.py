"""Stage 2 — Script: hook, talking points, CTA, caption, hashtags.

Uses an LLM when OPENAI_API_KEY is set (or llm.enabled: always), otherwise
falls back to a free template engine so the pipeline always runs end-to-end.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import requests

OPENAI_URL = "https://api.openai.com/v1/chat/completions"

HOOK_TEMPLATES = [
    "Stop scrolling — this {name} is the {category} pick everyone's adding to cart",
    "I found a {name} for {price} that actually delivers",
    "POV: your {category} routine just got an upgrade — meet the {name}",
    "Three reasons the {name} is blowing up on TikTok Shop",
    "This is your sign — {name} does {benefit1_lc}",
    "Add to cart before it's gone: the {name}",
]

POINT_PREFIXES = ["", "Plus — ", "And "]

CTA_TEMPLATES = [
    "Tap the basket to grab it before it sells out",
    "It's all in the TikTok Shop below — add to cart",
    "Want it? Check the basket, it ships fast",
]


def _use_llm(cfg: dict[str, Any]) -> bool:
    mode = str(cfg.get("llm", {}).get("enabled", "auto")).lower()
    if mode == "always":
        return True
    if mode in ("never", "off", "false"):
        return False
    return bool(os.environ.get("OPENAI_API_KEY"))


def _llm_script(product: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Ask the LLM for a script as strict JSON; return None on any failure."""
    brand = cfg.get("brand", {})
    payload = {
        "model": cfg.get("llm", {}).get("model", "gpt-4o-mini"),
        "temperature": 0.9,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    f"You write high-converting TikTok Shop short-video scripts for a "
                    f"{product.get('category', 'beauty')} niche account. "
                    f"Brand voice: {brand.get('voice', 'friendly, benefit-first')}. "
                    "Return ONLY JSON with keys: "
                    '"hook" (string, <=90 chars, no hashtags, no emoji), '
                    '"points" (array of exactly 3 short strings, <=70 chars each), '
                    '"cta" (string, <=70 chars), '
                    '"caption" (string, <=180 chars, no hashtags). '
                    "Every claim must come from the product data given — invent nothing."
                ),
            },
            {"role": "user", "content": json.dumps({"product": product})},
        ],
    }
    try:
        r = requests.post(
            OPENAI_URL,
            headers={
                "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=45,
        )
        r.raise_for_status()
        data = json.loads(r.json()["choices"][0]["message"]["content"])
        hook = str(data["hook"]).strip()
        points = [str(x).strip() for x in data["points"]][:3]
        cta = str(data["cta"]).strip()
        caption = str(data.get("caption") or hook).strip()
        if not (hook and len(points) == 3 and cta):
            return None
        return {"hook": hook, "points": points, "cta": cta, "caption": caption}
    except Exception as exc:  # noqa: BLE001 — fall back to templates on anything
        print(f"  ! LLM script failed ({exc.__class__.__name__}: {exc}); using templates")
        return None


def _template_script(product: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    import random

    name = str(product.get("name", "this product"))
    category = str(product.get("category", "beauty"))
    price = product.get("price", 0)
    cur = str(product.get("currency") or "$")
    price_str = f"{cur}{float(price):.2f}"
    b1 = str(product.get("benefit1", "better results"))
    b2 = str(product.get("benefit2", "easy to use"))
    b3 = str(product.get("benefit3", "great value"))

    hook = random.choice(HOOK_TEMPLATES).format(
        name=name, category=category, price=price_str, benefit1_lc=b1[0].lower() + b1[1:]
    )
    prefix = random.choice(POINT_PREFIXES)
    mid = prefix + (b2[0].lower() + b2[1:] if prefix else b2)
    points = [b1, mid, b3]
    cta = random.choice(CTA_TEMPLATES)
    caption = f"{name} — {b1.lower()}. It's {price_str} in the TikTok Shop 👇"
    return {"hook": hook, "points": points, "cta": cta, "caption": caption}


def _hashtags(product: dict[str, Any], cfg: dict[str, Any]) -> list[str]:
    ht = cfg.get("hashtags", {})
    tags = list(ht.get("base", []))
    tags.append(str(product.get("category", "beauty")).lower())
    for word in re.findall(r"[a-z]+", str(product.get("name", "")).lower()):
        if len(word) > 3 and word not in tags:
            tags.append(word)
    seen, out = set(), []
    for t in tags:
        t = re.sub(r"[^a-z0-9]", "", t)
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out[: int(ht.get("count", 8))]


def generate_script(product: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """Return {hook, points, cta, caption, hashtags, generator}."""
    script: dict[str, Any] | None = None
    generator = "template"
    if _use_llm(cfg):
        script = _llm_script(product, cfg)
        if script:
            generator = "llm"
    if script is None:
        script = _template_script(product, cfg)
    script["hashtags"] = _hashtags(product, cfg)
    script["generator"] = generator
    return script


def flow_scene_prompt(
    product: dict[str, Any], script: dict[str, Any], extra: str = ""
) -> str:
    """Turn the affiliate script into a Google Flow scene prompt (video, no on-screen text)."""
    name = str(product.get("name", "the product"))
    category = str(product.get("category", "beauty"))
    points = script.get("points") or []
    cta = str(script.get("cta", "")).rstrip("!")
    visuals = "; ".join(str(p).rstrip(".") for p in points[:3]) if points else "product close-ups"
    parts = [
        f"Vertical 9:16 TikTok affiliate clip for “{name}” ({category} niche).",
        f"Concept: {str(script.get('hook', '')).rstrip('.')}.",
        "Visuals: hero shot of the product on a clean pastel beauty-studio set, "
        "macro texture detail, soft bright lighting, subtle camera orbit, "
        "generous empty space at the top for captions added later in TikTok.",
        f"Show in order: {visuals}.",
    ]
    if cta:
        parts.append(f"Final frame: elegant product still, room for a “{cta}” caption.")
    parts.append("No on-screen text, no logos, no watermarks, no human faces.")
    parts.append("Modern, high-contrast, scroll-stopping pacing.")
    if extra:
        parts.append(extra.strip())
    return " ".join(parts)
