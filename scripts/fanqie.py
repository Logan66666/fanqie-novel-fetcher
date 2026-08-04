#!/usr/bin/env python
"""fanqie 资料采集命令行入口。

运行示例（仓库根目录）：
  python scripts/fanqie.py search 修仙 --top 30 --format csv
  python scripts/fanqie.py library --category 玄幻 --gender 男频 --pages 3 --format json
  python scripts/fanqie.py categories --format list
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from export import export

# 数据输出根目录：<skill_root>/data  （HERE 是 scripts/，其父即 skill 根）
REPO_ROOT = os.path.dirname(HERE)
DATA_ROOT = os.path.join(REPO_ROOT, "data")


def _out_path(kind: str, name: str, fmt: str) -> str:
    d = os.path.join(DATA_ROOT, kind)
    os.makedirs(d, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(d, f"{name}_{stamp}.{fmt}")


def _flag_font_gap(missing, kind="library"):
    """解码出现未映射 PUA 码位时：重生成校验页、打印告警、最佳努力调起浏览器。

    kind: "library" 缺口→人工校验后保存到 font_mapping_library.json；
          "search"  缺口→重跑 build_search_fontmap.py 重新反推 font_mapping_search.json。
    """
    from fontmap import regen_review_html

    html = regen_review_html()
    cps = ", ".join(f"U+{ord(c):04X}" for c in sorted(missing, key=ord))
    print("\n" + "=" * 60)
    print("⚠️  字体映射缺口：解码中出现映射表未收录的 PUA 码位")
    print(f"    缺失码位：{cps}")
    print(f"    已重新生成校验页：{html}")
    if kind == "search":
        print("    这是 search 专用映射缓存（font_mapping_search.json）未覆盖到的码位。")
        print("    先看已自动生成的 search_review.html，确认是否属于本轮映射漂移；")
        print("    若只是少量新码位，再重跑 `python scripts/build_search_fontmap.py` 或手动补入 font_mapping_search.json。")
    else:
        print("    请在浏览器打开该校验页，逐一对上述码位人工确认正确字符；")
        print("    修正后点「保存到 font_mapping_library.json」覆盖映射文件，再重跑本命令。")
    print("    ⚠️ 未确认前，含缺失码位的数据不作为可信结论使用。")
    print("=" * 60)
    _try_open(html)


def _try_open(path):
    """最佳努力用系统默认程序打开文件（失败静默）。"""
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.run(["open", path], check=False)
        else:
            subprocess.run(["xdg-open", path], check=False)
    except Exception:
        pass


def cmd_search(args):
    from search import search

    missing = set()
    review = {}
    books = search(
        args.query,
        top=args.top,
        headless=not args.show,
        missing=missing,
        use_session=not args.no_session,
        probe_count=args.probe_count,
        detail_sleep=args.detail_sleep,
        review_report=review,
        sort=args.sort,
    )
    path = _out_path("search", f"search_{args.query}", args.format)
    export(books, path, args.format)
    print(f"搜索「{args.query}」得到 {len(books)} 条 -> {path}")
    if review.get("review_html"):
        print(f"[warn] 已检测到 search 映射漂移或未解码缺口，已生成人工复核页：{review['review_html']}")
        _try_open(review["review_html"])
    if missing:
        _flag_font_gap(missing, kind="search")


def cmd_auth(args):
    """有头模式 + 持久化会话：弹出浏览器，用户手动过滑块/登录，保存 cookie+localStorage。

    之后 search / build_search_fontmap 默认复用此会话（除非加 --no-session），不再每次触发风控。
    交互说明：真实终端里会等你按回车保存；非交互环境（聊天框/后台）退化为"保持窗口 N 秒自动保存"，
    也可在窗口期间创建哨兵文件 .session_state.json.done 立即保存退出。
    """
    from client import browser_session, save_session, SESSION_PATH, BASE

    sp = args.session or SESSION_PATH
    print("启动有头浏览器，请在弹出的窗口中完成滑块验证 / 登录……")
    pw, browser, context = browser_session(headless=False)
    try:
        pg = context.new_page()
        target = args.url or (BASE + "/search/修仙")
        pg.goto(target, wait_until="domcontentloaded", timeout=30000)
        pg.wait_for_timeout(1500)

        wait = args.wait or 180
        done_marker = sp + ".done"
        # 真实终端：直接等回车（input 若因无 TTY 抛 EOF，退化到计时等待）
        if sys.stdin.isatty():
            try:
                input(">>> 完成验证后，回到此处按回车键保存会话并退出：")
            except EOFError:
                _auth_timed_wait(context, sp, wait, done_marker)
        else:
            _auth_timed_wait(context, sp, wait, done_marker)

        print(f"✅ 会话已保存：{sp}")
        print("   之后运行 search / build_search_fontmap 会自动复用（除非加 --no-session）。")
        print("   若 cookies 过期需重新过验证，再次运行本命令即可覆盖。")
    finally:
        context.close()
        browser.close()
        pw.stop()


def _auth_timed_wait(context, sp: str, wait: int, done_marker: str) -> None:
    """非交互退化路径：保持浏览器窗口打开，直到哨兵文件出现或超时，然后保存会话。"""
    from client import save_session

    print(f">>> 非交互环境：浏览器保持打开最多 {wait} 秒。")
    print(f"    完成验证后，二选一即可保存退出：")
    print(f"      · 在本目录创建空文件 {os.path.basename(done_marker)}（立即保存）；或")
    print(f"      · 静候 {wait} 秒自动保存。")
    waited = 0
    while waited < wait:
        if os.path.exists(done_marker):
            break
        time.sleep(2)
        waited += 2
    save_session(context, sp)
    if os.path.exists(done_marker):
        try:
            os.remove(done_marker)
        except OSError:
            pass


def cmd_library(args):
    from library import fetch_library

    missing = set()
    books = fetch_library(category=args.category, gender=args.gender, pages=args.pages, missing=missing)
    path = _out_path("library", f"library_{args.category or 'all'}_{args.gender or 'all'}", args.format)
    export(books, path, args.format)
    print(f"书库(分类={args.category or '全部'}, 性别={args.gender or '不限'})得到 {len(books)} 条 -> {path}")
    if missing:
        _flag_font_gap(missing, kind="library")


def cmd_categories(args):
    import os as _os
    import json as _json

    if args.refresh:
        from categories import apply_online

        report = apply_online()
        print("已按线上最新分类刷新 categories.json：")
        print(f"  线上 {report['online_total']} / 合并后 {report['merged_total']}")
        print(f"  新增 {len(report['added'])}：{report['added'][:20]}")
        print(f"  改名 {len(report['renamed'])}：{report['renamed'][:20]}")
        print(f"  描述更新 {report['desc_updated']}；站点已无、已丢弃 {len(report['removed'])}：{report['removed'][:20]}")
        return

    if args.online or args.save:
        from categories import fetch_online_categories, merge_with_online
        if args.save:
            merged, report = merge_with_online()
            here = _os.path.dirname(_os.path.abspath(__file__))
            src = _os.path.join(here, "categories.json")
            dst = _os.path.join(here, "categories.refreshed.json")
            with open(src, encoding="utf-8") as f:
                doc = _json.load(f)
            doc["categories"] = merged
            with open(dst, "w", encoding="utf-8") as f:
                _json.dump(doc, f, ensure_ascii=False, indent=2)
            print(f"已生成刷新文件（未覆盖原文件）：{dst}")
            print(f"线上 {report['online_total']} / 本地 {report['existing_total']} / 合并后 {report['merged_total']}")
            print(f"新增 {len(report['added'])}：{report['added'][:20]}")
            print(f"改名 {len(report['renamed'])}：{report['renamed'][:20]}")
            print(f"描述更新 {report['desc_updated']}；线上已无（保留并标记）{len(report['removed'])}：{report['removed'][:20]}")
            return
        # 仅查看 / 导出线上最新分类
        online = fetch_online_categories()
        if args.format == "csv":
            out = _out_path("categories", "categories_online", "csv")
            with open(out, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["category_id", "label", "name", "description"])
                w.writeheader()
                for c in online:
                    w.writerow({k: c.get(k, "") for k in ["category_id", "label", "name", "description"]})
            print(f"线上最新分类 {len(online)} 个 -> {out}")
        elif args.format == "json":
            out = _out_path("categories", "categories_online", "json")
            with open(out, "w", encoding="utf-8") as f:
                _json.dump(online, f, ensure_ascii=False, indent=2)
            print(f"线上最新分类 {len(online)} 个 -> {out}")
        else:
            print(f"线上最新分类（共 {len(online)} 个）：")
            for c in online:
                print(f"  [{c.get('label')}] {c.get('name')} (id={c.get('category_id')})")
        return

    # 原有：列出本地分类
    from categories import list_categories, category_count

    names = list_categories()
    if args.format == "csv":
        out = _out_path("categories", "categories", "csv")
        rows = [{"name": n} for n in names]
        with open(out, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["name"])
            w.writeheader()
            w.writerows(rows)
        print(f"共 {category_count()} 个分类 -> {out}")
    elif args.format == "json":
        out = _out_path("categories", "categories", "json")
        with open(out, "w", encoding="utf-8") as f:
            _json.dump(names, f, ensure_ascii=False, indent=2)
        print(f"共 {category_count()} 个分类 -> {out}")
    else:
        print(f"共 {category_count()} 个分类：")
        for n in names:
            print(" -", n)


def main():
    p = argparse.ArgumentParser(prog="fanqie", description="番茄小说资料采集")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("search", help="关键词搜索（浏览器内 fetch，需 Playwright）")
    sp.add_argument("query", help="关键词，如 修仙 / 作者名")
    sp.add_argument("--top", type=int, default=30)
    sp.add_argument("--format", default="csv", choices=["csv", "json", "markdown"])
    sp.add_argument("--show", action="store_true", help="显示浏览器窗口（调试，默认无头复用会话）")
    sp.add_argument("--no-session", action="store_true",
                    help="不使用持久化会话，强制空白上下文（会重新触发滑块，仅用于排障）")
    sp.add_argument("--probe-count", type=int, default=3,
                    help="自动抽查多少本详情页作为真值探针，默认 3；若检测到漂移会自动生成人工复核页")
    sp.add_argument("--detail-sleep", type=float, default=0.8,
                    help="详情页抽查时每本之间的等待秒数，默认 0.8")
    sp.add_argument("--sort", default="hottest",
                    choices=["relevance", "latest", "hottest"],
                    help="排序方式：relevance=相关(旧默认), latest=最新, hottest=最热(默认)")
    sp.set_defaults(func=cmd_search)

    ap = sub.add_parser("auth", help="有头模式手动过验证并保存持久化会话（避免每次触发风控）")
    ap.add_argument("--url", default=None, help="首次打开的页面（默认搜索页，便于直接触发滑块）")
    ap.add_argument("--session", default=None, help="会话保存路径（默认 scripts/.session_state.json）")
    ap.add_argument("--wait", type=int, default=180,
                    help="非交互环境下的窗口保持秒数（到点自动保存退出），默认 180")
    ap.set_defaults(func=cmd_auth)

    lp = sub.add_parser("library", help="书库按分类筛选（纯 HTTP，无需浏览器）")
    lp.add_argument("--category", default=None, help="分类名称或 id（如 都市 / 1）")
    lp.add_argument("--gender", default=None, choices=["男频", "女频", "不限"], help="频道筛选")
    lp.add_argument("--pages", type=int, default=3, help="最大翻页数")
    lp.add_argument("--format", default="csv", choices=["csv", "json", "markdown"])
    lp.set_defaults(func=cmd_library)

    cp = sub.add_parser("categories", help="列出分类（默认本地；--online 拉线上最新）")
    cp.add_argument("--format", default="list", choices=["list", "csv", "json"])
    cp.add_argument("--online", action="store_true",
                    help="从线上拉取最新分类列表（纯 HTTP，无需浏览器）")
    cp.add_argument("--save", action="store_true",
                    help="拉线上并与本地合并，生成 categories.refreshed.json（不覆盖原文件，供审阅）")
    cp.add_argument("--refresh", action="store_true",
                    help="拉线上最新分类并直接更新 categories.json（自动派生频道归属，丢弃站点已无的孤儿分类）")
    cp.set_defaults(func=cmd_categories)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
