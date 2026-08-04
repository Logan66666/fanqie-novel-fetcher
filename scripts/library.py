"""书库筛选采集。

接口：GET /api/author/library/book_list/v0/
     参数：page_count, page_index, gender(-1/1/2), category_id, creation_status=-1,
           word_count=-1, book_type=-1, sort=0
说明：实测该接口**无需 a_bogus、无需浏览器**，纯 HTTP GET 即可（与榜单同款）。
      category_id=-1 为不过滤分类；gender=-1 为不限。
"""
from __future__ import annotations

from client import FanqieHttp
from categories import STATUS_MAP, resolve
from fontmap import decode_text

LIB_PATH = "/api/author/library/book_list/v0/"
PAGE_COUNT = 18


def _norm(b: dict, category_name: str = "", missing=None) -> dict:
    cs = b.get("creation_status")
    return {
        "rank_no": "",
        "book_id": b.get("book_id"),
        # 文本字段被 PUA 字体混淆，用 font_mapping_library.json 解码还原
        "book_name": decode_text(b.get("book_name"), missing),
        "author": decode_text(b.get("author"), missing),
        "category": category_name,
        "status": STATUS_MAP.get(cs, str(cs) if cs is not None else ""),
        "word_count": decode_text(b.get("word_count") or "", missing),
        "read_count": decode_text(b.get("read_count") or "", missing),
        "tags": "",
        "abstract": decode_text(b.get("abstract") or "", missing),
        "cover": b.get("thumb_url") or b.get("thumb_uri") or "",
        "source": "library",
        "url": f"https://fanqienovel.com/page/{b.get('book_id')}",
    }


def fetch_library(
    category=None,
    gender=None,
    pages: int = 3,
    headless: bool = True,
    page_count: int = PAGE_COUNT,
    max_items: int | None = None,
    http: FanqieHttp | None = None,
    missing=None,
) -> list[dict]:
    """按分类 / 性别筛选书库（纯 HTTP，无需浏览器）。

    category: 分类名（如 都市）或数字 id；默认不筛选。
    gender:   男频 / 女频 / 不限(-1)；默认不限。
    pages:    最大翻页数（每页 page_count 条）。
    """
    g, cid = resolve(category, gender)
    s = str(category).strip() if category else ""
    cat_name = s if s and not s.isdigit() and "-" not in s else ""

    http = http or FanqieHttp()
    books: list[dict] = []
    for pi in range(pages):
        params = {
            "page_count": page_count,
            "page_index": pi,
            "gender": g,
            "category_id": cid,
            "creation_status": -1,
            "word_count": -1,
            "book_type": -1,
            "sort": 0,
        }
        data = http.get_json(LIB_PATH, params)
        bl = (data.get("data") or {}).get("book_list") or []
        if not bl:
            break
        for b in bl:
            books.append(_norm(b, cat_name, missing))
            if max_items and len(books) >= max_items:
                return books
        has_more = (data.get("data") or {}).get("has_more")
        if has_more is not None and not has_more:
            break
    return books
