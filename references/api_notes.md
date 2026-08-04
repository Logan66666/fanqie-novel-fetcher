# fanqienovel.com 接口笔记（API Notes）

> 探测时间：2026-07-28。站点为 SPA（React），`window.__INITIAL_STATE__` 注入骨架，
> 但搜索/书库实际列表走客户端 XHR。以下为实测验证结论（已端到端跑通）。

## 关键技巧：a_bogus 自动注入（仅 search 需要）

**搜索接口**要求 `a_bogus` 签名参数（字节系反爬）。但**页面加载后，其内部的
`fetch` 拦截器会自动为发往 `fanqienovel.com/api/...` 的请求计算并补上 `a_bogus`**。

因此搜索的正确做法是：用 Playwright 打开任意站内页面让拦截器就绪，然后在
`page.evaluate(async () => fetch('/api/...'))` 里调用接口——**不要自己算签名**。
纯 Node/Python 直接打搜索接口会因缺 `a_bogus` 被拒（早期试过会返回 `-2 参数有误`/WAF 403）。

> ⚠️ **library 接口实测不需要 a_bogus**，纯 HTTP GET 即可，别多此一举走浏览器。

## 可用接口

### 书库（✅ 无需浏览器、无需 a_bogus，纯 HTTP GET）
- `GET /api/author/library/book_list/v0/`
- 参数（完整说明见 `scripts/categories.json` 内嵌 `library_api_params`）：

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `page_count` | int | 18 | 每页条数 |
| `page_index` | int | 0 | 页码（从 0 开始） |
| `gender` | int | -1 | 频道：`-1`=不限, `1`=男频, `2`=女频 |
| `category_id` | int | -1 | 分类 id（见 categories.json，260 个分类） |
| `creation_status` | int | -1 | 连载状态：`-1`=不限, `0`=连载中, `1`=已完结 |
| `word_count` | int | -1 | 字数区间：`-1`=全部, `0`=30万以下, `1`=30-50万, `2`=50-100万, `3`=100-200万, `4`=200万以上（5/6 回退为全部） |
| `book_type` | int | -1 | 书籍类型：`-1`=不限, `2`=正常（0/1/3 返回 code=-2 错误） |
| `sort` | int | 0 | 排序：`0`=最热, `1`=最新, `2`=字数降序（3/4 回退为最热） |

- 返回：`{code:0, data:{book_list:[...], has_more:bool, total_count:N}}`（total_count 封顶 10000）
- 单条字段：`book_id, book_name, author, abstract, thumb_url/thumb_uri, creation_status, word_count, read_count`
- 书库接口**不支持**关键词过滤，只能按分类 + 性别筛选。
- 走 `scripts/library.py`，用 `client.FanqieHttp` 纯 HTTP 调用（**不需要 Playwright**）。

#### ⚠️ 文本字段 PUA 字体混淆（2026-07-28 实测）
library 接口的**文本字段被字节系「自定义字体反爬」污染**：大量常用汉字和全部数字
被替换为 Unicode 私有区（PUA, U+E000–F8FF）码位，需站方 woff2 字体才能渲染为真实字形。
实测 20 条样本的 PUA 占比：

| 字段 | PUA 占比 | 可用性 |
|---|---|---|
| `book_name` | ~52% | ⚠️ 半残（如「游戏\ue4ac侵」） |
| `abstract` | ~47% | ⚠️ 半残 |
| `author` | ~41% | ⚠️ 半残 |
| `read_count` | ~77% | ❌ 数字全为 PUA（如 `\ue504\ue504\ue474.\ue53c…读`） |
| `word_count` | ~86% | ❌ 同上 |
| `book_id` / `thumb_url` / `creation_status` / `last_chapter_time` | 0% | ✅ 干净可用 |

- 之前终端里看到的「口口口」= 这些 PUA 码位没有对应字体，**不是编码/抓取错误**，
  数据本身就是混淆过的。
- **修正（2026-07-29）**：search 接口的 `read_count`/`word_count` 仍是干净 int，
  但 `book_name` / `author` / `book_abstract` **可能含 PUA 混淆且会轮换**；不能再把 search 当作“天然干净文本”处理。

#### ✅ 已破解（2026-07-28）：`scripts/font_mapping_library.json` + `scripts/fontmap.py`
- 映射表来源：用户旧项目 **Logan66666/noval-ranks-mcp-server** 的 OCR 结果
  （`cache/mappings/599ab49090584e23_mapping.json`，362 条），与 library 当前使用的字体
  `assets/fonts/old_599ab49090584e23.otf` **同源**，对其 **100% 正确、零缺失**——说明番茄的
  PUA 码位→真字映射在字体文件轮换后仍保持稳定（轮换的是字形文件名，不是码位分配）。
  ⚠️ 这里的"100% 正确"只针对 `old_599ab49090584e23.otf`；首页的 `dc027189e0ba4cd.woff2`
  是另一套方案（见下方"并行多套混淆字体"），不能混用、也不可用于校验。
- `library.py` 的 `_norm()` 已自动调用 `fontmap.decode_text()`，输出即干净文本
  （书名/作者/简介/阅读量/字数全还原，如「十日终焉 | 杀虫队队员 | 257.3万人在读」）。
- **注意社区 charset 表不可信**：ying-ck/fanqienovel-downloader 的 charset.json
  （偏移法 `码位-58344` 取数组）实测解码错乱，勿用。
- ⚠️ **番茄站内并行多套混淆字体，不通用！**
  - 首页 @font-face 的 `dc027189e0ba4cd[-500|-700].woff2`（font-family=DNMrHsV173Pd4pgy）
    是**另一套方案**：与 library 数据字体同码位字形 **0/352 相同**，用它渲染 library
    的 PUA 会得到"全错"的假象。存于 `assets/fonts/main.woff2` 等（仅留档，**勿用于校验页**）。
  - library 接口数据对应的字体 = 旧项目的 `599ab49090584e23.otf`
    （存 `assets/fonts/old_599ab49090584e23.otf`），映射表与它同源，校验页用这个字体。
  - 映射正确性的**权威验证方法**不是看字体，而是：用解码出的书名对照
    `https://fanqienovel.com/page/{book_id}` 详情页的明文 `<title>`（已 3/3 逐字通过）。

#### 🔧 失效自检 / 如何判断字体已轮换、映射失配

字体是字节系反爬手段，可能随时轮换（换文件名、加新码位、甚至改码位→真字分配）。
判断映射是否**仍然有效**，用以下两种判据（不要靠肉眼比字形）：

**判据 A — 自动：`pua_ratio` 检测新码位**（覆盖「字体升级加字」）
`fontmap.pua_ratio(text)` 返回字符串里 PUA 字符占比（0–1）。对**解码后**文本调用：
- 返回 `0` → 没有未收录的 PUA 码位（但映射里的字符仍可能是 OCR 旧错，见判据 B）。
- 返回 `> 0` → 出现映射表未收录的新 PUA 码位，说明字体已升级加字或换了码位分配，
  需重建映射。

```python
import sys; sys.path.insert(0, "scripts")
from library import fetch_library
from fontmap import pua_ratio, decode_text

books = fetch_library(category="玄幻", gender="男频", pages=1)
bad = 0
for b in books:
    name = decode_text(b.get("book_name", ""))
    if pua_ratio(name) > 0:
        bad += 1
        print("新 PUA 码位未收录:", b.get("book_id"), name)
print(f"解码后仍有 PUA 的书: {bad}/{len(books)}")
```

**判据 B — 权威：对照书籍详情页明文 title**（覆盖「码位→真字分配被改」）
`pua_ratio` 为 0 但书名像乱码时，用解码书名对照详情页 `<title>`：
- `fanqienovel.com/page/{book_id}` 的 `<title>` 是明文字符串。
- 若一批书名逐字对不上 → 旧映射的码位分配已失效，需重建。
- 这是唯一能发现"映射字符写错但仍是正常汉字"的方法（pua_ratio 检测不到这种）。

**处理流程（确认失配后）**
1. 跑 `python scripts/gen_fontmap_html.py` 重新生成 `tools/font_mapping_review.html`
   （左侧用同源 otf 渲染站方字形，右侧是可编辑的映射字符，逐条对照）。
2. 手动改错处，页面「保存到 font_mapping_library.json」直接覆盖 `scripts/font_mapping_library.json`
   （Chromium 用 File System Access API 直写；其它浏览器降级为下载/复制）。
3. 若是大版本轮换（整批错、otf 也已失效）：参考原项目
   [Logan66666/noval-ranks-mcp-server](https://github.com/Logan66666/noval-ranks-mcp-server)
   的 OCR 工具链重新识别当前 woff2，生成新的 `font_mapping_library.json`。

### 搜索（✅ 需浏览器注入 a_bogus，GET）
- `GET /api/author/search/search_book/v1`
- 参数：`filter=127%2C127%2C127%2C127&page_count=10&page_index=0&query_type=0&query_word=<kw>`
- `query_type` 排序映射（2026-07-30 实测抓包确认）：`0`=相关（默认 tab）、`1`=最新、`2`=最热。CLI 已暴露为 `--sort relevance|latest|hottest`，默认 `hottest`。`filter` 四段掩码在三种排序下均保持 `127,127,127,127` 不变。
  （`query_word` 需 `encodeURIComponent`）
- 返回：`{code:0, data:{search_book_data_list:[...], search_author_data_list:[...], total_count:N}}`
- 单条字段：`book_id, book_name, author, book_abstract, category, creation_status, word_count(int), read_count(int), last_chapter_title, thumb_url/thumb_uri`
- 书名 / 作者名均可作为 `query_word`。
- 走 `scripts/search.py`，在浏览器内 `fetch` 调用（a_bogus 自动补）。当前 search 实现已收敛为**单一路径**：
  先用 `font_mapping_search.json` 预解，再自动抽查少量 `/page/{book_id}` 明文作为真值探针；若探针发现映射漂移或最终输出仍有未知 PUA，自动生成 `tools/search_review.html` 进入人工复核。

### ~~榜单~~（❌ 已移除）
- ~~`GET /api/rank/recommend/list?rank_type=male|female|0|1`~~
- 该接口只回约 **9 条且男/女频完全相同**（首本均为"特工易冷"），是"推荐流"不是分性别热榜，
  且无阅读量字段。**不适合做题材热度/竞争度分析**，已从 skill 中移除。

## 分类 id 来源（v2 结构，已校验可用）
- 已校验的 `scripts/categories.json` 是可靠的「分类名 → category_id」映射（原始数据结构含 5 列：
  读者性别 / 内容分类 / 完整参数 / 读者性别参数 / 内容分类参数），提取为 `scripts/categories.json`：
  - **260 个去重分类**，每个名称对应唯一 `category_id`（与线上 `/api/author/book/category_list/v0/` 数字 id 一致）。
  - v2 新增：每条含 `male_param`/`female_param`/`all_param`（性别专属原始参数）、
    内嵌 `library_api_params`（上述表格的机器可读版）。
  - 性别映射：`audience1` = 男频(gender=1)，`audience0` = 女频(gender=2)，无前缀 = 不限(gender=-1)。
- `categories.resolve(name_or_id, gender)` 把用户传入的「名称 / 数字 id / 原始参数(如
  `audience1-cat0-1`)」统一解析为 `(gender, category_id)`。

### 分类列表接口 `category_list/v0/`（✅ 纯 HTTP，含最新分类与频道归属）
- `GET /api/author/book/category_list/v0/?gender=<g>`
- 返回 list[dict]，每项含 `category_id / label / name / description`（**无 per-item 性别字段**）。
  `label` 是分类法类型（主分类 / 主题 / 角色 / 情节 / 视角…），前端「主题/角色/情节」tab 是按其本地分组。
- 书库前端 `/library` 切「读者」tab 时，用此接口的 `gender` 参数过滤分类列表：
  - `gender=-1` → 全部观众（260）
  - `gender=1`  → 男生观众（153）
  - `gender=0`  → 女生观众（181）
  - `gender=0 ∪ gender=1` 恰好覆盖全量 260，交集 74 为跨频道分类（用 Playwright 抓包确认）。
- **频道归属判定**：每类 `genders = [-1] + (1 若在男生集 gender=1) + (2 若在女生集 gender=0)`，`-1` 为基线。
  这正是 `categories --save` / `--refresh` 自动派生性别的依据，无需人工猜测。
- ⚠️ **两套 gender 约定不可混用**：本接口用 `gender=0=女生观众 / 1=男生观众`；而上面书库数据接口
  `library/book_list/v0/` 用 `gender=2=女频 / 1=男频`。前者用于**判定分类属于哪个频道**，后者用于
  **书库翻页请求**。切勿用 `gender=2`（或"统一映射"）去判定分类性别——`gender=2` 只是女生子集，
  误用会把明显女频分类（如「追妻火葬场」）漏判，正是早期误分类的根因。

## 通用请求头（HTTP 接口）
```
User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36
Accept: application/json, text/plain, */*
Origin: https://fanqienovel.com
Referer: https://fanqienovel.com/
Accept-Language: zh-CN,zh;q=0.9
```

## 失效排查
站点改版时：若接口路径变更，从书库/搜索页 HTML 的 `<script src>` 下载对应 bundle，
grep `/api/` 重新定位端点；必要时用浏览器开发者工具抓包确认当前请求路径与参数。
（本 skill 未内置接口发现脚本，排查以手动抓包为准。）
若 `a_bogus` 校验策略升级导致 in-page fetch 仍被拒，需重新确认拦截器逻辑。
