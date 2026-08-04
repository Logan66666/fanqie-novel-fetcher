"""导出工具：把书籍列表规范化为 csv / json / markdown。"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime

# 规范化字段顺序（出现即写入，缺失留空）
FIELD_ORDER = [
    "rank_no",
    "book_id",
    "book_name",
    "author",
    "category",
    "status",
    "word_count",
    "read_count",
    "updated_at",
    "tags",
    "abstract",
    "cover",
    "source",
    "url",
]


def _norm(books):
    return [{k: (b.get(k) if b.get(k) is not None else "") for k in FIELD_ORDER} for b in books]


def to_json(books, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(books, f, ensure_ascii=False, indent=2)
    return path


def to_csv(books, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    rows = _norm(books)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELD_ORDER)
        w.writeheader()
        w.writerows(rows)
    return path


def to_markdown(books, path, title="番茄小说数据"):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    rows = _norm(books)
    lines = [
        f"# {title}",
        "",
        f"> 共 {len(rows)} 条 · 导出时间 {datetime.now():%Y-%m-%d %H:%M}",
        "",
        "| # | 书名 | 作者 | 分类 | 状态 | 字数 | 阅读人数 | 最近更新 | 标签 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, r in enumerate(rows, 1):
        name = f"[{r['book_name']}]({r['url']})" if r["url"] else r["book_name"]
        lines.append(
            "| {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                i,
                name,
                r["author"],
                r["category"],
                r["status"],
                r["word_count"],
                r["read_count"],
                r["updated_at"],
                r["tags"],
            )
        )
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def export(books, path, fmt="csv"):
    fmt = (fmt or "csv").lower()
    if fmt == "json":
        return to_json(books, path)
    if fmt == "markdown":
        return to_markdown(books, path)
    return to_csv(books, path)
