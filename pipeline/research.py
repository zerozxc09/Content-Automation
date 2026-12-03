"""Stage 1 — Research: load products and rank them by opportunity.

Data comes from CSV/JSON exports of TikTok Shop tracking sites (Kalodata,
EchoTik, etc.) or the bundled sample. Swap in your own export anytime.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

WEIGHTS = {
    "sales": 0.35,       # proven demand
    "growth": 0.25,      # momentum
    "commission": 0.20,  # your cut
    "whitespace": 0.20,  # low competition is better
}

_NUMERIC_INT = {"sales_30d", "growth_pct", "competition"}
_NUMERIC_FLOAT = {"price", "commission_pct"}


def load_products(path: Path) -> list[dict[str, Any]]:
    """Load a product list from .csv or .json."""
    if not path.exists():
        raise FileNotFoundError(
            f"Product data file not found: {path}\n"
            "Export products from a tracking site (Kalodata, EchoTik, …) "
            "into this file, or point `research.data_file` at your export."
        )
    rows: list[dict[str, Any]]
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8"))
    else:
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

    products = []
    for row in rows:
        p = {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
        for key in _NUMERIC_INT:
            if key in p and p[key] not in (None, ""):
                p[key] = int(float(p[key]))
        for key in _NUMERIC_FLOAT:
            if key in p and p[key] not in (None, ""):
                p[key] = float(p[key])
        if p.get("id") and p.get("name"):
            products.append(p)
    if not products:
        raise ValueError(f"No valid products found in {path}")
    return products


def _norm(values: list[float]) -> list[float]:
    lo, hi = min(values), max(values)
    if hi == lo:
        return [1.0] * len(values)
    return [(v - lo) / (hi - lo) for v in values]


def score_products(products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach an `opportunity` score (0–100) and return products sorted best-first."""
    sales = _norm([float(p.get("sales_30d") or 0) for p in products])
    growth = _norm([float(p.get("growth_pct") or 0) for p in products])
    commission = _norm([float(p.get("commission_pct") or 0) for p in products])
    # competition: lower is better → invert
    competition = _norm([float(p.get("competition") or 5) for p in products])
    whitespace = [1 - c for c in competition]

    for i, p in enumerate(products):
        p["opportunity"] = round(
            100
            * (
                WEIGHTS["sales"] * sales[i]
                + WEIGHTS["growth"] * growth[i]
                + WEIGHTS["commission"] * commission[i]
                + WEIGHTS["whitespace"] * whitespace[i]
            ),
            1,
        )
    return sorted(products, key=lambda p: p["opportunity"], reverse=True)


def format_table(products: list[dict[str, Any]]) -> str:
    header = f"{'ID':<8}{'Product':<32}{'Price':>8}{'Sales/30d':>11}{'Growth':>8}{'Comp':>6}{'Score':>7}"
    lines = [header, "─" * len(header)]
    for p in products:
        cur = p.get("currency") or "$"
        lines.append(
            f"{str(p.get('id', '')):<8}"
            f"{str(p.get('name', ''))[:30]:<32}"
            f"{cur}{p.get('price', 0):>7.2f}"
            f"{int(p.get('sales_30d') or 0):>11,}"
            f"{int(p.get('growth_pct') or 0):>6}%"
            f"{int(p.get('competition') or 0):>6}"
            f"{p.get('opportunity', 0):>7}"
        )
    return "\n".join(lines)


def get_product(products: list[dict[str, Any]], product_id: str) -> dict[str, Any]:
    for p in products:
        if str(p.get("id", "")).lower() == product_id.lower():
            return p
    ids = ", ".join(str(p.get("id")) for p in products)
    raise KeyError(f"No product with id '{product_id}'. Available: {ids}")
