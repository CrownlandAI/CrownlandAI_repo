#!/usr/bin/env python3
"""
Generic FAISS builder for Crownland bots.

Usage:
  python3 scripts/ops/build_faiss.py --bot thevoice --include-anti-austrix --force
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / "config/.env")

from backend.core import embeddings  # noqa: E402
from backend.core.paths import get_bot_paths, get_embedding_index_path, get_embeddings_dir  # noqa: E402


def _print_store_info(bot: str) -> None:
    try:
        info = embeddings.store_info(bot)
    except Exception:
        info = None
    if not info:
        print(f"[main] store info unavailable for bot={bot}")
        return
    path = info.get("path")
    print(f"[main] path={path} dim={info.get('dim')} count={info.get('count')}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build FAISS vector stores for a Crownland bot.")
    parser.add_argument("--bot", default="thevoice", help="Bot slug as defined in env/system_map.yaml")
    parser.add_argument(
        "--include-anti-austrix",
        action="store_true",
        help="Also rebuild the dedicated anti-Austrix store",
    )
    parser.add_argument(
        "--anti-only",
        action="store_true",
        help="Only build the anti-Austrix store (skip the main store)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force a rebuild even if a store already exists",
    )
    args = parser.parse_args(argv)

    try:
        bp = get_bot_paths(args.bot)
    except KeyError:
        print(f"[FAIL] bot '{args.bot}' is not defined in env/system_map.yaml", file=sys.stderr)
        return 2

    index_path = get_embedding_index_path(args.bot)
    base_dir = get_embeddings_dir(args.bot)
    print(f"[bot] {bp.name}")
    print(f"[index] {index_path}")
    print(f"[vectorstore dir] {base_dir}")

    main_ok = True
    if not args.anti_only:
        if args.force:
            print("[build] rebuilding main store…")
            main_ok = embeddings.rebuild_store(args.bot, include_anti_austrix=False)
        else:
            print("[build] ensuring main store exists…")
            main_ok = embeddings.ensure_store(args.bot)
        _print_store_info(args.bot)

    anti_ok = True
    anti_count = 0
    if args.include_anti_austrix or args.anti_only:
        print("[build] building anti-Austrix store…")
        anti_ok, anti_count = embeddings.build_anti_austrix_store(args.bot, force=args.force)
        if anti_ok:
            store_dir = base_dir / "anti-austrix"
            print(f"[anti-austrix] path={store_dir} count={anti_count}")
        else:
            print("[anti-austrix] build failed", file=sys.stderr)

    return 0 if main_ok and anti_ok else 1


if __name__ == "__main__":
    sys.exit(main())
