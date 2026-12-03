#!/usr/bin/env python3
"""Content-Automation CLI.

  python run.py research                # rank products by opportunity
  python run.py run --product P003      # build a video for one product
  python run.py run --top 1             # build for the top-ranked product
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

from pipeline import config as cfgmod
from pipeline import publish, research, scripts, voiceover
from pipeline.images import generate_images
from pipeline.video import build_video


def cmd_research(args: argparse.Namespace) -> int:
    cfg = cfgmod.load_config()
    data = Path(args.data) if args.data else cfgmod.resolve(cfg["research"]["data_file"])
    products = research.score_products(research.load_products(data))
    top = products[: args.top] if args.top else products
    print(f"\n📊 Opportunity ranking — {data.name} ({len(products)} products)\n")
    print(research.format_table(top))
    print("\nNext: python run.py run --product <ID>\n")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    cfg = cfgmod.load_config()
    data = Path(args.data) if args.data else cfgmod.resolve(cfg["research"]["data_file"])
    products = research.score_products(research.load_products(data))

    if args.product:
        product = research.get_product(products, args.product)
    else:
        product = products[0]
        if args.top and args.top > 1:
            product = products[args.top - 1]
    print(f"\n🎬 Building video for: {product['name']} (score {product.get('opportunity', '?')})\n")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = cfgmod.resolve("output") / f"{stamp}_{product['id']}"
    run_dir.mkdir(parents=True, exist_ok=True)

    print("[1/4] Writing script…")
    script = scripts.generate_script(product, cfg)
    print(f"      hook: {script['hook']}")
    print(f"      generator: {script['generator']}")

    print("[2/4] Generating scene images…")
    w, h = int(cfg["video"]["width"]), int(cfg["video"]["height"])
    img_paths, img_provider = generate_images(product, script, cfg, run_dir / "scenes", (w, h))
    print(f"      {len(img_paths)} images via {img_provider}")

    print("[3/4] Voiceover…")
    audio = None
    if not args.no_tts:
        audio = voiceover.synthesize(script, cfg, run_dir)
    print(f"      {'voiceover.mp3 ✅' if audio else 'silent (no TTS)'}")

    print("[4/4] Assembling video…")
    video = build_video(product, script, img_paths, cfg, run_dir, audio)
    print(f"      {video} ({video.stat().st_size / 1_000_000:.1f} MB)")

    files = publish.build_package(
        product, script, video, cfg, run_dir,
        generator=script["generator"], image_provider=img_provider, has_audio=bool(audio),
    )

    print("\n✅ Done — your upload package:\n")
    for key, path in files.items():
        print(f"   {key:<10} {path}")
    print("\n caption.txt preview:\n")
    print("   " + files["caption"].read_text(encoding="utf-8").strip().replace("\n", "\n   "))
    print("\nFollow checklist.md to post manually. 🚀\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="content-automation", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("research", help="rank products by opportunity")
    p_res.add_argument("--data", help="path to CSV/JSON product export")
    p_res.add_argument("--top", type=int, default=15, help="show top N (default 15)")
    p_res.set_defaults(func=cmd_research)

    p_run = sub.add_parser("run", help="build a video package for one product")
    p_run.add_argument("--product", help="product id, e.g. P003")
    p_run.add_argument("--top", type=int, help="use the Nth ranked product instead of id")
    p_run.add_argument("--data", help="path to CSV/JSON product export")
    p_run.add_argument("--no-tts", action="store_true", help="skip voiceover")
    p_run.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
