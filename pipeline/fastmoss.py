"""Stage 0 — Trending research: pull the FastMoss top-ranking product page.

Fetches https://m.fastmoss.com/pages/searchListPage/index?rank=top&lang=en
(or any URL you configure), parses the listing, filters by niche/category,
and writes a CSV in the same schema the rest of the pipeline consumes.

Works in two modes:
  * live  — requests the page (runs on your machine; needs internet)
  * --from-file — parse a saved copy of the page (offline / debugging)

If the live page ever changes structure, use `--dump` to save the raw HTML
and share it so the parser can be updated.
"""

from __future__ import annotations

import csv
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

DEFAULT_URL = "https://m.fastmoss.com/pages/searchListPage/index?rank=top&lang=en"
USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

# Categories exactly as the FastMoss page labels them.
CATEGORIES = [
    "Beauty & Personal Care", "Womenswear & Underwear", "Health",
    "Fashion Accessories", "Sports & Outdoor", "Phones & Electronics",
    "Home Supplies", "Food & Beverages", "Automotive & Motorcycle",
    "Menswear & Underwear", "Collectibles", "Toys & Hobbies",
    "Kitchenware", "Home Improvement", "Computers & Office Equipment",
    "Luggage & Bags", "Shoes", "Tools & Hardware", "Textiles & Soft Furnishings",
    "Household Appliances", "Pet Supplies", "Jewelry Accessories & Derivatives",
    "Books, Magazines & Audio", "Baby & Maternity", "Furniture",
    "Kids' Fashion", "Muslim Fashion", "Pre-Owned", "Bookings & Vouchers",
    "Virtual Products",
]

# Filter/sort UI text that can bleed into the first product's title.
NOISE_MARKERS = [
    "Fully Managed S Store Goods", "Advanced filter", "Sort by",
    "Shop Type", "Ecommerce type", "Related Creators", "Product Orders",
    "Commission Rate", "Please enter", "Country/Region", "Subcategory",
    "Unlock More TikTok Shop", "Top Selling Products",
    "Free Shipping Products", "Local Warehouse Products",
]

_PRICE_RE = re.compile(r"\$\s*(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?", re.I)
_STATS_RE = re.compile(
    r"([A-Z]{2})?\s*([\d.,]+\s*[KMB]?)\s*Total Creators\s*([\d.,]+\s*[KMB]?)\s*Total Orders\s*([\d.,]+\s*[KMB]?)\s*7-day Orders",
    re.I,
)
_IMG_MD_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_URL_RE = re.compile(r"https?://\S+")

CSV_FIELDS = [
    "id", "name", "category", "price", "commission_pct", "sales_30d",
    "growth_pct", "competition", "supplier", "benefit1", "benefit2", "benefit3",
    "sales_7d", "creators", "total_orders", "total_sales", "gmv", "currency",
    "country", "source",
]


class _TextExtractor(HTMLParser):
    """Strip HTML to visible-ish text; keep block boundaries as newlines."""

    _BLOCKS = {"div", "p", "li", "br", "section", "article", "tr", "h1", "h2",
               "h3", "h4", "h5", "h6", "header", "footer", "main", "span", "a"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript"):
            self._skip = max(0, self._skip - 1)
        elif tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def strip_html(raw: str) -> str:
    extractor = _TextExtractor()
    try:
        extractor.feed(raw)
        extractor.close()
    except Exception:  # noqa: BLE001 — fall back to crude tag removal
        return re.sub(r"<[^>]+>", " ", raw)
    return "".join(extractor.parts)


def _clean(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = text.replace("\\[", "[").replace("\\]", "]").replace("\\|", "|")
    text = _IMG_MD_RE.sub(" ", text)
    text = _URL_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _num(token: str) -> int:
    token = token.replace(",", "").replace(" ", "").upper().strip()
    mult = 1
    if token.endswith(("K", "M", "B")):
        mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[token[-1]]
        token = token[:-1]
    try:
        return int(float(token) * mult)
    except ValueError:
        return 0


def _cut_noise(title: str) -> str:
    last = -1
    marker = ""
    low = title.lower()
    for m in NOISE_MARKERS:
        idx = low.rfind(m.lower())
        if idx > last:
            last, marker = idx, m
    if last >= 0:
        title = title[last + len(marker):]
    # drop a short junk prefix sitting before the [Brand] tag
    br = title.find("[")
    if 0 < br <= 60:
        title = title[br:]
    return title.strip(" -–|·, ")


def _split_title(raw_title: str) -> tuple[str, list[str]]:
    """Name + feature phrases from an SEO product title."""
    title = _clean(raw_title)
    parts = []
    for p in re.split(r"\s*[|｜]\s*", title):
        p = re.sub(r"^\[[^\]]*\]\s*", "", p).strip(" \\")
        if len(p) > 1:
            parts.append(p)

    name = parts[0] if parts else title
    name = re.sub(r"^\[[^\]]*\]\s*", "", name)  # strip [brand]
    if len(name) > 60:  # trim to a word boundary
        cut = name[:60]
        name = cut.rsplit(" ", 1)[0] if " " in cut else cut

    feats = []
    for p in parts[1:4]:
        p = re.sub(r"\s+", " ", p).strip(" .,-")
        if len(p) > 72:
            cut = p[:72]
            p = cut.rsplit(" ", 1)[0]
        if len(p) > 12:
            feats.append(p)
    return name, feats[:2]


def _stats_points(product: dict[str, Any], rank: int) -> list[str]:
    cat = product.get("category") or "its category"
    s7 = int(product.get("sales_7d") or 0)
    creators = int(product.get("creators") or 0)
    pts = [f"#{rank} trending in {cat} this week"]
    if s7:
        pts.append(f"{s7:,} sold in the last 7 days")
    if creators:
        pts.append(f"{creators:,} creators are promoting it")
    return pts


def parse_listing(text: str) -> list[dict[str, Any]]:
    """Parse a FastMoss ranking listing (raw HTML or already-extracted text)."""
    if "<" in text and re.search(r"</?(div|span|p|img|a)\b", text, re.I):
        text = strip_html(text)
    text = _clean(text) if "!" in text or "\\|" in text else re.sub(r"\s+", " ", text)

    stats_matches = list(_STATS_RE.finditer(text))
    products: list[dict[str, Any]] = []
    prev_end = 0
    for sm in stats_matches:
        block_start = prev_end
        block = text[block_start:sm.end()]
        prev_end = sm.end()

        price_m = _PRICE_RE.search(block)
        if not price_m:
            continue
        price = float(price_m.group(1))

        title = _cut_noise(block[: price_m.start()])
        if len(title) < 6:
            continue
        name, feats = _split_title(title)
        if not name:
            continue

        # category: first known category after the price
        tail = block[price_m.end():]
        category = next((c for c in CATEGORIES if c.lower() in tail.lower()), "")

        # shop name: text between category and the start of the stats block
        shop = ""
        if category:
            cat_at = tail.lower().find(category.lower())
            stats_rel = max(0, min(sm.start() - block_start - price_m.end(), len(tail)))
            shop = _clean(tail[cat_at + len(category):stats_rel])
            shop = re.sub(r"\b[A-Z]{2}\b\s*$", "", shop).strip(" |·-")
            if len(shop) > 60:
                shop = shop[:60]

        country = (sm.group(1) or "").strip()
        creators = _num(sm.group(2))
        total_orders = _num(sm.group(3))
        sales_7d = _num(sm.group(4))

        benefits = feats or []
        for pt in _stats_points(
            {"category": category, "sales_7d": sales_7d, "creators": creators},
            len(products) + 1,
        ):
            if len(benefits) < 3:
                benefits.append(pt)
        while len(benefits) < 3:
            benefits.append("Ships fast from the TikTok Shop basket")

        products.append({
            "id": f"FM-{len(products) + 1:03d}",
            "name": name,
            "category": category,
            "price": price,
            "commission_pct": 0.0,
            "sales_30d": int(round(sales_7d * 4.3)),  # estimate from 7-day orders
            "growth_pct": 0,
            "competition": 5,
            "supplier": shop,
            "benefit1": benefits[0],
            "benefit2": benefits[1],
            "benefit3": benefits[2],
            "sales_7d": sales_7d,
            "creators": creators,
            "total_orders": total_orders,
            "country": country,
            "source": "fastmoss",
        })

    # de-duplicate by name
    seen: set[str] = set()
    unique = []
    for p in products:
        key = p["name"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _try_embedded_json(raw: str) -> list[dict[str, Any]]:
    """Last-ditch: some SSR pages embed the listing as JSON in <script>."""
    for m in re.finditer(r"<script[^>]*>(.*?)</script>", raw, re.S | re.I):
        blob = m.group(1).strip()
        if not blob or not (blob.startswith("{") or blob.startswith("[")):
            continue
        try:
            data = json.loads(blob)
        except (json.JSONDecodeError, ValueError):
            continue
        found: list[dict[str, Any]] = []

        def walk(node: Any) -> None:
            if len(found) >= 50:
                return
            if isinstance(node, dict):
                keys = {str(k).lower() for k in node}
                if ("title" in keys or "name" in keys) and "price" in keys:
                    found.append(node)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(data)
        if found:
            products = []
            for i, d in enumerate(found):
                name = str(d.get("title") or d.get("name") or "").strip()
                if not name:
                    continue
                raw_price = d.get("price")
                price = 0.0
                if isinstance(raw_price, dict):
                    raw_price = raw_price.get("min") or raw_price.get("low") or 0
                try:
                    price = float(re.sub(r"[^\d.]", "", str(raw_price)) or 0)
                except ValueError:
                    price = 0.0
                cat = d.get("category")
                if isinstance(cat, dict):
                    cat = cat.get("name") or cat.get("l1") or ""
                if isinstance(cat, dict):
                    cat = cat.get("name") or ""
                nm, feats = _split_title(name)
                products.append({
                    "id": f"FM-{i + 1:03d}",
                    "name": nm,
                    "category": str(cat or ""),
                    "price": price,
                    "commission_pct": 0.0,
                    "growth_pct": 0,
                    "competition": 5,
                    "supplier": str((d.get("shop") or {}).get("name", ""))
                    if isinstance(d.get("shop"), dict) else "",
                    "benefit1": feats[0] if feats else "Trending on TikTok Shop",
                    "benefit2": feats[1] if len(feats) > 1 else "Popular with creators right now",
                    "benefit3": "Check the basket for today's price",
                    "sales_30d": int(d.get("total_orders") or d.get("orders") or 0),
                    "sales_7d": int(d.get("day7_orders") or d.get("orders_7d") or 0),
                    "creators": int(d.get("creators") or d.get("total_creators") or 0),
                    "total_orders": int(d.get("total_orders") or d.get("orders") or 0),
                    "country": str(d.get("region") or d.get("country") or ""),
                    "source": "fastmoss-json",
                })
            if products:
                return products
    return []


def fetch_page(url: str, timeout: int = 30) -> str:
    import requests

    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    return resp.text


def fetch_trending(
    url: str | None = None,
    from_file: Path | None = None,
    dump: Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch (or read) the listing and return parsed products."""
    if from_file:
        raw = Path(from_file).read_text(encoding="utf-8")
    else:
        try:
            raw = fetch_page(url or DEFAULT_URL)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"Could not reach FastMoss ({exc.__class__.__name__}: {exc}). "
                "Check your internet/URL — or save the page in your browser "
                "and parse it offline with --from-file."
            ) from exc
    if dump:
        Path(dump).parent.mkdir(parents=True, exist_ok=True)
        Path(dump).write_text(raw, encoding="utf-8")
        print(f"  (raw page saved to {dump})")

    products = _try_embedded_json(raw) if "<script" in raw else []
    if not products:
        products = parse_listing(raw)
    if not products:
        raise ValueError(
            "Parsed 0 products from the FastMoss page. The page structure may "
            "have changed (or it needs JavaScript). Re-run with "
            "`--dump output/fastmoss_dump.html` and share the file to update "
            "the parser — or paste a saved copy and use `--from-file`."
        )
    return products


def filter_products(
    products: list[dict[str, Any]],
    category: str | None = None,
    country: str | None = None,
) -> list[dict[str, Any]]:
    out = products
    if category and category.lower() != "all":
        out = [p for p in out if category.lower() in str(p.get("category", "")).lower()]
    if country and country.lower() != "all":
        out = [p for p in out if str(p.get("country", "")).upper() == country.upper()]
    return out


def write_csv(path: Path, products: list[dict[str, Any]]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for p in products:
            writer.writerow({k: p.get(k, "") for k in CSV_FIELDS})
    return path
