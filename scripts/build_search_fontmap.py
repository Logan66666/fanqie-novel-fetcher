# -*- coding: utf-8 -*-
"""反推 search 接口专用 PUA 字体映射 -> scripts/font_mapping_search.json。

方法（无需字体文件 / 无需 OCR）：
  1. 多个种子关键词跑 search，收集书的原始 PUA 书名 / 简介 + book_id；
  2. 对每本书抓详情页 /page/{id}（整页明文，0 个 PUA 字符）：
       - 从 <title> 取明文书名，与 API 的 PUA 书名逐字对齐（同文字，可靠）；
       - 从 window.__INITIAL_STATE__ 取明文简介，与 API 的 PUA 简介对齐，
         仅当非 PUA 前缀一致（该书简介未被作者改过）才采信；
  3. 按码位投票（多书共识）汇总成映射。

search 与 library 用不同混淆字体，故本映射独立于 font_mapping_library.json。
用法：
  python build_search_fontmap.py                 # 默认 14 个种子、上限 300 本
  python build_search_fontmap.py --queries 修仙,都市 --limit 80
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import ssl
import sys
import time
import urllib.request
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from search import _fetch_raw  # noqa: E402
from client import BASE, browser_session, SESSION_PATH, human_sleep  # noqa: E402

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

SEEDS = ["修仙", "都市", "玄幻", "系统", "末世", "甜宠", "历史古代", "神豪",
         "穿越", "重生", "赘婿", "种田", "无限流", "克苏鲁", "萌宝", "团宠"]

# 明文缓存：book_id -> {"name":..,"author":..,"abs":..}；同一本书只抓一次，重跑直接复用。
# 这是比代理池更稳的防封手段——已抓过的书不再触网。
CACHE_PATH = os.path.join(HERE, ".plaintext_cache.json")


def load_plaintext_cache() -> dict:
    if os.path.exists(CACHE_PATH):
        try:
            return json.load(open(CACHE_PATH, encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_plaintext_cache(cache: dict) -> None:
    tmp = CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    os.replace(tmp, CACHE_PATH)


class ProxyPool:
    """可选代理池：从文件逐行读取代理地址，轮换使用。无文件则为空（直连）。"""

    def __init__(self, path: str | None):
        self.proxies: list[str] = []
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        self.proxies.append(line)
        self.i = 0

    def __bool__(self) -> bool:
        return bool(self.proxies)

    def next(self) -> str | None:
        if not self.proxies:
            return None
        p = self.proxies[self.i % len(self.proxies)]
        self.i += 1
        return p


def pua(c: str) -> bool:
    return 0xE000 <= ord(c) <= 0xF8FF


def fetch_page(bid: str, proxy: str | None = None):
    url = f"https://fanqienovel.com/page/{bid}"
    handlers = []
    if proxy:
        from urllib.request import ProxyHandler
        handlers.append(ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers) if handlers else urllib.request
    try:
        return opener.open(
            urllib.request.Request(url, headers={"User-Agent": UA}),
            timeout=8, context=ctx,
        ).read().decode("utf-8", "replace")
    except Exception:
        return None


def plain_name(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    t = m.group(1) if m else ""
    name = t.split("完整版在线免费阅读")[0].strip()
    if not name:  # 退路：JSON-LD headline
        m2 = re.search(r'"headline":"((?:[^"\\]|\\.)*)"', html)
        if m2:
            name = m2.group(1).split("完整版在线免费阅读")[0].strip()
    if not name:  # 再退路：截到第一个下划线
        name = t.split("_")[0].strip()
    # 去掉可能存在的书名号《》，与 API 明文名对齐（API 名不含《》）
    name = name.strip("《》").strip()
    return name


def plain_author(html: str) -> str:
    """从详情页 JSON-LD / meta 取明文作者名（与 API 的 PUA 作者名对齐）。"""
    # JSON-LD: "author":"..."
    m = re.search(r'"author"\s*:\s*"([^"]*)"', html)
    if m and m.group(1).strip():
        return m.group(1).strip()
    # <meta name="author" content="...">
    m2 = re.search(r'<meta[^>]+name="author"[^>]+content="([^"]*)"', html, re.I)
    if m2 and m2.group(1).strip():
        return m2.group(1).strip()
    return ""


def state_abstract(html: str):
    m = re.search(r"window\.__INITIAL_STATE__=(.*?)</script>", html, re.S)
    if not m:
        return None
    blob = m.group(1).rstrip().rstrip(";")
    try:
        obj = json.loads(blob)
    except Exception:
        mm = re.search(r'"abstract":"([^"]*)"', html)
        return mm.group(1) if mm else None

    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "abstract" and isinstance(v, str):
                    return v
                stack.append(v)
        elif isinstance(o, list):
            stack.extend(o)
    return None


def consistent_prefix(api_abs: str, real_abs: str) -> bool:
    """非 PUA 位置是否逐字一致（判断该书简介是否与 API 同步，未被作者改写）。"""
    n = min(len(api_abs), len(real_abs))
    checked = 0
    for k in range(n):
        a = api_abs[k]
        if pua(a):
            continue
        checked += 1
        if a != real_abs[k]:
            return False
    return checked > 0


def _fetch_page_browser(pg, bid: str, wait: int = 2000) -> str | None:
    """用已打开的浏览器页面导航到详情页，返回整页 HTML（抗 urllib 限流/JS 挑战）。"""
    try:
        pg.goto(f"{BASE}/page/{bid}", wait_until="domcontentloaded", timeout=30000)
        pg.wait_for_timeout(wait)
        return pg.content()
    except Exception:
        return None


def _fetch_page_browser_proxy(bid: str, proxy: str, headless: bool = True, wait: int = 2000) -> str | None:
    """每次用独立浏览器上下文（绑定一个代理）抓取详情页——配合代理池轮换，单 IP 被封不影响整体。"""
    pw, browser, context = browser_session(headless=headless, proxy=proxy)
    try:
        pg = context.new_page()
        return _fetch_page_browser(pg, bid, wait=wait)
    finally:
        context.close()
        browser.close()
        pw.stop()


def _align(html, rname, rabs, rauthor, votes: dict):
    """从详情页 HTML 中抽取明文名/作者/简介，与 API 的 PUA 文本按码位投票。"""
    _align_texts(plain_name(html), plain_author(html), state_abstract(html),
                 rname, rabs, rauthor, votes)


def _align_texts(pname, pauthor, pabs, rname, rabs, rauthor, votes: dict):
    """用已抽出的明文文本做码位投票（供缓存命中路径复用，无需重新抓 HTML）。"""
    for k, ch in enumerate(rname):
        if pua(ch) and k < len(pname):
            votes.setdefault(ch, Counter())[pname[k]] += 1
    if pauthor:
        for k, ch in enumerate(rauthor):
            if pua(ch) and k < len(pauthor):
                votes.setdefault(ch, Counter())[pauthor[k]] += 1
    if pabs and consistent_prefix(rabs, pabs):
        for k, ch in enumerate(rabs):
            if pua(ch) and k < len(pabs):
                votes.setdefault(ch, Counter())[pabs[k]] += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", default=",".join(SEEDS))
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--page-count", type=int, default=10, help="每页返回条数（传给 search 接口）")
    ap.add_argument("--limit", type=int, default=300, help="最多抓多少本书的详情页")
    ap.add_argument("--min-votes", type=int, default=2, help="码位入选所需最少票数")
    ap.add_argument("--sleep", type=float, default=1.0, help="每本详情页之间的间隔秒数（避开站方限流）")
    ap.add_argument("--via", choices=["browser", "urllib"], default="browser",
                    help="详情页抓取方式：browser=浏览器内导航(默认，抗限流)；urllib=纯 HTTP(易被限流)")
    ap.add_argument("--proxy-file", default=None,
                    help="代理池文件：每行一个代理地址(http://host:port 等)。启用后按 book 轮换，"
                         "规避单 IP 对 /page/ 路由的限流。留空则直连。")
    ap.add_argument("--out", default=os.path.join(HERE, "font_mapping_search.json"))
    ap.add_argument("--show", action="store_true", help="显示浏览器（调试）")
    ap.add_argument("--no-session", action="store_true",
                    help="不使用持久化会话，强制空白上下文（会重新触发滑块，仅用于排障）")
    ap.add_argument("--target-codes", default="",
                    help="目标 PUA 码位（逗号分隔 hex，如 E3F0,E3F5）；全部达到 min-votes 则提前停止。"
                         "不填则无目标、跑满 --limit。")
    ap.add_argument("--wait-timeout", type=int, default=500,
                    help="详情页 goto 后额外等待 ms（默认 500，番茄 SSR 够用；保险值 2000）")
    args = ap.parse_args()

    target_set: set[str] = set()
    if args.target_codes:
        for h in args.target_codes.split(","):
            h = h.strip()
            if h:
                target_set.add(chr(int(h, 16)))
        if target_set:
            print(f"[目标] {len(target_set)} 个残码待覆盖，全部达到 min_votes≥{args.min_votes} 后提前停止")

    # 提前加载已有映射，供脏书排序判断用
    existing_mapping: dict[str, str] = {}
    if os.path.exists(args.out):
        try:
            existing_mapping = json.load(open(args.out, encoding="utf-8"))
            print(f"已有映射 {len(existing_mapping)} 条（将用于脏书排序和合并）")
        except Exception:
            print(f"⚠️ 现有映射文件 {args.out} 读取失败，将忽略。")

    pool = ProxyPool(args.proxy_file)
    if pool:
        print(f"[代理池] 已加载 {len(pool.proxies)} 个代理，将按 book 轮换抓取详情页")

    # 持久化会话：未用代理池时复用（绕过风控滑块）；用代理池则每代理各自独立，不注入会话。
    use_session = not args.no_session
    sp = SESSION_PATH if (use_session and not pool) else None
    if use_session and not pool:
        print(f"[会话] 复用持久化会话：{sp}（不存在则空白上下文；失效请重跑 fanqie.py auth）")

    seeds = [q.strip() for q in args.queries.split(",") if q.strip()]

    # 1) 收集原始 PUA 数据（搜索接口若启用代理池则按种子轮换）
    seen = set()
    books = []  # (bid, raw_name, raw_abstract, raw_author)
    for q in seeds:
        try:
            raw = _fetch_raw(q, args.top, headless=not args.show, page_count=args.page_count,
                            proxy=pool.next() if pool else None,
                            use_session=use_session, session_path=sp)
        except Exception as e:
            print(f"[warn] 搜索 {q!r} 失败: {e}", file=sys.stderr)
            continue
        for b in raw:
            bid = b.get("book_id")
            if bid in seen:
                continue
            seen.add(bid)
            books.append((bid, b.get("book_name") or "", b.get("book_abstract") or "", b.get("author") or ""))
        print(f"种子 {q!r}: 累计 {len(books)} 本")

    # 1b) 复用本地已有 search 样本（含真实 PUA 码位 + book_id），提高对搜索失败的抗性
    sample_dir = os.path.join(os.path.dirname(HERE), "samples", "search")
    if os.path.isdir(sample_dir):
        for sf in sorted(glob.glob(os.path.join(sample_dir, "*.json"))):
            try:
                for row in json.load(open(sf, encoding="utf-8")):
                    bid = row.get("book_id")
                    if not bid or bid in seen:
                        continue
                    seen.add(bid)
                    books.append((bid, row.get("book_name") or "", row.get("book_abstract") or "", row.get("author") or ""))
            except Exception as e:
                print(f"[warn] 读取样本 {sf} 失败: {e}", file=sys.stderr)
        print(f"样本复用: 累计 {len(books)} 本")

    # 脏书优先：按「含未映射 PUA 码位数」降序排列（已有映射 + library 映射均视为已覆盖）。
    if books:
        covered = set(existing_mapping.keys())
        def _dirtiness(book):
            _, rname, rabs, rauthor = book
            return sum(1 for c in (rname + rabs + rauthor) if pua(c) and c not in covered)
        books.sort(key=_dirtiness, reverse=True)
        top_d = _dirtiness(books[0]) if books else 0
        print(f"脏书优先：共 {len(books)} 本，最脏本含 {top_d} 个未映射 PUA")

    # 2) 抓详情页对齐（默认浏览器内导航，抗 urllib 限流/JS 挑战；--via urllib 可退回）
    #    先查明文缓存：已抓过的书直接复用，不触网（核心防封手段）；未命中再按代理池轮换抓取。
    cache = load_plaintext_cache()
    cache_hit = 0
    votes: dict[str, Counter] = {}
    processed = 0

    EMPTY_ABORT = 5  # 连续 N 本详情页空响应即判定被封，提前中止（不再浪费整轮抓空）
    state = {"streak": 0}

    def _record(bid, rname, rabs, rauthor, html):
        """html=None 表示走缓存命中；否则抓取结果写入缓存并投票（新抓结果立即落盘）。返回 'ok'/'cached'/'empty'。"""
        nonlocal processed, cache_hit
        if html:
            pn, pa, pab = plain_name(html), plain_author(html), state_abstract(html)
            cache[bid] = {"name": pn, "author": pa, "abs": pab}
            _align_texts(pn, pa, pab, rname, rabs, rauthor, votes)
            save_plaintext_cache(cache)  # 每抓一本就立即落盘，中断也不丢
            processed += 1
            return "ok"
        if bid in cache and cache[bid].get("name"):
            cache_hit += 1
            c = cache[bid]
            _align_texts(c["name"], c.get("author", ""), c.get("abs", ""),
                         rname, rabs, rauthor, votes)
            processed += 1
            return "cached"
        processed += 1
        return "empty"  # html 为空且缓存无命中（疑似被封 / 不可达）

    def _tick(status) -> bool:
        if status == "empty":
            state["streak"] += 1
        else:
            state["streak"] = 0
        if state["streak"] >= EMPTY_ABORT:
            print(f"⚠️ 连续 {EMPTY_ABORT} 本详情页空响应，疑似当前出口 IP 被封，提前中止本轮"
                  f"（已抓 {processed} 本；保留已有映射+缓存，不写降级文件）。"
                  f"请更换出口 IP 后重试：重启光猫/路由器、切换手机热点，或配置 --proxy-file 代理池轮换。")
            return True
        return False

    def _cached(bid) -> bool:
        return bid in cache and bool(cache[bid].get("name"))

    def _coverage_met() -> bool:
        """所有目标码位是否均已达到 min-votes 票数。无目标时始终返回 False（不提前停止）。"""
        if not target_set:
            return False
        for cp in target_set:
            cnt = votes.get(cp)
            if cnt is None or sum(cnt.values()) < args.min_votes:
                return False
        return True

    W = args.wait_timeout
    if args.via == "browser" and not pool:
        pw, browser, context = browser_session(headless=not args.show, session_path=sp)
        try:
            pg = context.new_page()
            for bid, rname, rabs, rauthor in books:
                if processed >= args.limit:
                    break
                st = _record(bid, rname, rabs, rauthor,
                             None if _cached(bid) else _fetch_page_browser(pg, bid, wait=W))
                if _tick(st):
                    break
                if _coverage_met():
                    print(f"[目标] 全部 {len(target_set)} 个残码已覆盖 (min_votes≥{args.min_votes})，提前停止。")
                    break
                human_sleep(args.sleep)
        finally:
            context.close()
            browser.close()
            pw.stop()
    else:
        for bid, rname, rabs, rauthor in books:
            if processed >= args.limit:
                break
            if _cached(bid):
                st = _record(bid, rname, rabs, rauthor, None)
            elif args.via == "urllib":
                st = _record(bid, rname, rabs, rauthor,
                             fetch_page(bid, proxy=pool.next() if pool else None))
            else:  # browser + 代理池：每本独立上下文轮换代理
                st = _record(bid, rname, rabs, rauthor,
                             _fetch_page_browser_proxy(bid, pool.next(), headless=not args.show, wait=W))
            if _tick(st):
                break
            if _coverage_met():
                print(f"[目标] 全部 {len(target_set)} 个残码已覆盖 (min_votes≥{args.min_votes})，提前停止。")
                break
            human_sleep(args.sleep)

    save_plaintext_cache(cache)
    print(f"明文缓存：本批 {processed} 本，命中复用 {cache_hit} 本，累计缓存 {len(cache)} 本")

    # 3) 汇总（共识）
    mapping = {}
    conflicts = []
    for cp, cnt in votes.items():
        if sum(cnt.values()) < args.min_votes:
            continue
        best, bestn = cnt.most_common(1)[0]
        mapping[cp] = best
        if len(cnt) > 1:
            others = [(c, n) for c, n in cnt.most_common() if c != best]
            if others:
                conflicts.append((cp, best, bestn, others))
    mapping = {k: mapping[k] for k in sorted(mapping, key=ord)}

    # 3b) 与已有映射合并（累加覆盖，本轮新票优先）：复用上方已加载的 existing_mapping
    if existing_mapping:
        # 安全闸门：本轮反推不能少于已有映射（防被封时的部分抓取把文件降级/清空）
        if len(mapping) < len(existing_mapping):
            print(f"⚠️ 本轮反推 {len(mapping)} 条 < 已有 {len(existing_mapping)} 条，保留现有文件不降级。")
            return
        merged = dict(existing_mapping)
        merged.update(mapping)  # 本轮反推覆盖旧（同码位以本轮共识为准）
        mapping = {k: merged[k] for k in sorted(merged, key=ord)}
        print(f"合并现有映射 {len(existing_mapping)} 条 -> 本轮后共 {len(mapping)} 条")
    if not mapping:
        print("⚠️ 本轮未反推出任何映射（疑似详情页被限流/不可达），未写入，保留现有文件。"
              "若为 IP 空响应封禁，请更换出口 IP 后重试：重启光猫/路由器、切换手机热点，或配置 --proxy-file 代理池轮换。")
        return

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=0)

    print(f"\n生成 {args.out}: {len(mapping)} 条映射（候选码位共 {len(votes)}）")
    if conflicts:
        print(f"⚠️ {len(conflicts)} 个码位存在分歧（已取多数票）：")
        for cp, best, bn, others in conflicts[:20]:
            print(f"  U+{ord(cp):04X}: 取 {best!r}({bn}) 反对 {others}")
    # 与 library 映射对比，印证"两套字体"
    lib = json.load(open(os.path.join(HERE, "font_mapping_library.json"), encoding="utf-8"))
    both = {k for k in mapping if k in lib}
    diff = [k for k in both if mapping[k] != lib[k]]
    print(f"与 library 映射交集 {len(both)}；真字不同（字体不同）{len(diff)} 个")
    print("  示例不同:", [(f"U+{ord(k):04X}", lib[k], mapping[k]) for k in diff[:8]])


if __name__ == "__main__":
    main()
