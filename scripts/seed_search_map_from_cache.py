#!/usr/bin/env python
"""从明文缓存回填 search 字体映射：把 font_mapping_search.json 缺失的码位补上。

原理：用浏览器内 fetch 拉当前 query 的 raw（含 PUA 混淆），对每个未收录码位，
找详情页缓存里与该书对齐（_cache_matches_raw）的明文，按位置取出真实字符；
同一码位在多本书上“全体一致”才写入。这是详情页真值回填，不是猜。

注意：search 与 library 用不同/轮换混淆字体，绝不能直接复用 library 映射
（实测 9/9 不一致）。本脚本只信任“raw 对齐明文缓存”得到的字符。

用法：
  python scripts/seed_search_map_from_cache.py 重生 --top 30
  python scripts/seed_search_map_from_cache.py 重生 --dry-run   # 只打印不写
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from search import (  # noqa: E402
    _fetch_raw,
    _load_plaintext_cache,
    _normalize_plain_entry,
    _cache_matches_raw,
    _is_pua,
)
from fontmap import get_search_mapping  # noqa: E402

SEARCH_MAP_PATH = os.path.join(HERE, "font_mapping_search.json")


def collect_votes(raw, cache):
    """返回 {pua_char: Counter(real_char)}，仅统计与缓存对齐的书籍。"""
    votes: dict[str, Counter] = defaultdict(Counter)
    for b in raw:
        bid = str(b.get("book_id") or "").strip()
        cached = _normalize_plain_entry(cache.get(bid))
        if not cached.get("name"):
            continue
        if not _cache_matches_raw(b, cached):
            continue
        for f, pk in (("book_name", "name"), ("author", "author"), ("book_abstract", "abs")):
            rv = b.get(f) or ""
            plain = cached.get(pk) or ""
            if not plain:
                continue
            for i, ch in enumerate(rv):
                if _is_pua(ch) and i < len(plain):
                    tc = plain[i]
                    if not _is_pua(tc):
                        votes[ch][tc] += 1
    return votes


def main():
    ap = argparse.ArgumentParser(description="从明文缓存回填 search 字体映射")
    ap.add_argument("query", nargs="?", default="重生")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--min-votes", type=int, default=1, help="最少一致票数（默认 1）")
    ap.add_argument("--dry-run", action="store_true", help="只打印可补录项，不写文件")
    args = ap.parse_args()

    smap = get_search_mapping() or {}
    cache = _load_plaintext_cache()
    raw = _fetch_raw(
        args.query,
        args.top,
        headless=True,
        page_count=1,
        session_path=None,
        use_session=True,
    )
    if not raw:
        print("[warn] 搜索返回空（会话可能失效或被风控），未补录任何码位。", file=sys.stderr)
        return

    votes = collect_votes(raw, cache)
    added: dict[str, str] = {}
    skipped_no_consensus: list[str] = []
    for cp, cnt in votes.items():
        if cp in smap:
            continue
        if not cnt:
            continue
        best, n = cnt.most_common(1)[0]
        total = sum(cnt.values())
        if n >= args.min_votes and n == total:
            added[cp] = best
        else:
            skipped_no_consensus.append(f"U+{ord(cp):04X}(票数 {dict(cnt)})")

    print(f"扫描到 {len(votes)} 个未收录码位，可一致补录 {len(added)} 个：")
    for cp, ch in sorted(added.items(), key=lambda kv: ord(kv[0])):
        print(f"  U+{ord(cp):04X} -> {ch!r}")
    if skipped_no_consensus:
        print("跳过（无一致共识）：", ", ".join(skipped_no_consensus))

    if args.dry_run:
        return
    if not added:
        print("无需写入。")
        return

    smap.update(added)
    with open(SEARCH_MAP_PATH, "w", encoding="utf-8") as f:
        json.dump(smap, f, ensure_ascii=False, indent=2)
    print(f"已写入 {SEARCH_MAP_PATH}（新增 {len(added)} 条，总计 {len(smap)} 条）")


if __name__ == "__main__":
    main()
