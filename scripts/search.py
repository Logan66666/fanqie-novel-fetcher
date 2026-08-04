"""关键词搜索采集。

接口：GET /api/author/search/search_book/v1
     参数：filter=127,127,127,127, page_count, page_index, query_type=0, query_word=<kw>
说明：需要 a_bogus 签名，必须在浏览器内用 fetch 调用（拦截器自动注入 a_bogus）。

search 的 PUA 混淆不是稳定的字体文件映射：页面字体 URL/哈希可能不变，但 API 返回
的 PUA 码位会随会话/时间轮换。因此本模块不再暴露 fast / verify / truth 三种模式，而是
固定走一条更简单的默认流程：
  1) 先用 font_mapping_search.json 做缓存映射预解码；
  2) 自动抽查少量详情页明文（默认 3 本，优先最脏的结果）；
  3) 若发现映射漂移 / 未知码位，则生成 tools/search_review.html 进入人工复核。
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
from collections import Counter
from datetime import datetime
from html import escape

from client import BASE, SESSION_PATH, browser_session, has_session, human_sleep
from categories import STATUS_MAP
from fontmap import decode_text, get_search_mapping

SEARCH_PATH = "/api/author/search/search_book/v1"
PAGE_COUNT = 10
DEFAULT_PROBE_COUNT = 3
HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
CACHE_PATH = os.path.join(HERE, ".plaintext_cache.json")
GUESS_CACHE_PATH = os.path.join(HERE, ".search_guess_cache.json")
REVIEW_HTML_PATH = os.path.join(REPO_ROOT, "tools", "search_review.html")


def _is_pua(ch: str) -> bool:
    return 0xE000 <= ord(ch) <= 0xF8FF


def _html_with_breaks(text: str) -> str:
    """转成可在 HTML 里逐行对比的安全片段：转义 < > &，并把换行统一成 <br>。

    详情页真值可能含真实换行(0x0A)或字面量 \\n(两字符)；不处理的话前者靠 CSS 勉强显示、
    后者会原样显示成文字，导致与左侧“原始 API”列对不齐。统一转 <br> 后两列换行位置一致。
    """
    if not text:
        return ""
    text = text.replace("\\n", "\n")  # 字面量 \n -> 真实换行
    return escape(text).replace("\n", "<br>")


def _has_pua(s: str | None) -> bool:
    return any(_is_pua(ch) for ch in (s or ""))


def _collect_pua_chars(*texts: str) -> set[str]:
    out = set()
    for s in texts:
        for ch in s or "":
            if _is_pua(ch):
                out.add(ch)
    return out


def _normalize_plain_entry(entry: dict | None) -> dict:
    if not isinstance(entry, dict):
        return {}
    return {
        "name": entry.get("name") or "",
        "author": entry.get("author") or "",
        "abs": entry.get("abs") or "",
        "fetched_at": entry.get("fetched_at") or "",
    }


def _load_plaintext_cache() -> dict:
    if not os.path.exists(CACHE_PATH):
        return {}
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, dict):
                return {}
            return {str(k): _normalize_plain_entry(v) for k, v in data.items()}
    except Exception:
        return {}


def _save_plaintext_cache(cache: dict) -> None:
    tmp = CACHE_PATH + ".tmp"
    normalized = {str(k): _normalize_plain_entry(v) for k, v in cache.items() if _normalize_plain_entry(v).get("name")}
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(normalized, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_PATH)


def _load_guess_cache() -> dict:
    if not os.path.exists(GUESS_CACHE_PATH):
        return {}
    try:
        with open(GUESS_CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_guess_cache(cache: dict) -> None:
    tmp = GUESS_CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp, GUESS_CACHE_PATH)


def _plain_name(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = m.group(1) if m else ""
    name = title.split("完整版在线免费阅读")[0].strip()
    if not name:
        m2 = re.search(r'"headline":"((?:[^"\\]|\\.)*)"', html)
        if m2:
            try:
                name = json.loads('"' + m2.group(1) + '"').split("完整版在线免费阅读")[0].strip()
            except Exception:
                name = m2.group(1).split("完整版在线免费阅读")[0].strip()
    if not name:
        name = title.split("_")[0].strip()
    return name.strip("《》").strip()


def _plain_author(html: str) -> str:
    m = re.search(r'"author"\s*:\s*"((?:[^"\\]|\\.)*)"', html)
    if m:
        try:
            author = json.loads('"' + m.group(1) + '"').strip()
        except Exception:
            author = m.group(1).strip()
        if author:
            return author
    m2 = re.search(r'<meta[^>]+name="author"[^>]+content="([^"]*)"', html, re.I)
    if m2 and m2.group(1).strip():
        return m2.group(1).strip()
    return ""


def _state_abstract(html: str) -> str:
    m = re.search(r"window\.__INITIAL_STATE__=(.*?)</script>", html, re.S)
    if not m:
        return ""
    blob = m.group(1).rstrip().rstrip(";")
    try:
        obj = json.loads(blob)
    except Exception:
        mm = re.search(r'"abstract":"((?:[^"\\]|\\.)*)"', html)
        if not mm:
            return ""
        try:
            return json.loads('"' + mm.group(1) + '"')
        except Exception:
            return mm.group(1)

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
    return ""


def _consistent_prefix(api_abs: str, real_abs: str) -> bool:
    """非 PUA 位置是否逐字一致，用于判断 API 简介与详情页简介是否同源。"""
    n = min(len(api_abs or ""), len(real_abs or ""))
    checked = 0
    for k in range(n):
        a = api_abs[k]
        if _is_pua(a):
            continue
        checked += 1
        if a != real_abs[k]:
            return False
    return checked > 0


def _cache_matches_raw(b: dict, cached: dict | None) -> bool:
    cached = _normalize_plain_entry(cached)
    if not cached.get("name"):
        return False
    raw_name = b.get("book_name") or ""
    raw_author = b.get("author") or ""
    raw_abs = b.get("book_abstract") or ""
    checks = []
    if cached.get("name"):
        checks.append(_consistent_prefix(raw_name, cached.get("name") or ""))
    if cached.get("author"):
        checks.append(_consistent_prefix(raw_author, cached.get("author") or ""))
    if cached.get("abs") and raw_abs:
        checks.append(_consistent_prefix(raw_abs, cached.get("abs") or ""))
    return any(checks)


def _fetch_page_html(pg, bid: str) -> str:
    try:
        pg.goto(f"{BASE}/page/{bid}", wait_until="domcontentloaded", timeout=30000)
        pg.wait_for_timeout(1500)
        html = pg.content()
        if html and _plain_name(html):
            return html
    except Exception:
        return ""
    return ""


def _plaintext_from_html(html: str) -> dict:
    return {"name": _plain_name(html), "author": _plain_author(html), "abs": _state_abstract(html)}


def _probe_score(b: dict, mapping: dict | None) -> int:
    """挑选最值得现场抽查的结果：未知 PUA 越多、关键字段越脏，分越高。"""
    score = 0
    weights = {
        "book_name": 10,
        "author": 6,
        "book_abstract": 1,
    }
    for field, weight in weights.items():
        raw = b.get(field) or ""
        unresolved = sum(1 for ch in raw if _is_pua(ch) and (not mapping or ch not in mapping))
        any_pua = sum(1 for ch in raw if _is_pua(ch))
        score += unresolved * (weight * 5)
        score += any_pua * weight
    return score


def _pick_probe_targets(raw: list[dict], count: int, mapping: dict | None) -> list[dict]:
    if count <= 0:
        return []
    ranked = []
    for idx, b in enumerate(raw):
        ranked.append((-_probe_score(b, mapping), idx, b))
    ranked.sort()
    return [b for _, _, b in ranked[:count]]


def _fetch_plaintexts(raw: list[dict], count: int, headless: bool, session_path: str | None,
                      sleep: float = 0.8, mapping: dict | None = None) -> dict[str, dict]:
    """抓取指定数量结果的详情页明文；优先使用 .plaintext_cache.json，若与当前原始字段不一致则重抓。"""
    if count <= 0 or not raw:
        return {}

    selected = _pick_probe_targets(raw, count, mapping)
    cache = _load_plaintext_cache()
    result: dict[str, dict] = {}
    pending: list[tuple[str, dict]] = []

    for b in selected:
        bid = str(b.get("book_id") or "").strip()
        if not bid:
            continue
        cached = _normalize_plain_entry(cache.get(bid))
        if cached.get("name") and _cache_matches_raw(b, cached):
            result[bid] = cached
        else:
            pending.append((bid, b))

    if not pending:
        return result

    pw, browser, context = browser_session(headless=headless, session_path=session_path)
    try:
        pg = context.new_page()
        empty_streak = 0
        for bid, _ in pending:
            html = _fetch_page_html(pg, bid)
            if not html:
                empty_streak += 1
                if empty_streak >= 3:
                    print("[warn] 连续 3 本详情页为空，疑似 /page/ 路由被当前出口 IP 限流（HTTP 200 空响应，非验证码）。"
                          "请更换出口 IP 后重试：重启光猫/路由器、切换手机热点，或配置 --proxy-file 代理池轮换。",
                          file=sys.stderr)
                    break
                human_sleep(sleep)
                continue
            empty_streak = 0
            item = _plaintext_from_html(html)
            if item.get("name"):
                item["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cache[bid] = item
                result[bid] = item
            human_sleep(sleep)
    finally:
        context.close()
        browser.close()
        pw.stop()

    _save_plaintext_cache(cache)
    return result


def _collect_trusted_plaintexts(raw: list[dict], fetched: dict[str, dict]) -> dict[str, dict]:
    cache = _load_plaintext_cache()
    merged: dict[str, dict] = {}
    for b in raw:
        bid = str(b.get("book_id") or "").strip()
        if not bid:
            continue
        fresh = _normalize_plain_entry(fetched.get(bid))
        cached = _normalize_plain_entry(cache.get(bid))
        if fresh.get("name") and _cache_matches_raw(b, fresh):
            merged[bid] = fresh
        elif cached.get("name") and _cache_matches_raw(b, cached):
            merged[bid] = cached
    return merged


def _vote_text(raw_text: str, plain_text: str, votes: dict[str, Counter]) -> None:
    if not raw_text or not plain_text:
        return
    for k, ch in enumerate(raw_text):
        if _is_pua(ch) and k < len(plain_text):
            votes.setdefault(ch, Counter())[plain_text[k]] += 1


def _runtime_mapping(raw: list[dict], plaintexts: dict[str, dict], base_mapping: dict | None) -> dict | None:
    """从本次详情页明文现场反推一层临时映射；只在本次 search 内使用，不覆盖静态文件。"""
    votes: dict[str, Counter] = {}
    for b in raw:
        bid = str(b.get("book_id") or "").strip()
        p = plaintexts.get(bid) or {}
        if not p:
            continue
        _vote_text(b.get("book_name") or "", p.get("name") or "", votes)
        _vote_text(b.get("author") or "", p.get("author") or "", votes)
        rabs = b.get("book_abstract") or ""
        pabs = p.get("abs") or ""
        if pabs and _consistent_prefix(rabs, pabs):
            _vote_text(rabs, pabs, votes)

    if not votes:
        return base_mapping
    merged = dict(base_mapping or {})
    for cp, cnt in votes.items():
        best, _ = cnt.most_common(1)[0]
        merged[cp] = best
    return merged


# 排序方式：相关/最新/最热 对应搜索接口的 query_type。默认最热（按阅读量排序）。
SORT_MAP = {"relevance": 0, "latest": 1, "hottest": 2}


def _fetch_raw(query: str, top: int, headless: bool, page_count: int, proxy: str | None = None,
               session_path: str | None = None, use_session: bool = True,
               sort: str = "hottest") -> list[dict]:
    """用浏览器内 fetch 拉搜索接口，返回原始 API book 字典（含 PUA 混淆字段，未解码）。"""
    kw = query.strip()
    sp = session_path or (SESSION_PATH if use_session else None)
    pw, browser, context = browser_session(headless=headless, proxy=proxy, session_path=sp)
    raw: list[dict] = []
    try:
        pg = context.new_page()
        pg.goto(f"{BASE}/search/{kw}", wait_until="domcontentloaded", timeout=30000)
        pg.wait_for_timeout(random.randint(2500, 4800))
        pi = 0
        qt = SORT_MAP.get(sort, 2)
        while len(raw) < top:
            data = None
            last_err = None
            for attempt in range(3):
                try:
                    data = pg.evaluate(
                        """async (args) => {
                            const {kw, pi, pc, qt} = args;
                            const url = `/api/author/search/search_book/v1`
                                + `?filter=127%2C127%2C127%2C127&page_count=${pc}&page_index=${pi}`
                                + `&query_type=${qt}&query_word=` + encodeURIComponent(kw);
                            const r = await fetch(url, {headers:{'Accept':'application/json'}});
                            const text = await r.text();
                            let payload = null;
                            try {
                                payload = text ? JSON.parse(text) : null;
                            } catch (e) {
                                payload = {__parse_error__: String(e), __raw_text__: text.slice(0, 300)};
                            }
                            return {ok: r.ok, status: r.status, text, payload};
                        }""",
                        {"kw": kw, "pi": pi, "pc": page_count, "qt": qt},
                    )
                    break
                except Exception as e:
                    last_err = e
                    pg.wait_for_timeout(1200)
            if data is None:
                raise RuntimeError(f"搜索翻页失败(重试耗尽): {last_err}")
            payload = data.get("payload") if isinstance(data, dict) else None
            if payload is None:
                last_err = RuntimeError(
                    f"搜索接口返回空体/非 JSON（status={data.get('status') if isinstance(data, dict) else 'unknown'}）"
                )
                pg.wait_for_timeout(1200)
                continue
            if isinstance(payload, dict) and payload.get("__parse_error__"):
                last_err = RuntimeError(
                    f"搜索接口返回非 JSON（status={data.get('status')}，片段={payload.get('__raw_text__', '')!r}）"
                )
                pg.wait_for_timeout(1200)
                continue
            if not isinstance(payload, dict):
                last_err = RuntimeError(f"搜索接口返回异常结构: {type(payload).__name__}")
                pg.wait_for_timeout(1200)
                continue
            dl = (payload.get("data") or {}).get("search_book_data_list") or []
            if not dl:
                break
            for b in dl:
                raw.append(b)
                if len(raw) >= top:
                    break
            total = (payload.get("data") or {}).get("total_count")
            if total is not None and len(raw) >= total:
                break
            pi += 1
            human_sleep(0.4)
    finally:
        context.close()
        browser.close()
        pw.stop()
    return raw[:top]


def _collect_unresolved_pua(missing, *texts: str) -> None:
    """只把最终输出里仍残留的 PUA 码位记为缺口，避免详情页覆盖后的误报。"""
    if missing is None:
        return
    for s in texts:
        for ch in s or "":
            if _is_pua(ch):
                missing.add(ch)


def _recompute_missing(books: list[dict], missing: set[str]) -> None:
    """只统计书名/作者（主要识别信息）里的残留 PUA 码位。

    简介/分类里的残留视为“次要”，不影响对一本书的识别与理解，按策略可暂时忽略
    （见 `search()` 里的 minor_missing 处理）。
    """
    missing.clear()
    for b in books:
        for f in ("book_name", "author"):
            for ch in (b.get(f) or ""):
                if 0xE000 <= ord(ch) <= 0xF8FF:
                    missing.add(ch)


def _collect_minor_pua(books: list[dict]) -> set[str]:
    """收集仅残留在简介/分类里的 PUA 码位（不影响书名与作者识别，可暂时忽略）。"""
    minor: set[str] = set()
    for b in books:
        for f in ("abstract", "category"):
            for ch in (b.get(f) or ""):
                if 0xE000 <= ord(ch) <= 0xF8FF:
                    minor.add(ch)
    return minor


def _norm(b: dict, missing=None, mapping=None, plaintext: dict | None = None,
          prefer_plaintext_abstract: bool = False) -> dict:
    cs = b.get("creation_status")
    wc = b.get("word_count")
    if isinstance(wc, int):
        wc = f"{wc / 10000:.1f}万字"

    # 搜索接口直接返回阅读人数(int)与最近更新时间戳(字符串)，无需额外抓页面
    rc = b.get("read_count")
    read_count = rc if isinstance(rc, int) else ""
    lct = b.get("last_chapter_time")
    updated_at = ""
    if lct:
        try:
            updated_at = datetime.fromtimestamp(int(lct)).strftime("%Y-%m-%d")
        except (ValueError, TypeError, OverflowError):
            updated_at = ""

    raw_name = b.get("book_name") or ""
    raw_author = b.get("author") or ""
    raw_abs = b.get("book_abstract") or ""
    plain = plaintext or {}
    plain_abs = plain.get("abs") or ""

    name = decode_text(raw_name, None, mapping)
    author = decode_text(raw_author, None, mapping)
    category = decode_text(b.get("category") or "", None, mapping)
    abstract = decode_text(raw_abs, None, mapping)

    if plain.get("name"):
        name = plain["name"]
    if plain.get("author"):
        author = plain["author"]
    if plain_abs and (prefer_plaintext_abstract or _consistent_prefix(raw_abs, plain_abs) or _has_pua(abstract)):
        abstract = plain_abs

    _collect_unresolved_pua(missing, name, author, category, abstract)

    return {
        "rank_no": "",
        "book_id": b.get("book_id"),
        "book_name": name,
        "author": author,
        "category": category,
        "status": STATUS_MAP.get(cs, str(cs) if cs is not None else ""),
        "word_count": wc or "",
        "read_count": read_count,
        "updated_at": updated_at,
        "tags": "",
        "abstract": abstract,
        "cover": b.get("thumb_url") or b.get("thumb_uri") or "",
        "source": "search",
        "url": f"{BASE}/page/{b.get('book_id')}",
    }


def _field_probe(raw_text: str, plain_text: str, final_text: str, mapping: dict | None,
                 *, allow_prefix: bool = False) -> dict:
    decoded = decode_text(raw_text or "", None, mapping)
    unknown_cps = sorted(_collect_pua_chars(raw_text or "") - set(mapping or {}), key=ord)
    conflict = False
    comparable = False
    if plain_text:
        if allow_prefix:
            comparable = _consistent_prefix(raw_text or "", plain_text)
            conflict = comparable and decoded != plain_text
        else:
            comparable = _has_pua(raw_text) or decoded != (raw_text or "")
            conflict = comparable and decoded != plain_text
    return {
        "raw": raw_text or "",
        "decoded": decoded,
        "plain": plain_text or "",
        "final": final_text or decoded,
        "unknown_cps": unknown_cps,
        "conflict": conflict,
        "comparable": comparable,
    }


def _snippet_around(text: str, cp: str, radius: int = 8) -> tuple[str, int]:
    if not text or cp not in text:
        return text or "", -1
    idx = text.index(cp)
    start = max(0, idx - radius)
    end = min(len(text), idx + radius + 1)
    return text[start:end], idx - start


def _render_focus_html(snippet: str, focus_idx: int) -> str:
    if not snippet:
        return '<span class="muted">(空)</span>'
    out = []
    for i, ch in enumerate(snippet):
        if _is_pua(ch):
            token = "□"
            if i == focus_idx:
                out.append(f'<span class="focus-box" title="当前码位">{token}</span>')
            else:
                out.append(f'<span class="pua-box" title="其他PUA">{token}</span>')
        else:
            out.append(escape(ch))
    return "".join(out)


def _render_replace_preview(snippet: str, focus_idx: int, guess: str) -> str:
    if not snippet:
        return '<span class="muted">(空)</span>'
    out = []
    for i, ch in enumerate(snippet):
        if i == focus_idx and _is_pua(ch):
            out.append(f'<span class="guess-char">{escape(guess or "?" )}</span>')
        elif _is_pua(ch):
            out.append('<span class="pua-box">□</span>')
        else:
            out.append(escape(ch))
    return "".join(out)


def _render_replaced_html(snippet: str, focus_idx: int, mapping: dict[str, str]) -> str:
    """把片段里已知映射的 PUA 都替换，当前码位高亮，仍未知的 PUA 显示灰框。"""
    if not snippet:
        return '<span class="muted">(空)</span>'
    out = []
    for i, ch in enumerate(snippet):
        if i == focus_idx and _is_pua(ch):
            out.append(f'<span class="focus-box" title="当前码位">□</span>')
        elif _is_pua(ch):
            mapped = mapping.get(ch)
            if mapped:
                out.append(f'<span class="mapped-char" title="已匹配 U+{ord(ch):04X}">{escape(mapped)}</span>')
            else:
                out.append('<span class="pua-box" title="其他PUA">□</span>')
        else:
            out.append(escape(ch))
    return "".join(out)


def _guess_from_plain_alignment(raw_text: str, plain_text: str, cp: str) -> str:
    if not raw_text or not plain_text or cp not in raw_text:
        return ""
    idx = raw_text.find(cp)
    left = raw_text[:idx]
    right = raw_text[idx + 1:]
    left_anchor = ""
    for ch in reversed(left):
        if _is_pua(ch):
            break
        left_anchor = ch + left_anchor
        if len(left_anchor) >= 3:
            break
    right_anchor = ""
    for ch in right:
        if _is_pua(ch):
            break
        right_anchor += ch
        if len(right_anchor) >= 3:
            break
    try:
        if left_anchor and right_anchor:
            start = plain_text.rfind(left_anchor)
            if start != -1:
                start += len(left_anchor)
                end = plain_text.find(right_anchor, start)
                if end != -1:
                    mid = plain_text[start:end]
                    if len(mid) == 1 and not _is_pua(mid):
                        return mid
        if right_anchor:
            end = plain_text.find(right_anchor)
            if end == 1:
                ch = plain_text[0]
                if not _is_pua(ch):
                    return ch
        if left_anchor:
            start = plain_text.rfind(left_anchor)
            if start != -1:
                pos = start + len(left_anchor)
                if pos < len(plain_text):
                    ch = plain_text[pos]
                    if not _is_pua(ch):
                        return ch
    except Exception:
        return ""
    return ""


def _heuristic_guess(raw_text: str, cp: str) -> str:
    snippet, focus_idx = _snippet_around(raw_text, cp, radius=10)
    if focus_idx < 0:
        return ""
    masked = "".join("?" if (i == focus_idx and _is_pua(ch)) else ("□" if _is_pua(ch) else ch) for i, ch in enumerate(snippet))
    rules = [
        ("修炼?系", "体"),
        ("练?、筑基", "气"),
        ("、?丹", "金"),
        ("关键?刻", "时"),
        ("?秘珠", "神"),
        ("?祸得福", "因"),
        ("?吃祝寿蛋糕的法魔", "没"),
    ]
    for pat, guess in rules:
        if pat in masked:
            return guess
    return ""


def _merge_guess_counter(counter: Counter, guessed: str, weight: int = 1):
    if guessed and not _is_pua(guessed):
        counter[guessed] += weight


def _update_guess_cache(cards: list[dict]) -> dict:
    cache = _load_guess_cache()
    changed = False
    for item in cards:
        cp = item["cp"]
        cur = cache.get(cp)
        if not isinstance(cur, dict):
            cur = {}
        for ch, n in item.get("new_votes", {}).items():
            if ch and not _is_pua(ch):
                cur[ch] = int(cur.get(ch, 0)) + int(n)
                changed = True
        if cur:
            cache[cp] = cur
    if changed:
        _save_guess_cache(cache)
    return cache


def _build_unknown_cards(raw: list[dict], plaintexts: dict[str, dict], runtime_map: dict | None,
                         final_missing: set[str], search_mapping: dict[str, str] | None) -> list[dict]:
    cache_plaintexts = _load_plaintext_cache()
    combined_map: dict[str, str] = {}
    if search_mapping:
        combined_map.update(search_mapping)
    if runtime_map:
        combined_map.update(runtime_map)
    cards = []
    for cp in sorted(final_missing, key=ord):
        live_votes = Counter()
        samples = []
        for b in raw:
            bid = str(b.get("book_id") or "").strip()
            plain = plaintexts.get(bid) or cache_plaintexts.get(bid) or {}
            for field_key, plain_key, label, allow_prefix in (
                ("book_name", "name", "书名", False),
                ("author", "author", "作者", False),
                ("book_abstract", "abs", "简介", True),
            ):
                raw_text = b.get(field_key) or ""
                if cp not in raw_text:
                    continue
                plain_text = plain.get(plain_key) or ""
                aligned_guess = ""
                if plain_text:
                    aligned_guess = _guess_from_plain_alignment(raw_text, plain_text, cp)
                    _merge_guess_counter(live_votes, aligned_guess, weight=2)
                llm_like_guess = _heuristic_guess(raw_text, cp)
                _merge_guess_counter(live_votes, llm_like_guess, weight=1)
                snippet, focus_idx = _snippet_around(raw_text, cp)
                chosen = aligned_guess or llm_like_guess
                samples.append({
                    "book_id": bid,
                    "book_name": decode_text(b.get("book_name") or "", None, runtime_map),
                    "field": label,
                    "raw_html": _render_focus_html(snippet, focus_idx),
                    "replaced_html": _render_replaced_html(snippet, focus_idx, combined_map),
                    "preview_html": _render_replace_preview(snippet, focus_idx, chosen) if chosen else "",
                    "has_suggestion": bool(chosen),
                    "plain": plain_text,
                    "aligned_guess": aligned_guess,
                    "heuristic_guess": llm_like_guess,
                    "url": f"{BASE}/page/{bid}",
                })
                if len(samples) >= 6:
                    break
            if len(samples) >= 6:
                break
        cards.append({
            "cp": cp,
            "code": f"U+{ord(cp):04X}",
            "samples": samples,
            "new_votes": dict(live_votes),
        })

    cache = _update_guess_cache(cards)
    for item in cards:
        cache_votes = Counter(cache.get(item["cp"], {}))
        combined = cache_votes + Counter(item.get("new_votes", {}))
        best = combined.most_common(1)[0][0] if combined else ""
        item["best"] = best
        item["votes"] = dict(combined)
        item["cache_votes"] = dict(cache_votes)
    return cards


def _write_search_review_html(query: str, report: dict) -> str:
    os.makedirs(os.path.dirname(REVIEW_HTML_PATH), exist_ok=True)
    reasons = "".join(f"<li>{escape(r)}</li>" for r in report.get("reasons", [])) or "<li>本页由人工手动触发。</li>"
    warnings = "".join(f"<li>{escape(w)}</li>" for w in report.get("warnings", []))
    missing_cps = report.get("final_missing_cps", [])
    missing_html = " ".join(f"<code>U+{ord(ch):04X}</code>" for ch in missing_cps) or "无"
    search_mapping_rel = "scripts/font_mapping_search.json"
    search_mapping_abs = os.path.join(HERE, "font_mapping_search.json")

    def render_value(text: str) -> str:
        if not text:
            return '<span class="muted">(空)</span>'
        return _html_with_breaks(text)

    def render_decoded(text: str) -> str:
        # “当前解码”字段：已正常解码的汉字按原文显示，未解码的 PUA 码位高亮成醒目橙框，方便人工定位。
        if not text:
            return '<span class="muted">(空)</span>'
        text = text.replace("\\n", "\n")  # 字面量 \n -> 真实换行，便于与左侧逐行对齐
        out = []
        for ch in text:
            if ch == "\n":
                out.append("<br>")
            elif _is_pua(ch):
                out.append('<span class="missing-box" title="未解码 PUA 码位">□</span>')
            else:
                out.append(escape(ch))
        return "".join(out)

    cards = []
    for entry in report.get("entries", []):
        field_blocks = []
        for label, key in (("书名", "name"), ("作者", "author"), ("简介", "abstract")):
            field = entry[key]
            badges = []
            if field["conflict"]:
                badges.append('<span class="badge bad">解码冲突</span>')
            if field["unknown_cps"]:
                badges.append('<span class="badge warn">未知码位 ' + " ".join(f"U+{ord(ch):04X}" for ch in field["unknown_cps"]) + '</span>')
            if field["plain"] and not field["conflict"] and not field["unknown_cps"]:
                badges.append('<span class="badge ok">已对齐</span>')
            field_blocks.append(
                f"""
                <div class="field">
                  <div class="field-head"><span>{label}</span>{''.join(badges)}</div>
                  <div class="grid3">
                    <div><div class="k">原始 API</div><div class="v raw">{render_value(field['raw'])}</div></div>
                    <div><div class="k">当前解码</div><div class="v">{render_decoded(field['decoded'])}</div></div>
                    <div><div class="k">详情页真值</div><div class="v">{render_value(field['plain'])}</div></div>
                  </div>
                </div>
                """
            )
        cards.append(
            f"""
            <section class="card">
              <div class="card-head">
                <div>
                  <h2>{escape(entry['final_name'] or '(无书名)')}</h2>
                  <div class="meta">book_id: {escape(entry['book_id'])}</div>
                </div>
                <a href="{escape(entry['url'])}" target="_blank" rel="noreferrer">打开详情页</a>
              </div>
              {''.join(field_blocks)}
            </section>
            """
        )

    unknown_cards = []
    for item in report.get("unknown_cards", []):
        vote_text = " / ".join(f"{escape(k)}({v})" for k, v in item.get("votes", {}).items())
        cache_text = " / ".join(f"{escape(k)}({v})" for k, v in item.get("cache_votes", {}).items())
        best = item.get('best') or ""
        meta_line = (
            f"建议字符：{escape(best)} ｜ 投票：{vote_text}"
            if best and vote_text
            else (f"建议字符：{escape(best)} ｜ 投票：暂无" if best else "暂无建议")
        )
        cache_line = f'<div class="meta">历史缓存池：{cache_text}</div>' if cache_text else ""
        sample_rows = []
        for smp in item.get("samples", []):
            suggestion = (
                f'<div class="sample-text"><span class="k">建议值</span><div class="v">{smp["preview_html"]}</div></div>'
                if smp.get("has_suggestion") else ""
            )
            sample_rows.append(
                f"""
                <div class="sample-row">
                  <div class="sample-meta">{escape(smp['book_name'] or smp['book_id'])}｜{escape(smp['field'])}｜<a href="{escape(smp['url'])}" target="_blank" rel="noreferrer">打开这本详情页</a></div>
                  <div class="sample-text"><span class="k">原始</span><div class="v raw">{smp['raw_html']}</div></div>
                  <div class="sample-text"><span class="k">已替换</span><div class="v">{smp['replaced_html']}</div></div>
                  {suggestion}
                </div>
                """
            )
        unknown_cards.append(
            f"""
            <section class="card unknown-card" data-cp="{escape(item['cp'])}">
              <div class="card-head">
                <div>
                  <h2>{escape(item['code'])}</h2>
                  <div class="meta">{meta_line}</div>
                  {cache_line}
                </div>
              </div>
              <div class="unknown-edit">
                <div>
                  <div class="k">建议输入</div>
                  <input class="map-input" maxlength="2" data-cp="{escape(item['cp'])}" value="{escape(item['best'])}">
                </div>
              </div>
              <div class="samples">{''.join(sample_rows) if sample_rows else '<div class="muted">暂无可用样本</div>'}</div>
            </section>
            """
        )

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>search 人工复核</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #12161b; color: #e6ebf0; font: 14px/1.6 "Segoe UI", "Microsoft YaHei", sans-serif; }}
  .wrap {{ max-width: 1280px; margin: 0 auto; padding: 24px; }}
  h1 {{ margin: 0 0 4px; font-size: 24px; }}
  h2 {{ margin: 0; font-size: 18px; }}
  .sub {{ color: #94a3b8; margin-bottom: 18px; }}
  .summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 16px; }}
  .metric {{ background: #1a2028; border: 1px solid #293241; border-radius: 12px; padding: 14px 16px; }}
  .metric .k {{ color: #94a3b8; font-size: 12px; }}
  .metric .v {{ font-size: 24px; color: #f8fafc; margin-top: 4px; }}
  .panel {{ background: #1a2028; border: 1px solid #293241; border-radius: 12px; padding: 16px 18px; margin-bottom: 16px; }}
  .panel h3 {{ margin: 0 0 10px; font-size: 16px; }}
  .panel ul {{ margin: 0; padding-left: 20px; }}
  .panel li {{ margin: 4px 0; }}
  .toolbar {{ display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-top:12px; }}
  .btn {{ background:#2563eb; color:#fff; border:none; border-radius:10px; padding:10px 14px; cursor:pointer; }}
  .btn.ghost {{ background:#1f2937; border:1px solid #374151; color:#e5e7eb; }}
  .btn.warn {{ background:#9a3412; }}
  .card {{ background: #1a2028; border: 1px solid #293241; border-radius: 14px; padding: 16px 18px; margin-bottom: 14px; }}
  .card-head {{ display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; margin-bottom: 12px; }}
  .card-head a {{ color: #7dd3fc; text-decoration: none; }}
  .meta {{ color: #94a3b8; font-size: 12px; margin-top: 4px; }}
  .field {{ border-top: 1px solid #253040; padding-top: 12px; margin-top: 12px; }}
  .field:first-of-type {{ border-top: none; padding-top: 0; margin-top: 0; }}
  .field-head {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; font-size: 13px; color: #cbd5e1; }}
  .grid3 {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }}
  .k {{ color: #94a3b8; font-size: 12px; margin-bottom: 4px; display:block; }}
  .v {{ background: #111827; border: 1px solid #253040; border-radius: 10px; padding: 10px 12px; min-height: 52px; white-space: pre-wrap; word-break: break-word; }}
  .v.raw {{ color: #dbeafe; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; }}
  .badge.ok {{ background: #12351f; color: #86efac; }}
  .badge.warn {{ background: #3a2a11; color: #fbbf24; }}
  .badge.bad {{ background: #3a1719; color: #fca5a5; }}
  .muted {{ color: #64748b; }}
  code {{ color: #fbbf24; }}
  .unknown-edit {{ margin:12px 0; }}
  .map-input {{ width:120px; background:#111827; color:#fff; border:1px solid #374151; border-radius:10px; padding:10px 12px; font-size:24px; text-align:center; }}
  .samples {{ display:grid; gap:10px; }}
  .sample-row {{ border-top:1px solid #253040; padding-top:10px; }}
  .sample-meta {{ color:#cbd5e1; margin-bottom:8px; }}
  .sample-meta a {{ color:#7dd3fc; text-decoration:none; }}
  .sample-text {{ margin-bottom:8px; }}
  .focus-box {{ display:inline-block; min-width:20px; text-align:center; background:#7c2d12; color:#fff; border-radius:6px; padding:0 4px; margin:0 1px; }}
  .pua-box {{ display:inline-block; min-width:20px; text-align:center; background:#374151; color:#d1d5db; border-radius:6px; padding:0 4px; margin:0 1px; }}
  .guess-char {{ display:inline-block; min-width:20px; text-align:center; background:#12351f; color:#86efac; border-radius:6px; padding:0 4px; margin:0 1px; }}
  .mapped-char {{ display:inline-block; min-width:20px; text-align:center; background:#1e3a8a; color:#93c5fd; border-radius:6px; padding:0 4px; margin:0 1px; }}
  .missing-box {{ display:inline-block; min-width:20px; text-align:center; background:#b45309; color:#fff; font-weight:700; border-radius:6px; padding:0 4px; margin:0 1px; box-shadow:0 0 0 1px #f59e0b inset; }}
  #toast {{ position:fixed; bottom:24px; left:50%; transform:translateX(-50%); background:#1f2937; color:#fff; padding:10px 16px; border-radius:10px; opacity:0; transition:opacity .2s; pointer-events:none; }}
  #toast.show {{ opacity:1; }}
  @media (max-width: 980px) {{ .grid3 {{ grid-template-columns: 1fr; }} .card-head {{ flex-direction: column; }} }}
</style>
</head>
<body>
<div class="wrap">
  <h1>search 人工复核页</h1>
  <div class="sub">关键词：{escape(query)} ｜ 生成时间：{escape(report['generated_at'])} ｜ 本页仅写入 {search_mapping_rel}，不会改动 library 的 font_mapping_library.json。</div>

  <div class="summary">
    <div class="metric"><div class="k">本次结果数</div><div class="v">{report['result_count']}</div></div>
    <div class="metric"><div class="k">计划抽查</div><div class="v">{report['probe_planned']}</div></div>
    <div class="metric"><div class="k">抽查成功</div><div class="v">{report['probe_success']}</div></div>
    <div class="metric"><div class="k">冲突书数</div><div class="v">{report['conflict_books']}</div></div>
  </div>

  <section class="panel">
    <h3>触发原因</h3>
    <ul>{reasons}</ul>
  </section>

  {('<section class="panel"><h3>最终残留码位</h3><div>' + missing_html + '</div></section>') if missing_cps else ''}

  {('<section class="panel"><h3>未知码位人工补录</h3><div class="muted">下面只会保存到 ' + search_mapping_rel + '。library 的 ' + escape(os.path.join('scripts', 'font_mapping_library.json')) + ' 完全分开。</div><div class="toolbar"><button class="btn" id="btnSaveSearchMap">保存到 font_mapping_search.json</button><button class="btn ghost" id="btnResetSearchMap">恢复本页建议值</button></div></section>') if unknown_cards else ''}

  {''.join(unknown_cards)}

  <section class="panel">
    <h3>处理建议</h3>
    <ul>
      <li>先看“当前解码”与“详情页真值”是否系统性冲突；若冲突成批出现，说明 search 映射已漂移。</li>
      <li>若只是少量未知码位，可直接在上面的卡片里补录并保存到 <code>{search_mapping_rel}</code>。</li>
      <li>若本页多数样本都冲突，优先信任详情页真值，不要直接信任本次 search 批量结果。</li>
    </ul>
  </section>

  {('<section class="panel"><h3>抽查警告</h3><ul>' + warnings + '</ul></section>') if warnings else ''}

  {''.join(cards) if cards else '<section class="panel"><h3>没有可展示的抽查样本</h3><div class="muted">本轮未成功拿到详情页明文，无法生成逐条复核内容。</div></section>'}
</div>
<div id="toast"></div>
<script>
const SEARCH_MAPPING_PATH = {json.dumps(search_mapping_abs, ensure_ascii=False)};
const BASE_MAPPING = {json.dumps(report.get('search_mapping', {}), ensure_ascii=False)};
const SUGGESTED = {json.dumps({item['cp']: item['best'] for item in report.get('unknown_cards', [])}, ensure_ascii=False)};

function toast(msg) {{
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2200);
}}

function currentMapping() {{
  const out = {{...BASE_MAPPING}};
  document.querySelectorAll('.map-input').forEach(el => {{
    const cp = el.dataset.cp;
    const val = el.value || '';
    if (val) out[cp] = val;
  }});
  return out;
}}

async function saveSearchMapping() {{
  const json = JSON.stringify(currentMapping(), null, 2);
  if (window.showSaveFilePicker) {{
    try {{
      const handle = await window.showSaveFilePicker({{
        suggestedName: 'font_mapping_search.json',
        types: [{{ description: 'JSON', accept: {{ 'application/json': ['.json'] }} }}]
      }});
      const w = await handle.createWritable();
      await w.write(json);
      await w.close();
      toast('已保存 font_mapping_search.json');
      return;
    }} catch (e) {{
      if (e && e.name === 'AbortError') return;
    }}
  }}
  const blob = new Blob([json], {{type:'application/json'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'font_mapping_search.json';
  a.click();
  toast('浏览器不支持直写，已下载 font_mapping_search.json');
}}

const btnSaveSearchMap = document.getElementById('btnSaveSearchMap');
const btnResetSearchMap = document.getElementById('btnResetSearchMap');
if (btnSaveSearchMap) btnSaveSearchMap.addEventListener('click', saveSearchMapping);
if (btnResetSearchMap) btnResetSearchMap.addEventListener('click', () => {{
  document.querySelectorAll('.map-input').forEach(el => {{
    el.value = SUGGESTED[el.dataset.cp] || '';
  }});
  toast('已恢复本页建议值');
}});
</script>
</body>
</html>
"""
    with open(REVIEW_HTML_PATH, "w", encoding="utf-8") as f:
        f.write(html)
    return REVIEW_HTML_PATH


def _build_review_report(query: str, raw: list[dict], plaintexts: dict[str, dict], runtime_map: dict | None,
                         smap_exists: bool, probe_planned: int, probe_success: int, books: list[dict], final_missing: set[str],
                         search_mapping: dict | None) -> dict:
    books_by_id = {str(b.get("book_id") or "").strip(): b for b in books}
    entries = []
    unknown_set: set[str] = set()
    conflict_books = 0

    for b in raw:
        bid = str(b.get("book_id") or "").strip()
        plain = plaintexts.get(bid)
        if not plain:
            continue
        final_book = books_by_id.get(bid) or {}
        name = _field_probe(b.get("book_name") or "", plain.get("name") or "", final_book.get("book_name") or "", runtime_map)
        author = _field_probe(b.get("author") or "", plain.get("author") or "", final_book.get("author") or "", runtime_map)
        abstract = _field_probe(
            b.get("book_abstract") or "",
            plain.get("abs") or "",
            final_book.get("abstract") or "",
            runtime_map,
            allow_prefix=True,
        )
        book_conflict = any(x["conflict"] for x in (name, author, abstract))
        if book_conflict:
            conflict_books += 1
        unknown_set.update(name["unknown_cps"])
        unknown_set.update(author["unknown_cps"])
        unknown_set.update(abstract["unknown_cps"])
        entries.append({
            "book_id": bid,
            "url": f"{BASE}/page/{bid}",
            "final_name": final_book.get("book_name") or plain.get("name") or decode_text(b.get("book_name") or "", None, runtime_map),
            "name": name,
            "author": author,
            "abstract": abstract,
        })

    reasons = []
    if not smap_exists:
        reasons.append("未找到 font_mapping_search.json，当前只能依赖本轮抽查和运行时映射。")
    if conflict_books:
        reasons.append(f"抽查详情页发现 {conflict_books} 本存在“当前解码”与“详情页真值”冲突，search 映射疑似已漂移。")
    if unknown_set and final_missing:
        reasons.append(f"抽查样本里仍有 {len(unknown_set)} 个未知 PUA 码位未被运行时映射覆盖。")
    if final_missing:
        reasons.append(f"最终输出仍残留 {len(final_missing)} 个 PUA 码位，当前批数据不能直接视为完全可信。")

    warnings = []
    if probe_planned and probe_success < probe_planned:
        warnings.append(f"计划抽查 {probe_planned} 本，实际成功 {probe_success} 本；未抽查部分只能保留预解码结果。")

    return {
        "query": query,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "result_count": len(raw),
        "probe_planned": probe_planned,
        "probe_success": probe_success,
        "conflict_books": conflict_books,
        "reasons": reasons,
        "warnings": warnings,
        "entries": entries,
        "final_missing_cps": sorted(final_missing, key=ord),
        "unknown_probe_cps": sorted(unknown_set, key=ord),
        "unknown_cards": _build_unknown_cards(raw, plaintexts, runtime_map, final_missing, search_mapping),
        "search_mapping": search_mapping or {},
        "drift": bool(reasons),
    }


def search(query: str, top: int = 30, headless: bool = True, page_count: int = PAGE_COUNT, missing=None,
           use_session: bool = True, session_path: str | None = None, probe_count: int = DEFAULT_PROBE_COUNT,
           detail_sleep: float = 0.8, review_report: dict | None = None, sort: str = "hottest") -> list[dict]:
    """关键词搜索（书名 / 作者名均可）。

    默认流程：先用 search 缓存映射预解码，再自动抽查少量详情页真值；若抽查发现映射漂移
    或最终输出仍有未知 PUA，则生成 tools/search_review.html 进入人工复核。
    """
    raw = _fetch_raw(query, top, headless, page_count, session_path=session_path, use_session=use_session, sort=sort)
    smap = get_search_mapping()
    if smap is None:
        print("[warn] 未找到 font_mapping_search.json，search 只能依赖当前批次的详情页抽查与运行时映射。", file=sys.stderr)
    if not raw and use_session and has_session(session_path):
        print("[warn] 复用了持久化会话但搜索返回空——会话可能已失效（cookie 过期 / 仍被风控）。"
              "请重新运行 `python scripts/fanqie.py auth` 在弹出的浏览器里手动过一次验证，"
              "再重试；或加 --no-session 强制空白上下文（会重新触发滑块）。", file=sys.stderr)

    probe_count = max(0, min(probe_count, len(raw)))
    sp = session_path or (SESSION_PATH if use_session else None)
    fetched_plaintexts = _fetch_plaintexts(
        raw,
        probe_count,
        headless=headless,
        session_path=sp,
        sleep=detail_sleep,
        mapping=smap,
    ) if probe_count else {}
    plaintexts = _collect_trusted_plaintexts(raw, fetched_plaintexts)

    verified_raw = [b for b in raw if str(b.get("book_id") or "").strip() in plaintexts]
    runtime_map = _runtime_mapping(verified_raw, plaintexts, smap)
    final_missing = missing if missing is not None else set()
    final_missing.clear()

    books = []
    for b in raw:
        bid = str(b.get("book_id") or "").strip()
        books.append(_norm(b, final_missing, runtime_map, plaintexts.get(bid), prefer_plaintext_abstract=False))

    # 以最终交付数据反查真正残留的 PUA，避免已被详情页/运行时映射替换的码位污染缺失集合
    _recompute_missing(books, final_missing)

    # 次要残留（仅简介/分类里的 PUA）：不影响书名/作者识别，按策略暂时忽略，仅轻量提示
    minor_missing = _collect_minor_pua(books)
    if minor_missing and not final_missing:
        print("[info] 以下 PUA 码位仅残留在简介/分类中（不影响书名与作者识别），已暂时忽略："
              + ", ".join(f"U+{ord(c):04X}" for c in sorted(minor_missing, key=ord)), file=sys.stderr)

    # 复核触发口径：仅当“最终交付数据的关键字段(书名/作者)仍有未解 PUA”才视为需人工复核。
    # 运行时映射未覆盖、但已被详情页明文真值补齐的码位（最终输出已干净）不再误报。
    report = _build_review_report(query, raw, plaintexts, runtime_map, bool(smap), probe_count, len(fetched_plaintexts), books, final_missing, smap)
    report["drift"] = bool(final_missing)

    if report["drift"]:
        report["review_html"] = _write_search_review_html(query, report)
    else:
        report["review_html"] = ""
        if os.path.exists(REVIEW_HTML_PATH):
            try:
                os.remove(REVIEW_HTML_PATH)
            except OSError:
                pass

    if review_report is not None:
        review_report.clear()
        review_report.update(report)

    return books
