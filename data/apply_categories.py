# -*- coding: utf-8 -*-
"""恢复 categories.json 到诚实状态：保留原 genders（官方口径），仅补全官方 label/description，不伪造频道归属。

- 原 207 个分类的 genders 来自站方 xlsx（真正的官方口径，已校验 id 与线上一致），原样保留。
- 新增 54 个分类：官方 category_list 接口的 gender 过滤不可靠（实测为包含关系，且如「追妻火葬场」被误归男频），
  无法可靠获取其频道归属，故保持 merge 默认的 [-1]（不限 / 待站点核对），不伪造男频/女频。
- label / description 从全量 category_list 接口补全（该字段可靠）。
- 清除临时标记，覆盖写回 scripts/categories.json。
"""
import json
import os
import urllib.request

BASE = r"D:\11_WorkSpace\novel-skills"
SCRIPTS = os.path.join(BASE, "scripts")


def fetch_all():
    url = "https://fanqienovel.com/api/author/book/category_list/v0/"
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://fanqienovel.com/",
    })
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8", "ignore")).get("data", [])


def main():
    allc = fetch_all()
    id_label = {c["category_id"]: c.get("label", "") for c in allc}
    id_desc = {c["category_id"]: c.get("description", "") for c in allc}

    doc = json.load(open(os.path.join(SCRIPTS, "categories.refreshed.json"), encoding="utf-8"))
    cats = doc["categories"]
    for c in cats:
        cid = c["category_id"]
        if cid in id_label:
            c["label"] = id_label[cid]
        if cid in id_desc and id_desc[cid]:
            c["description"] = id_desc[cid]
        # 不动 genders，保留原值（原 207 官方 / 新增 [-1] 待核对）
        c.pop("_online_new", None)
        c.pop("_online_missing", None)

    out = os.path.join(SCRIPTS, "categories.json")
    json.dump(doc, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    from collections import Counter
    cnt = Counter()
    for c in cats:
        g = c.get("genders", [])
        if 1 in g:
            cnt["男频"] += 1
        if 2 in g:
            cnt["女频"] += 1
        if -1 in g:
            cnt["不限"] += 1
    print("written:", out, "| total:", len(cats))
    print("genders(保留原值, 含跨频道重叠):", dict(cnt))


if __name__ == "__main__":
    main()
