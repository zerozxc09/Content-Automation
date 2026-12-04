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


def cmd_trending(args: argparse.Namespace) -> int:
    from pipeline.fastmoss import write_csv

    cfg = cfgmod.load_config()
    tcfg = cfg.get("research", {}).get("trending", {})

    source = (args.source or tcfg.get("source", "findniche")).lower()
    category = args.category if args.category is not None else tcfg.get("category")
    country = args.country if args.country is not None else tcfg.get("country")
    limit = args.limit or int(tcfg.get("limit", 12))
    src = Path(args.from_file) if args.from_file else None

    if source == "findniche":
        from pipeline import findniche

        if not category or str(category).lower() == "all" or not country:
            print("    findniche needs both --category and --country "
                  "(per-country category pages), e.g. "
                  '--category "Beauty & Personal Care" --country PH')
            return 1
        url = args.url or findniche.build_url(str(category), str(country))
        default_out = "data/findniche_products.csv"
        print(f"\n🔎 FindNiche trending — {src or url}")
        products = findniche.fetch_trending(
            url, from_file=src, dump=args.dump,
            category=str(category), country=str(country),
        )
        print(f"    parsed {len(products)} products")
    else:
        from pipeline import fastmoss

        url = args.url or tcfg.get("url") or fastmoss.DEFAULT_URL
        default_out = "data/fastmoss_products.csv"
        print(f"\n🔎 FastMoss trending — {src or url}")
        products = fastmoss.fetch_trending(url=url, from_file=src, dump=args.dump)
        print(f"    parsed {len(products)} products")
        products = fastmoss.filter_products(products, category=category, country=country)

    out = Path(args.out) if args.out else cfgmod.resolve(default_out)
    if not products:
        hint = ""
        if source != "findniche":
            hint = " (for the FastMoss US ranking page try --country US)"
        print(f"    no products matched category={category!r} country={country!r}{hint}")
        return 1
    products = products[:limit]
    for i, p in enumerate(products, 1):  # keep ids sequential after the limit cut
        p["id"] = f"{'FN' if source == 'findniche' else 'FM'}-{i:03d}"

    write_csv(out, products)
    ranked = research.score_products(products)

    print(f"\n📈 Trending in {category or 'all categories'}"
          f"{f' · {country}' if country and country.lower() != 'all' else ''}\n")
    print(research.format_table(ranked))
    print(f"\n    saved {len(products)} products → {out}")
    print("    (scores are volume-driven: 7-day orders — growth/commission need the paid API)\n")
    print(f"Next: .venv/bin/python run.py run --data {out} --product {ranked[0]['id']}\n")
    return 0


def flow_doctor(url) -> int:
    """Check every link of the chain: server → token → Chrome → CDP → Google egress."""
    import os
    import shutil
    import socket
    from urllib.parse import urlparse
    from urllib.request import urlopen

    url = url or "http://127.0.0.1:8787"
    ok_all = True

    def check(label, ok, detail=""):
        nonlocal ok_all
        mark = "✅" if ok else "❌"
        if not ok:
            ok_all = False
        print(f"  {mark} {label}" + (f" — {detail}" if detail else ""))

    print(f"\n🩺 flow-mcp doctor  ({url})\n")

    # 1. server
    try:
        with urlopen(url + "/api/health", timeout=3) as r:
            check("flow-mcp server", r.status == 200, "reachable")
    except Exception as exc:
        check("flow-mcp server", False, f"{exc} — start it: cd flow-mcp && npm start")

    # 2. token
    token_file = os.path.expanduser(os.environ.get("FLOW_MCP_HOME", "~/.flow-mcp") + "/token") \
        if os.environ.get("FLOW_MCP_HOME") else os.path.expanduser("~/.flow-mcp/token")
    has_token = os.path.isfile(token_file) and os.path.getsize(token_file) > 0
    check("auth token", has_token, token_file if has_token else f"missing {token_file} — npm run login")

    # 3. chrome
    chrome = os.environ.get("FLOW_MCP_CHROME") or shutil.which("google-chrome") \
        or shutil.which("chromium") or shutil.which("chromium-browser")
    if chrome and os.path.isfile(chrome):
        check("Chrome binary", True, chrome)
    else:
        check("Chrome binary", False,
              "install Chrome or set FLOW_MCP_CHROME (e.g. a Chromium executable)")

    # 4. CDP port
    cdp_port = int(os.environ.get("FLOW_MCP_CDP_PORT", "9333"))
    try:
        with socket.create_connection(("127.0.0.1", cdp_port), timeout=2):
            check(f"CDP port :{cdp_port}", True, "Chrome debug endpoint up")
    except OSError:
        check(f"CDP port :{cdp_port}", False, "not up yet (flow-mcp launches Chrome on demand)")

    # 5. Google egress — the make-or-break check (TCP may pass while TLS is cut)
    host = "flow.google.com"
    try:
        import ssl
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        raw = socket.socket(infos[0][0], infos[0][1], infos[0][2])
        raw.settimeout(5)
        raw.connect(infos[0][4])
        try:
            tls = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
            tls.close()
            check(f"egress {host}:443", True, "TLS handshake ok")
        finally:
            raw.close()
    except Exception as exc:
        check(f"egress {host}:443", False,
              f"{type(exc).__name__} — generation needs a TLS path to Google "
              "(works on your machine; locked-down sandboxes cut it after TCP)")

    print("\n" + ("🎉 All checks passed — `python run.py flow --prompt ...` is ready."
                  if ok_all else
                  "⚠️  Fix the ❌ items above, then re-run: python run.py flow --doctor\n"))
    return 0 if ok_all else 1


def cmd_flow(args: argparse.Namespace) -> int:
    """Generate an AI video clip with Google Flow via a local flow-mcp server."""
    from pipeline.flow import FlowClient, FlowError

    cfg = cfgmod.load_config()
    fcfg = cfg.get("flow", {})

    if args.doctor:
        return flow_doctor(args.url or fcfg.get("url"))

    client = FlowClient(url=args.url or fcfg.get("url"))
    try:
        if args.status:
            st = client.status()
            flow_info = st.get("flow") or {}
            print("\n🌊 Flow session")
            print(f"   plan    : {flow_info.get('plan', '?')}")
            print(f"   credits : {flow_info.get('credits', '?')}")
            jobs = st.get("jobs") or []
            print(f"   jobs    : {len(jobs)} in queue")
            print(f"   outputs : {st.get('output_root', '?')}\n")
            return 0

        if not args.prompt:
            print("   --prompt is required (or use --status)")
            return 1

        project = args.project or fcfg.get("project", "GlowFinds")
        print(f"\n🌊 Google Flow — generating clip for project '{project}'")
        print(f"   prompt : {args.prompt[:100]}{'…' if len(args.prompt) > 100 else ''}")
        print(f"   specs  : {args.duration}s · {args.aspect} · {args.resolution} "
              f"· cap {args.max_credits} credits")

        res = client.generate_video(
            prompt=args.prompt,
            project=project,
            duration=args.duration,
            aspect_ratio=args.aspect,
            resolution=args.resolution,
            max_credits=args.max_credits,
            model=args.model,
            wait=not args.no_wait,
        )
        if res["files"]:
            print("\n✅ Clip(s) ready:")
            for f in res["files"]:
                print(f"   {f}")
        else:
            print(f"\n⏳ Jobs queued — output dir: {res.get('output_dir')}")
            print("   Re-check with: python run.py flow --status (or add --wait next time)")
        return 0
    except FlowError as exc:
        print(f"\n❌ {exc}")
        return 1


def _dl_link(path: Path) -> str | None:
    """Direct download URL via the sandbox file server, when running in e2b."""
    import os

    sandbox = os.environ.get("E2B_SANDBOX_ID")
    if not sandbox:
        return None
    try:
        rel = path.resolve().relative_to(cfgmod.resolve("output").resolve())
    except ValueError:
        return None
    return f"https://8080-{sandbox}.e2b.app/{rel.as_posix()}"


def cmd_flow_video(args: argparse.Namespace) -> int:
    """TikTok affiliate workflow: product → script/caption → Google Flow clip → package."""
    import shutil

    from pipeline.flow import FlowClient, FlowError

    cfg = cfgmod.load_config()
    fcfg = cfg.get("flow", {})

    # 1. product selection (same loaders as `run` / `trending`)
    data = Path(args.data) if args.data else cfgmod.resolve(cfg["research"]["data_file"])
    products = research.score_products(research.load_products(data))
    if args.product:
        product = research.get_product(products, args.product)
    elif args.top and args.top > 1:
        product = products[args.top - 1]
    else:
        product = products[0]
    print(f"\n🧵 TikTok affiliate workflow — {product['name']} (score {product.get('opportunity', '?')})")

    # 2. script + caption + hashtags
    print("[1/4] Script…")
    script = scripts.generate_script(product, cfg)
    print(f"      hook: {script['hook']}")

    # 3. Flow scene prompt
    prompt = scripts.flow_scene_prompt(product, script, extra=args.extra or "")
    print("[2/4] Flow prompt built "
          f"({fcfg.get('aspect_ratio', '9:16')} · {args.duration or fcfg.get('duration', 5)}s · "
          f"cap {args.max_credits or fcfg.get('max_credits', 15)} credits)")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = cfgmod.resolve("output") / f"flow_{stamp}_{product['id']}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # 4. generate with Google Flow (your credits) — package is written either way
    print("[3/4] Google Flow generation…")
    video: Path | None = None
    flow_error: str | None = None
    try:
        client = FlowClient(url=args.url or fcfg.get("url"))
        res = client.generate_video(
            prompt=prompt,
            project=args.project or fcfg.get("project", "GlowFinds"),
            duration=int(args.duration or fcfg.get("duration", 5)),
            aspect_ratio=args.aspect or fcfg.get("aspect_ratio", "9:16"),
            resolution=args.resolution or fcfg.get("resolution", "360p"),
            max_credits=int(args.max_credits or fcfg.get("max_credits", 15)),
            model=args.model,
            wait=not args.no_wait,
        )
        outs = res.get("files") or []
        if outs:
            if len(outs) == 1:
                video = run_dir / "video.mp4"
            else:
                (run_dir / "clips").mkdir(exist_ok=True)
                video = run_dir / "clips" / Path(outs[0]).name
            shutil.copy2(outs[0], video)
            print(f"      ✅ {video.name} ({video.stat().st_size / 1_000_000:.1f} MB)")
        else:
            flow_error = f"jobs queued, output dir: {res.get('output_dir')} (re-run with --wait)"
            print(f"      ⏳ {flow_error}")
    except FlowError as exc:
        flow_error = str(exc)
        print(f"      ⚠️  {flow_error}")

    # 5. package (caption/hashtags/prompt/checklist always; video when available)
    print("[4/4] Packaging…")
    files = publish.build_flow_package(
        product, script, prompt, cfg, run_dir,
        generator=script["generator"], video_path=video, flow_error=flow_error,
    )

    print("\n✅ Workflow package:\n")
    for key, path in files.items():
        link = _dl_link(path)
        print(f"   {key:<10} {path}" + (f"\n              ↓ {link}" if link else ""))
    print("\n caption.txt preview:\n")
    print("   " + files["caption"].read_text(encoding="utf-8").strip().replace("\n", "\n   "))
    if flow_error:
        print("\n⚠️  Video not generated here — see pending.md. "
              "Everything else is ready to post.\n")
        return 1
    print("\nFollow checklist.md to post manually. 🚀\n")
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

    if args.photos:
        # ── Photo mode: export a TikTok photo carousel instead of a video ──
        from pipeline.video import compose_scene, scene_texts

        print("[3/4] Composing photo slides…")
        photo_dir = run_dir / "photos"
        photo_dir.mkdir(exist_ok=True)
        scenes = scene_texts(script, product)
        imgs = list(img_paths)
        while len(imgs) < len(scenes):
            imgs.append(imgs[-1])
        slides = [
            compose_scene(img, text, role, i, cfg, photo_dir / f"photo_{i + 1:02d}.png")
            for i, ((role, text), img) in enumerate(zip(scenes, imgs))
        ]
        print(f"      {len(slides)} slides · 1080x1920")
        print("[4/4] Packaging…")
        files = publish.build_photo_package(
            product, script, slides, cfg, run_dir,
            generator=script["generator"], image_provider=img_provider,
        )
    else:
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

    p_flow = sub.add_parser(
        "flow",
        help="generate an AI video clip with Google Flow via local flow-mcp (your credits)",
    )
    p_flow.add_argument("--prompt", help="what the clip should show (English)")
    p_flow.add_argument("--status", action="store_true", help="show Flow session, plan & credits")
    p_flow.add_argument("--doctor", action="store_true",
                        help="check server, token, Chrome, CDP & Google egress")
    p_flow.add_argument("--project", help="output folder name (default: config flow.project)")
    p_flow.add_argument("--duration", type=int, default=None, help="seconds, 3–15 (default: config)")
    p_flow.add_argument("--aspect", default=None, choices=["9:16", "16:9"],
                        help="9:16 for TikTok (default: config)")
    p_flow.add_argument("--resolution", default=None, choices=["360p", "720p"],
                        help="360p costs 1/3 the credits (default: config)")
    p_flow.add_argument("--max-credits", type=int, default=None,
                        help="safety cap — scene skipped if Flow quotes more (default: config)")
    p_flow.add_argument("--model", help="e.g. 'Omni 1.2 Flash' (Flow's default video model)")
    p_flow.add_argument("--url", help="flow-mcp server URL (default config/env)")
    p_flow.add_argument("--no-wait", action="store_true", help="queue and return immediately")
    p_flow.set_defaults(func=cmd_flow)

    p_fv = sub.add_parser(
        "flow-video",
        help="TikTok affiliate workflow: product → script → Google Flow clip → upload package",
    )
    p_fv.add_argument("--data", help="path to CSV/JSON product export")
    p_fv.add_argument("--product", help="product id (default: top-ranked)")
    p_fv.add_argument("--top", type=int, default=1, help="rank position when no --product (default 1)")
    p_fv.add_argument("--extra", help="extra visual direction appended to the Flow prompt")
    p_fv.add_argument("--duration", type=int, help="seconds 3–15 (default: config)")
    p_fv.add_argument("--aspect", choices=["9:16", "16:9"], help="default: config (9:16)")
    p_fv.add_argument("--resolution", choices=["360p", "720p"], help="default: config (360p)")
    p_fv.add_argument("--max-credits", type=int, help="per-scene credit cap (default: config)")
    p_fv.add_argument("--model", help="Flow video model override")
    p_fv.add_argument("--project", help="Flow output folder (default: config)")
    p_fv.add_argument("--url", help="flow-mcp server URL (default config/env)")
    p_fv.add_argument("--no-wait", action="store_true", help="queue and return immediately")
    p_fv.set_defaults(func=cmd_flow_video)

    p_tr = sub.add_parser("trending", help="pull trending products for your niche (FindNiche/FastMoss)")
    p_tr.add_argument("--source", choices=["findniche", "fastmoss"],
                      help="data source (default: config research.trending.source)")
    p_tr.add_argument("--url", help="override the ranking URL")
    p_tr.add_argument("--category", help='niche filter, e.g. "Beauty & Personal Care" (default: config)')
    p_tr.add_argument("--country", help="country code filter, e.g. US (default: config)")
    p_tr.add_argument("--limit", type=int, help="max products to keep (default: config, 12)")
    p_tr.add_argument("--out", help="output CSV path (default data/fastmoss_products.csv)")
    p_tr.add_argument("--from-file", help="parse a saved page copy instead of fetching")
    p_tr.add_argument("--dump", help="save the raw fetched HTML to this path (debugging)")
    p_tr.set_defaults(func=cmd_trending)

    p_run = sub.add_parser("run", help="build a video package for one product")
    p_run.add_argument("--product", help="product id, e.g. P003")
    p_run.add_argument("--top", type=int, help="use the Nth ranked product instead of id")
    p_run.add_argument("--data", help="path to CSV/JSON product export")
    p_run.add_argument("--no-tts", action="store_true", help="skip voiceover")
    p_run.add_argument("--photos", action="store_true",
                       help="export a TikTok photo-mode carousel instead of a video")
    p_run.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
