"""分类解析：把用户传入的分类名 / 原始参数解析为 (gender, category_id)。

数据源：已校验的分类映射（category_id 与线上完全一致）。
v2 结构含性别专属参数（male_param/female_param）和 library API 参数说明。
"""
from __future__ import annotations

import json
import os
from client import FanqieHttp

HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(HERE, "categories.json")


def _load() -> dict:
    with open(_DATA, encoding="utf-8") as f:
        return json.load(f)


_CAT = _load()
_BY_NAME = {c["name"]: c for c in _CAT["categories"]}
# v2 gender_map: {"男频": {"api_value":1,"audience_prefix":"audience1"}, ...}
_GENDER_MAP = {k: v["api_value"] for k, v in _CAT["gender_map"].items()}

STATUS_MAP = {0: "连载中", 1: "已完结"}


def resolve(category=None, gender=None):
    """返回 (gender_int, category_id)。

    gender:  None / -1 / 不限 → -1 ; 男频 → 1 ; 女频 → 2
    category:
      None            → -1（不筛选分类）
      纯数字          → 直接作为 category_id
      含 '-' 的原始参数 → 取末段数字（如 audience1-cat0-1 → 1）
      分类名          → 查 categories.json（如 都市 → 1）
    找不到时抛出 KeyError（带可用分类提示）。
    """
    g = -1
    if gender is not None:
        g = _GENDER_MAP.get(str(gender).strip(), -1)
    if category is None:
        return g, -1
    s = str(category).strip()
    if s.isdigit():
        return g, int(s)
    if "-" in s:
        try:
            return g, int(s.split("-")[-1])
        except ValueError:
            pass
    c = _BY_NAME.get(s)
    if c:
        return g, c["category_id"]
    raise KeyError(
        f"未知分类「{category}」。可用分类见 categories.json（共 {len(_BY_NAME)} 个），"
        f"或用 --category 直接传数字 id。"
    )


def list_categories() -> list[str]:
    return [c["name"] for c in _CAT["categories"]]


def category_count() -> int:
    return len(_BY_NAME)


def get_category_detail(name: str) -> dict | None:
    """返回某分类的完整信息（含性别专属参数）。"""
    return _BY_NAME.get(name)


def get_api_params_doc() -> dict:
    """返回 library API 参数说明（来自 categories.json 内嵌）。"""
    return _CAT.get("library_api_params", {})


# 线上分类列表接口（api_notes.md 记载，实测可用，纯 HTTP 无需浏览器）
ONLINE_CATEGORY_API = "/api/author/book/category_list/v0/"


def fetch_online_categories() -> list[dict]:
    """从线上拉取最新分类列表（纯 HTTP，gender 默认 -1=全部）。

    返回 list[dict]，每项含 category_id / label / name / description。
    该项本身不含 per-item 性别字段，但频道归属可由同接口的 gender=0/1 集合派生
    （见 fetch_gender_sets / derive_genders），无需人工判定。
    """
    http = FanqieHttp()
    resp = http.get_json(ONLINE_CATEGORY_API)
    return resp.get("data", []) if isinstance(resp, dict) else []


def fetch_gender_sets() -> dict:
    """拉取 category_list 在 gender=-1/0/1 三种参数下的分类 id 集合。

    ⚠️ 这是 category_list 端点**专属**的 gender 约定，与 library/book_list 端点的
    gender 约定（gender=2=女频）**不同**：
      - gender=-1 → 全部观众（260）
      - gender=1  → 男生观众（153）
      - gender=0  → 女生观众（181）
    gender=0 ∪ gender=1 恰好覆盖全量 260，交集 74 为跨频道分类。
    前端书库页切「读者」tab 正是用这组参数请求分类列表（用 Playwright 抓包确认）。
    """
    http = FanqieHttp()
    out: dict = {}
    for g in (-1, 0, 1):
        resp = http.get_json(ONLINE_CATEGORY_API, params={"gender": g})
        data = resp.get("data", []) if isinstance(resp, dict) else []
        out[g] = set(c["category_id"] for c in data)
    return out


def derive_genders(cid: int, sets: dict) -> list:
    """由 gender 集合派生一类的频道归属。

    返回 [-1] + (1 若该分类在 gender=1 男生集) + (2 若在 gender=0 女生集)。
    -1 为基线（全量视图）；1=男频、2=女频——与 categories.json 既有约定及
    library/book_list 接口的 gender 编码一致。跨频道分类同时含 1 和 2。
    """
    g = [-1]
    if cid in sets.get(1, set()):
        g.append(1)
    if cid in sets.get(0, set()):
        g.append(2)
    return g


def merge_with_online(existing_path: str | None = None, drop_missing: bool = False) -> tuple[list[dict], dict]:
    """拉取线上分类，以 category_id 为锚与本地 categories.json 合并，并派生频道归属。

    合并策略：
      - 线上 id 已存在本地 → 更新 name（改名，如 追妻→追妻火葬场）/ description / label，
        并用前端 category_list 的 gender=0/1 集合重新派生 genders（不再保留旧值，保证与站点一致）。
      - 线上 id 本地没有 → 新增，genders 同样由 gender 集合派生（不再默认 [-1] 待核对）。
      - 本地 id 线上已无 → 默认保留并标记 _online_missing=True（供 --save 审阅核对）；
        当 drop_missing=True（--refresh 落地路径）直接丢弃，因为这些分类在站点已不存在。
    返回 (merged_categories_list, report_dict)。不修改任何文件。
    """
    existing_path = existing_path or _DATA
    with open(existing_path, encoding="utf-8") as f:
        existing_doc = json.load(f)
    existing = existing_doc.get("categories", [])
    online = fetch_online_categories()
    sets = fetch_gender_sets()

    by_id_existing = {c["category_id"]: c for c in existing}
    online_ids = {c["category_id"] for c in online}

    merged: list[dict] = []
    added, renamed, removed = [], [], []
    desc_updated = 0
    for o in online:
        oid = o["category_id"]
        genders = derive_genders(oid, sets)
        label = o.get("label", "")
        desc = o.get("description", "")
        if oid in by_id_existing:
            old = by_id_existing[oid]
            new = dict(old)
            if old.get("name") != o.get("name"):
                renamed.append((old.get("name"), o.get("name")))
                new["name"] = o.get("name")
            if old.get("description") != desc:
                desc_updated += 1
                new["description"] = desc
            new["label"] = label
            new["genders"] = genders
            new.pop("_online_new", None)
            new.pop("_online_missing", None)
            merged.append(new)
        else:
            cid = oid
            merged.append({
                "name": o.get("name"),
                "category_id": cid,
                "genders": genders,
                "label": label,
                "raw_params": [f"cat0-{cid}"],
                "male_param": "",
                "female_param": "",
                "all_param": f"cat0-{cid}",
                "description": desc,
                "_online_new": True,
            })
            added.append(o.get("name"))
    for c in existing:
        if c["category_id"] not in online_ids:
            if drop_missing:
                removed.append(c.get("name"))
                continue
            marked = dict(c)
            marked["_online_missing"] = True
            removed.append(c.get("name"))
            merged.append(marked)

    report = {
        "online_total": len(online),
        "existing_total": len(existing),
        "merged_total": len(merged),
        "added": added,
        "renamed": renamed,
        "desc_updated": desc_updated,
        "removed": removed,
        "dropped": drop_missing,
    }
    return merged, report


def apply_online(existing_path: str | None = None) -> dict:
    """拉取线上最新分类并直接落地到 categories.json（覆盖式更新）。

    与 --save 的区别：这里直接写回 categories.json（而非 categories.refreshed.json），
    且 drop_missing=True——站点已不存在的本地分类会被丢弃（它们是孤儿项，如改名前的旧条目）。
    频道归属由前端 category_list 的 gender=0/1 集合自动派生，无需人工判定。

    返回 report_dict。
    """
    existing_path = existing_path or _DATA
    merged, report = merge_with_online(existing_path, drop_missing=True)
    with open(existing_path, encoding="utf-8") as f:
        doc = json.load(f)
    doc["categories"] = merged
    with open(existing_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return report
