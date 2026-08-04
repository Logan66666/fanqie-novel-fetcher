# -*- coding: utf-8 -*-
"""search 专用映射自愈脚本：探测 /page/ 封禁是否解除 -> 解除则浏览器内重建 -> 校验 14/14。

用法（通常由 cooldown 后自动调用）：
  python recover_search_map.py
"""
import sys
import os
import re
import glob
import json
import ssl
import time
import urllib.request
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from client import BASE, browser_session  # noqa: E402
import build_search_fontmap  # noqa: E402
from fontmap import get_search_mapping, decode_text  # noqa: E402

PROBE_BID = "7016295203501771779"  # 独行修仙路


def probe_unblocked() -> bool:
    pw, browser, context = browser_session(headless=True)
    try:
        pg = context.new_page()
        pg.goto(f"{BASE}/page/{PROBE_BID}", wait_until="domcontentloaded", timeout=30000)
        pg.wait_for_timeout(2500)
        return len(pg.title()) > 0
    finally:
        context.close()
        browser.close()
        pw.stop()


def plain_name(html: str) -> str:
    mm = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    t = mm.group(1) if mm else ""
    name = t.split("完整版在线免费阅读")[0].strip() or t.split("_")[0].strip()
    return name.strip("《》").strip()


def verify():
    m = get_search_mapping()
    if not m:
        print("VERIFY: 无 search 映射，跳过")
        return False
    cache = build_search_fontmap.load_plaintext_cache()
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
    ok = bad = checked = 0
    for f in glob.glob(os.path.join(HERE, "..", "samples", "search", "*.json")):
        for row in json.load(open(f, encoding="utf-8")):
            bid = row.get("book_id")
            rname = row.get("book_name") or ""
            if not bid or not rname:
                continue
            decoded = decode_text(rname, mapping=m)
            if any(0xE000 <= ord(c) <= 0xF8FF for c in decoded):
                continue
            real = None
            c = cache.get(bid)
            if c and c.get("name"):
                real = c["name"]  # 优先用本地明文缓存（封禁未解也能验）
            else:
                try:
                    html = urllib.request.urlopen(
                        urllib.request.Request(f"{BASE}/page/{bid}", headers={"User-Agent": UA}),
                        timeout=8, context=ctx).read().decode("utf-8", "replace")
                    real = plain_name(html)
                except Exception:
                    continue
            checked += 1
            if decoded == real:
                ok += 1
            else:
                bad += 1
                print(f"  MISMATCH bid={bid} decode={decoded!r} title={real!r}")
    print(f"VERIFY: 可比对 {checked} 本 | 一致 {ok} | 不一致 {bad}")
    return bad == 0 and checked > 0


def _build_once(proxy_file):
    """跑一次温和的 build（小批量 + 长间隔），返回是否产出映射。"""
    sys.argv = [
        "build_search_fontmap.py",
        "--via", "browser", "--sleep", "3", "--limit", "45", "--top", "20",
        "--queries", "修仙,都市,玄幻,系统,甜宠,历史古代,神豪,穿越",
    ]
    if proxy_file:
        sys.argv += ["--proxy-file", proxy_file]
    build_search_fontmap.main()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--proxy-file", default=None, help="代理池文件（透传给 build_search_fontmap）")
    ap.add_argument("--target", type=int, default=180, help="映射达到该条数即视为完成")
    ap.add_argument("--attempts", type=int, default=6, help="最多尝试轮次（含冷却）")
    ap.add_argument("--cooldown", type=int, default=1500, help="每轮之间冷却秒数（被封时等待解封）")
    args, _ = ap.parse_known_args()

    import build_search_fontmap as bsm
    for i in range(1, args.attempts + 1):
        print(f"\n===== 第 {i}/{args.attempts} 轮 =====")
        print("[探测] /page/ 封禁状态...")
        if not probe_unblocked():
            print(f"  仍被封，冷却 {args.cooldown}s 后重试（不触网，避免加重封禁）")
            if i < args.attempts:
                time.sleep(args.cooldown)
            continue
        print("  [解封] 浏览器内温和重建 search 映射（limit=45, sleep=3）...")
        _build_once(args.proxy_file)
        # 统计当前映射规模
        m = get_search_mapping() or {}
        print(f"  当前 search 映射：{len(m)} 条（目标 {args.target}）")
        if len(m) >= args.target:
            print("  已达到目标条数，停止。")
            break
        print(f"  未达标，冷却 {args.cooldown}s 后继续累加（缓存复用已抓书本）...")
        if i < args.attempts:
            time.sleep(args.cooldown)

    print("\n[校验] 映射正确性（书名 vs 详情页 title / 本地缓存）...")
    ok = verify()
    print("RESULT:", "OK" if ok else "NEEDS_REVIEW")


if __name__ == "__main__":
    main()
