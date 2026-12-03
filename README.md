# Content-Automation

Hi there! 👋

I'm an AI coding assistant on Arena.ai. I help with building, editing, and automating content-related projects — writing code, fixing bugs, generating assets, and getting things done in this repository.

Happy to be here — let's build something great!

---

## 🎬 TikTok Shop video pipeline

A Python pipeline that turns **product research data → ready-to-post TikTok Shop videos** (vertical 9:16, captions, hashtags, upload checklist). Built for the **beauty/niche** account workflow — posting is **manual by design**: the pipeline hands you a complete upload package.

```
FastMoss trending ─┐
                   ├─► rank by opportunity ──► script (hook · 3 points · CTA)
own CSV/JSON export ┘        ──► scene images ──► optional voiceover
                                    ──► video.mp4 ──► upload package
```

### Quickstart

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 1. Pull what's trending in your niche (FastMoss top ranking → CSV)
.venv/bin/python run.py trending

# 2. See what's worth posting
.venv/bin/python run.py research
.venv/bin/python run.py research --data data/fastmoss_products.csv

# 3. Build a video package for a product
.venv/bin/python run.py run --product P003        # by id
.venv/bin/python run.py run --data data/fastmoss_products.csv --product FM-001
.venv/bin/python run.py run --top 1               # top opportunity

# Photo-only content (TikTok photo-mode carousel — no video, no voiceover)
.venv/bin/python run.py run --product FM-001 --photos
```

### Photo mode (`--photos`)

TikTok's **photo mode** is the fully faceless format: swipeable image
carousels with baked-in text — no filming, no editing. TikTok allows **60
shoppable photo posts/day vs 30 videos**, so carousels are a volume play.
`--photos` swaps the video for a ready-to-upload carousel pack:

- `photos/photo_01.png … photo_05.png` — 1080×1920, structured as
  hook → benefit → benefit → proof → CTA (the format that performs per
  industry teardowns — see `docs/research-faceless-photo-content.md`)
- `caption.txt` with a swipe prompt + hashtags
- `checklist.md` tuned for Photo-mode upload (order, disclosure toggle,
  swipe-through metric to watch)

### Trending research (FastMoss)

`run.py trending` fetches the [FastMoss top-ranking page](https://m.fastmoss.com/pages/searchListPage/index?rank=top&lang=en),
filters it to **your niche** (default: Beauty & Personal Care · US — set in
`config.yaml` → `research.trending`), and writes `data/fastmoss_products.csv`
in the pipeline's product schema:

```bash
.venv/bin/python run.py trending                          # niche defaults from config
.venv/bin/python run.py trending --category all           # everything
.venv/bin/python run.py trending --country GB --limit 20
.venv/bin/python run.py trending --dump output/page.html  # debug: save raw HTML
.venv/bin/python run.py trending --from-file page.html    # parse a saved copy
```

Notes:
- Fields mapped from the page: title, price, category, shop, creators, total
  orders, 7-day orders. `sales_30d` is estimated as 7-day × 4.3, so opportunity
  scores are **volume-driven** until you connect the
  [FastMoss official API](https://developers.fastmoss.com) (growth/commission
  signals live there).
- The generated CSV is gitignored (FastMoss data shouldn't be publicly
  redistributed).
- If parsing ever returns 0 products, the page layout likely changed — run with
  `--dump` and share the file.

Output lands in `output/<timestamp>_<id>/`:

| File | What it is |
|---|---|
| `video.mp4` | 1080×1920, ~16s, hook → 3 benefit scenes → CTA |
| `caption.txt` | Caption + hashtags, ready to paste |
| `checklist.md` | Step-by-step manual upload checklist |
| `manifest.json` | Product, script, and run metadata |
| `scenes/`, `frames/` | Generated images and composed frames |

### Optional upgrades (free tier works without them)

| Key / tool | Enables | Without it |
|---|---|---|
| `OPENAI_API_KEY` (`.env`) | LLM-written scripts + real AI product images | Template scripts + styled placeholder cards |
| `edge-tts` (installed, needs internet) | Free AI voiceover (`voiceover.mp3` in the video) | Silent video — add a sound in the TikTok app |

```bash
cp .env.example .env   # then paste your key
```

### Bring your own product data

Point `research.data_file` in `config.yaml` (or `--data path.csv`) at an export from a TikTok Shop tracking site (Kalodata, EchoTik, …). CSV columns:

```
id,name,category,price,commission_pct,sales_30d,growth_pct,competition,supplier,benefit1,benefit2,benefit3
```

`competition` is 1–10 (10 = saturated). Products are ranked by an **opportunity score** = demand (35%) + growth (25%) + commission (20%) + whitespace/low competition (20%).

### Configuration

Everything lives in `config.yaml`: brand name & voice, video timing/size, LLM model, image provider, voiceover voice, hashtag base list.

### Notes

- Scripts are generated **fresh** for your product each run — templates/LLM write original copy from your product data; nothing is copied from other creators.
- Commission/income results depend on products, niche, and content quality — the pipeline automates production, not guarantees.
- Products get attached to the video manually via TikTok's basket during upload (per-video affiliate link).

### Repo layout

```
run.py                  # CLI entry point (research · trending · run)
config.yaml             # pipeline configuration
data/sample_products.csv# demo beauty catalog (8 products)
tests/fixtures/         # saved FastMoss page sample for offline parser tests
docs/research-faceless-photo-content.md   # faceless/photo-format study (PH beauty)
pipeline/
  fastmoss.py           # FastMoss trending page fetch + parse → CSV
  research.py           # load + opportunity ranking
  scripts.py            # hook/points/CTA/caption (LLM or templates)
  images.py             # scene images (OpenAI or Pillow cards)
  voiceover.py          # optional edge-tts
  video.py              # text compositing + moviepy assembly
  publish.py            # caption/checklist/manifest packaging
```
