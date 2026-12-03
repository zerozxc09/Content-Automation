"""Stage 0 — Trending research via FindNiche (free, no login, multi-country).

Public ranking pages like:
  https://findniche.com/tiktok/trending-beauty-and-personal-care-products-ph
  https://findniche.com/tiktok/top-sellers-beauty-and-personal-care-ph

Parsed into the pipeline's product schema. Works on raw HTML (live fetch) or
on saved markdown/HTML copies (--from-file, tests).
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .fastmoss import USER_AGENT, _split_title, write_csv  # noqa: F401  (reused)

BASE = "https://findniche.com/tiktok"
COUNTRY_ALIASES = {
    "philippines": "ph", "ph": "ph",
    "united states": "us", "us": "us", "usa": "us",
    "indonesia": "id", "id": "id",
    "malaysia": "my", "my": "my",
    "thailand": "th", "th": "th",
    "vietnam": "vn", "vn": "vn",
    "singapore": "sg", "sg": "sg",
    "united kingdom": "gb", "uk": "gb", "gb": "gb",
}


def slugify_category(category: str) -> str:
    return re.sub(r"-+", "-", category.strip().lower().replace(" & ", " and ").replace(" ", "-"))


def slugify_country(country: str) -> str:
    c = country.strip().lower()
    return COUNTRY_ALIASES.get(c, c[:2] if len(c) >= 2 else c)


def build_url(category: str, country: str) -> str:
    return f"{BASE}/trending-{slugify_category(category)}-products-{slugify_country(country)}"


def _clean_num(cell: str) -> int:
    """Parse '98.49K' / '₱29.84M' / '1,234' → int."""
    token = re.sub(r"[^\d.,KMkmBb]", "", cell.strip())
    if not token:
        return 0
    mult = 1
    if token[-1] in "KMkBb":
        mult = {"K": 1_000, "k": 1_000, "M": 1_000_000, "m": 1_000_000,
                "B": 1_000_000_000, "b": 1_000_000_000}[token[-1]]
        token = token[:-1]
    token = token.replace(",", "")
    try:
        return int(float(token) * mult)
    except ValueError:
        return 0


def _clean_price(cell: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)", cell.replace(",", ""))
    return float(m.group(1)) if m else 0.0


def _strip_image(cell: str) -> str:
    cell = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", cell)
    return re.sub(r"\s+", " ", cell).strip(" |")


class _TableExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "img" and self._cell is not None:
            alt = dict(attrs).get("alt")
            if alt:
                self._cell.append(alt)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _rows_from_text(text: str) -> list[list[str]]:
    if re.search(r"<table\b", text, re.I):
        extractor = _TableExtractor()
        try:
            extractor.feed(text)
            extractor.close()
            return extractor.rows
        except Exception:  # noqa: BLE001 — fall through to markdown parsing
            pass
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = re.split(r"(?<!\\)\|", line)
        if len(cells) > 2:
            cells = [c.strip().replace("\\|", "|") for c in cells[1:-1]]
        else:
            continue
        rows.append(cells)
    return rows


def parse_listing(text: str, category: str = "", country: str = "") -> list[dict[str, Any]]:
    # category from the page title when not given
    if not category:
        m = re.search(r"Top 100 (.+?) TikTok products", text)
        category = m.group(1).strip() if m else ""

    products: list[dict[str, Any]] = []
    for cells in _rows_from_text(text):
        if len(cells) < 6:
            continue
        rank_cell = cells[0].strip()
        if not rank_cell.isdigit():  # header / separator / prose rows
            continue

        raw_name = _strip_image(cells[1])
        if not raw_name or raw_name.lower() == "product":
            continue

        price = _clean_price(cells[2])
        total_sales = _clean_num(cells[3])
        sales_7d = _clean_num(cells[4])
        gmv_raw = cells[5]
        gmv = _clean_num(gmv_raw)
        currency_m = re.search(r"[^\d\s.,KMkmBb-]", gmv_raw)
        currency = currency_m.group(0) if currency_m else "₱"

        name, feats = _split_title(raw_name)
        rank = int(rank_cell)
        benefits = list(feats)
        points = [
            f"#{rank} trending in {category or 'beauty'} this week",
            f"{sales_7d:,} orders in the last 7 days",
        ]
        if gmv:
            points.append(f"{currency}{gmv:,} total GMV")
        for pt in points:
            if len(benefits) < 3:
                benefits.append(pt)
        while len(benefits) < 3:
            benefits.append("Top seller on TikTok Shop this week")

        products.append({
            "id": f"FN-{len(products) + 1:03d}",
            "name": name,
            "category": category,
            "price": price,
            "commission_pct": 0.0,
            "sales_30d": int(round(sales_7d * 4.3)),  # trending proxy, consistent w/ fastmoss source
            "growth_pct": 0,
            "competition": 5,
            "supplier": "",
            "benefit1": benefits[0],
            "benefit2": benefits[1],
            "benefit3": benefits[2],
            "sales_7d": sales_7d,
            "total_sales": total_sales,
            "gmv": gmv,
            "currency": currency,
            "country": country.upper() if country else "",
            "source": "findniche",
        })
    return products


def fetch_trending(
    url: str,
    from_file: Path | None = None,
    dump: Path | None = None,
    category: str = "",
    country: str = "",
) -> list[dict[str, Any]]:
    if from_file:
        raw = Path(from_file).read_text(encoding="utf-8")
    else:
        import requests

        try:
            resp = requests.get(
                url, headers={"User-Agent": USER_AGENT}, timeout=30
            )
            resp.raise_for_status()
            raw = resp.text
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"Could not reach FindNiche ({exc.__class__.__name__}: {exc}). "
                "Check your internet/URL — or save the page and parse it "
                "offline with --from-file."
            ) from exc
    if dump:
        Path(dump).parent.mkdir(parents=True, exist_ok=True)
        Path(dump).write_text(raw, encoding="utf-8")

    products = parse_listing(raw, category=category, country=country)
    if not products:
        raise ValueError(
            "Parsed 0 products from the FindNiche page. Layout may have changed "
            "— re-run with `--dump output/findniche_dump.html` and share the file."
        )
    return products
