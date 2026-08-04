---
name: fanqie-novel-fetcher
description: 采集番茄小说网(fanqienovel.com)资料——关键词搜索、书库按分类筛选、分类查询。当用户需要从番茄小说抓取搜索结果、按分类筛选书库、或建立小说选题/竞品库时使用。
version: 2.4.1
author: Logan
tags: [小说, 番茄小说, 数据采集, 网文, fanqienovel]
---

# 番茄小说资料采集 (fanqie-novel-fetcher)

采集 https://fanqienovel.com 的资料，覆盖两类核心能力：

1. **关键词搜索** —— 按书名 / 作者 / 题材搜书，整理结果清单（默认按「最热」排序，支持相关 / 最新）。
2. **书库筛选** —— 按分类（男频 / 女频 / 都市 / 玄幻…）+ 性别筛选书库，翻页采集（**纯 HTTP，无需浏览器**）；分类名经 `categories.resolve()` 自动转成接口参数，也支持直接列出全部 260 个可用分类。

## 目录结构（标准 skill 布局）

```
fanqie-novel-fetcher/
├── SKILL.md                      # 本文件
├── scripts/
│   ├── fanqie.py                 # CLI 入口：search / library / categories
│   ├── library.py                # 书库采集（纯 HTTP，自动解码 PUA）
│   ├── search.py                 # 关键词搜索（Playwright + a_bogus 自动签名）
│   ├── categories.py             # 分类解析 + 参数文档
│   ├── categories.json           # 260 分类 + 参数说明
│   ├── client.py                 # FanqieHttp（urllib 纯标准库）
│   ├── fontmap.py                # PUA 解码 / pua_ratio 自检 / search 映射加载
│   ├── font_mapping_library.json         # 362 条 PUA→真字映射（library 专用，已验证）
│   ├── font_mapping_search.json  # search 专用映射（build_search_fontmap.py 反推生成）
│   ├── build_search_fontmap.py   # 从详情页对齐反推 search 专用映射
│   ├── seed_search_map_from_cache.py  # 用明文缓存回填 search 映射缺失码位（详情页真值，非猜测）
│   ├── recover_search_map.py     # 封禁冷却后自动探测+重建+校验 search 映射
│   ├── export.py                 # 结果导出 csv/json/markdown
│   └── gen_fontmap_html.py       # 生成字体映射校验页
├── references/                   # 接口/字段/站点参考
│   ├── api_notes.md
│   ├── fields.md
│   └── site_map.md
├── assets/fonts/                 # 站方混淆字体（与映射表同源的 otf）
│   ├── old_599ab49090584e23.otf
│   ├── main.woff2 / range500.woff2 / range700.woff2
├── tools/
│   ├── font_mapping_review.html  # 手动校验+直接保存映射的工具（library 映射）
│   └── search_review.html        # search 映射漂移时自动生成的人工复核页（运行时生成，不提交仓库）
├── samples/                      # 示例输出（非必需，可删除）
└── data/                         # CLI 运行输出目录（自动生成）
```

> 运行时生成、不提交仓库的文件：`tools/search_review.html`（search 漂移复核页）、
> `scripts/.plaintext_cache.json`（search 明文缓存）、`scripts/.session_state.json`（持久化会话）、
> `scripts/.search_guess_cache.json`，均已纳入 `.gitignore`。

## 用法

在仓库根目录运行命令行工具 `scripts/fanqie.py`：

```bash
# 关键词搜索（默认：缓存映射预解 + 自动抽查 3 本真值；默认按「最热」排序）
python scripts/fanqie.py search 修仙 --top 30 --format csv

# 指定排序：relevance=相关 / latest=最新 / hottest=最热（默认 hottest）
python scripts/fanqie.py search 修仙 --top 30 --sort latest

# 想提高探针强度时，增大抽查本数
python scripts/fanqie.py search 修仙 --top 30 --probe-count 5 --detail-sleep 1.0

# 书库按分类筛选（纯 HTTP，无需浏览器；category 传名称或 id；可加 --gender 男频/女频）
# ⚠️ 运行 library 前，务必先确认本地分类是最新的：若站点分类有变动，先跑一次
#    `python scripts/fanqie.py categories --refresh` 更新，再回来搜书库（见下方"先更新分类"规则）。
python scripts/fanqie.py library --category 玄幻 --gender 男频 --pages 3 --format json

# 列出全部可用分类名（共 260 个）
python scripts/fanqie.py categories --format list

# 拉取线上最新分类（纯 HTTP，无需浏览器；返回 260 个含 id/label/名称）
python scripts/fanqie.py categories --online
# 合并线上与本地，生成 categories.refreshed.json（不覆盖原文件，供审阅）
python scripts/fanqie.py categories --save
```

> ⚠️ **先更新分类，再搜书库（强制工作流）**：`library` 依赖本地 `scripts/categories.json` 把「分类名 → category_id」解析成接口参数。若站点分类已变动（新增/改名/改频道），旧映射会让 `resolve()` 拿到错误 id 或漏类。**每次正式跑 `library` 前，先确认分类是最新的**：
> ```bash
> python scripts/fanqie.py categories --refresh   # 拉线上最新分类并直接更新 categories.json
> python scripts/fanqie.py library --category 玄幻 --gender 男频 --pages 3
> ```
> 不确定是否最新时，用 `categories --online` 比对线上总数（当前 260）；数量不一致即说明本地过期，应先 `--refresh`。

输出写入 `data/{search,library,categories}/`，格式支持 `csv` / `json` / `markdown`。

## 实现要点（改前必读 references/）

- **书库(library)** 走官方 JSON 接口 `/api/author/library/book_list/v0/`，**无需浏览器、无需 a_bogus**，纯 HTTP GET 即可
  （实测 `category_id=-1` 与具体分类 id 都正常返回）。依赖 `scripts/client.FanqieHttp`（urllib）。
  文本字段被 PUA 自定义字体混淆（私有区 U+E000–F8FF，实际用到的 362 个码位集中在 U+E3E8–U+E55F 附近），`library.py` 输出经 `fontmap.decode_text` 自动解码，
  映射表 `scripts/font_mapping_library.json`（**library 专用**，来源：Logan66666/noval-ranks-mcp-server 的 OCR 结果，已实测 100% 还原书名/作者/阅读量/字数）。
  若站方轮换字体导致解码出错：跑 `scripts/gen_fontmap_html.py` 生成 `tools/font_mapping_review.html` 人工校验修正，
  把修正后的 JSON 覆盖 `scripts/font_mapping_library.json` 即可（详见 `references/api_notes.md`）。

  **如何判断字体已轮换 / 映射失配**（两步自检，权威流程见 `references/api_notes.md`）：
  1. *自动判据*：对 library 解码后的文本调用 `fontmap.pua_ratio(text)`，若返回值 `> 0`，
     说明出现了映射表未收录的**新 PUA 码位**（字体升级加字或换了码位分配）。
     若返回 `0` 但书名看起来像乱码，则是映射表里字符**本身识别错**（OCR 旧错），pua_ratio 检测不到——
     此时用下面的权威判据。
  2. *权威判据*：用解码出的书名对照 `https://fanqienovel.com/page/{book_id}` 详情页的明文 `<title>`；
     若整批书名对不上（乱码 / 错字），说明码位→真字分配已变，映射需重建
     （参考原项目 Logan66666/noval-ranks-mcp-server 的 OCR 工具链重跑）。
  > 肉眼比校验页字形**不是**可靠判据：番茄站内并行多套混淆字体，只有 `assets/fonts/old_599ab49090584e23.otf`
  >（与映射表同源）才是正确参考；首页 woff2 是另一套方案。
- **字体映射缺口自动校验（search / library 通用）**：解码时若文本出现映射表未收录的 PUA 码位
  （由 `decode_text(..., missing=set())` 自动收集），CLI 会**立即重新生成 `tools/font_mapping_review.html`**
  并打印告警，列出缺失码位（如 `U+E507, U+E3F8 …`），同时最佳努力用系统默认浏览器调起该校验页。
  按缺口所属数据源分别处理：
  - **library 缺口**：标准流程——**用户逐一对缺失码位人工确认正确字符 → 点「保存到 font_mapping_library.json」覆盖映射 → 重跑命令**。
  - **search 缺口**：说明 search 字体有变动或 `font_mapping_search.json` 尚未覆盖到这些码位，
    重跑 `python scripts/build_search_fontmap.py` 重新反推（脚本已覆盖到会从详情页补齐）；
    仍缺的个别码位再手动补入 `font_mapping_search.json`（注意：人工校验页的「保存」按钮
    面向 `font_mapping_library.json`，search 文件需手动编辑 JSON）。
  **未确认前，含缺失码位的数据不得作为可信结论使用。**
  > 注意：番茄站内并行多套混淆字体，校验页仅以同源 `old_599ab49090584e23.otf` 渲染；若缺失码位恰属另一套字体，
  > 校验页字形不可信，需改以书籍详情页明文 `<title>` 为权威依据（见上方「权威判据」）。

- **关键词搜索(search)** 走 `/api/author/search/search_book/v1`，**需要浏览器**：该接口校验 `a_bogus` 签名，
  纯 HTTP 会被拒；用 Playwright 在页面内 `fetch` 调用，由拦截器自动补 `a_bogus`（见 `references/api_notes.md`）。
  **排序**：接口用 `query_type` 区分（实测：0=相关 / 1=最新 / 2=最热）；CLI 暴露为 `--sort relevance|latest|hottest`，**默认 `hottest`（最热）**。
  **search 不应再被视为“稳定静态字体映射问题”**：当前实现已收敛为一条更简单的默认流程——
  - **第一层：缓存映射预解码**。`scripts/font_mapping_search.json` 仍保留，但它的定位已降级为“缓存层 / 加速层”，
    不是权威真值；它可以降低抽查成本，但可能过期。
  - **第二层：真值探针抽查**。`scripts/search.py` 默认会优先挑最“脏”的少量结果（默认 3 本），
    抓 `/page/{id}` 明文详情页（`<title>` / JSON-LD `author` / `window.__INITIAL_STATE__.abstract`）作为真值探针。
  - **漂移即人工复核**：若探针发现“当前解码”与详情页真值冲突，或最终输出仍有未知 PUA，
    自动生成 `tools/search_review.html`；这时应先做结果级人工复核，而不是继续盲信本批 search 数据。
  - **运行时临时映射**：抽查会基于本次真实明文生成 runtime mapping，仅在当前搜索进程内增益后续结果，
    **不会覆盖** `font_mapping_search.json`。
  - **本地明文缓存（核心）**：每本书的明文名/作者/简介按 `book_id` 存入 `scripts/.plaintext_cache.json`，
    复跑时优先命中缓存、尽量不再触网。这比维护一份全局 search 静态映射更可靠，也更抗风控。
  - **低成本批量反推仍保留**：`scripts/build_search_fontmap.py` 仍可用于补充 `font_mapping_search.json`，
    但它现在更像“缓存预热工具”，而不是 search 真值来源。
  - ⚠️ **站方限流（重要）**：详情页 `/page/{id}` 对高频直连极敏感，一次跑几百本且间隔过小会触发
    **路由级 IP 封禁**（返回 200 但空 body，浏览器导航同样拿不到内容，搜索 API 不受影响）。默认只抽查少量结果就是为降低这个风险；
    若你把 `--probe-count` 调大，也应同步把 `--detail-sleep` 调高。
  - 🛡️ **可选代理池**：`build_search_fontmap.py --proxy-file <文件>` 仍支持按 book 轮换代理；需要自备代理基础设施。
- **持久化会话（手动过验证，强烈推荐）**：每次 `search` / `build_search_fontmap` 都会新建一个**空白浏览器上下文**（无 cookie），
  对站方就是"全新匿名访客"，极易触发风控滑块 / 路由级 IP 封禁。解决办法：先手动过一次验证，把 cookie+localStorage 落盘，之后复用。
  - **第一步（一次性，需在真实终端运行，让浏览器窗口弹出来）**：
    ```bash
    python scripts/fanqie.py auth
    ```
    弹出有头浏览器 → 在窗口里手动滑一次滑块 / 登录 → 回到终端按回车 → 会话保存到 `scripts/.session_state.json`。
    非交互环境（无终端）可用 `python scripts/fanqie.py auth --wait 180` 让窗口保持 180 秒后自动保存。
  - **之后**：`search` / `build_search_fontmap` 默认自动复用该会话（`browser_session` 通过 `storage_state` 注入 cookie+localStorage），
    不再每次弹滑块。排障时可加 `--no-session` 强制空白上下文。
  - ⚠️ 会话含登录态，**禁止提交仓库**（已写入 `.gitignore`）。cookie 过期或被风控刷新后会失效——
    表现为搜索返回空且打印"会话可能已失效"，此时重跑 `auth` 覆盖即可。
  - ⚠️ 若是**硬 IP 封禁**（返回 200 但空 body、不弹滑块），cookie 救不了，需用 `--proxy-file` 代理池换 IP（见上）。
- **分类解析**：已校验可靠的「分类名 → category_id」映射，提取为 `scripts/categories.json`（260 个分类，v2 结构含性别专属参数 + API 参数说明）。
  `library --category 都市` 会经 `categories.resolve()` 转成 `category_id=1`。
  **获取最新分类（已内置为 skill 能力）**：
  - `categories --online`：从线上 `/api/author/book/category_list/v0/` 拉取最新分类列表（纯 HTTP，无需浏览器），可 `--format list|csv|json` 查看/导出。
  - `categories --save`：与本地合并，生成 `scripts/categories.refreshed.json`（**不覆盖**原文件，供审阅）；频道归属已由前端 `gender=0/1` 集合自动派生，不再产生「待核对」。
  - `categories --refresh`：拉线上最新分类并**直接更新** `categories.json`（覆盖式；站点已不存在的孤儿分类直接丢弃）。
  **性别来源（关键）**：`category_list` 接口返回的条目本身不含 gender 字段，但书库前端 `/library` 切「读者」tab 时实际请求 `gender=0`(女生观众)/`gender=1`(男生观众)/`-1`(全部)；`gender=0 ∪ gender=1` 恰好覆盖全量 260、`gender=2` 只是女生子集（误用会漏类）。每类频道归属以前端这组请求的 membership 派生：`genders = [-1] + (1 若在男生集) + (2 若在女生集)`，`-1` 为基线（全量视图）。
  ⚠️ **两套 gender 约定不可混用**：`category_list` 端点用 `gender=0=女生观众 / 1=男生观众`（用于**分类的频道归属判定**）；而 `library/book_list` 数据端点用 `gender=2=女频`（用于**书库翻页请求**）。切勿用 `gender=2` 或"统一映射"去判定分类性别——这正是早期误判的根因。
- **字体映射校验**：`tools/font_mapping_review.html` 用站方字体渲染每个 PUA 码位（左）与映射字符（右）对照，
  可手动改、直接写回 `scripts/font_mapping_library.json`（浏览器 File System Access API，Chromium 支持）。
- 接口细节、字段字典、URL 规律见 `references/api_notes.md`、`references/fields.md`、`references/site_map.md`。

## 依赖

```bash
pip install playwright   # 仅 search 需要；library / categories / 解码 纯标准库，无需任何第三方包
playwright install chromium
```

## 注意

- 采集结果仅用于个人研究 / 选题分析；遵守站点速率限制（默认 0.5s / 请求），不要高频并发。
- 运行环境需能访问 fanqienovel.com（国内网络通常可达）。
- 字体混淆是字节系反爬手段；映射表源自历史 OCR，字体若大版本轮换需重新校验（见 `tools/`）。
