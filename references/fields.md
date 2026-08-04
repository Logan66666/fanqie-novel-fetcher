# 输出字段字典（Fields）

`scripts/fanqie.py` 把不同来源（search / library）归一化为以下字段（见 `scripts/export.py` 的 `FIELD_ORDER`）：

| 字段 | 含义 | 来源 / 备注 |
| --- | --- | --- |
| `book_id` | 书籍 ID | `bookId` |
| `book_name` | 书名 | `bookName`（library 经 `font_mapping_library.json` 解码；search 经 `font_mapping_search.json` 缓存映射预解 + 详情页真值探针校验，见 api_notes.md） |
| `author` | 作者 | `author`（同上） |
| `category` | 分类 | `category`（如 都市日常、玄幻） |
| `status` | 连载/完结 | `creation_status` → `0=连载中 / 1=已完结`，缺失留空 |
| `word_count` | 字数 | `word_count`（library 为 PUA 解码后值，search 为 int 转「X万字」） |
| `read_count` | 在读人数 | `read_count`（library 为 PUA 解码后值；search 返回 int，原样透出） |
| `abstract` | 简介 | `abstract` / `book_abstract`（library 解码同上；search 可能含 PUA，同样经缓存映射 + 真值探针处理） |
| `cover` | 封面图 URL | `thumb_url` / `thumbUri`（带签名会过期） |
| `source` | 来源 | `search` / `library` |
| `url` | 书籍详情页 | `https://fanqienovel.com/page/<bookId>`（`/book/` 路由 404，详情页真实路由是 `/page/`） |

## 各接口原始字段映射

### 书库（library，纯 HTTP GET）
- 接口：`GET /api/author/library/book_list/v0/`
- 走 `scripts/library.py`（用 `client.FanqieHttp`，**不需要 Playwright**）
- 原始字段：`book_id, book_name, author, abstract, creation_status, word_count, read_count, thumb_url, last_chapter_time`
- **文本字段被 PUA 私有区字体混淆**（U+E000–F8FF），`library.py` 的 `_norm()` 自动调用 `fontmap.decode_text()` 还原为可读中文与真实数字。

### 搜索（search，浏览器内 fetch）
- 接口：`GET /api/author/search/search_book/v1`
- 走 `scripts/search.py`（Playwright，a_bogus 由站内 fetch 拦截器自动补）
- 原始字段：`book_id, book_name, author, book_abstract, category, creation_status, word_count(int), last_chapter_title, thumb_url`
- 返回字段含 `read_count(int)` / `word_count(int)`；但 `book_name` / `author` / `book_abstract` **可能含 PUA 混淆且随会话轮换**，
  经 `font_mapping_search.json` 缓存映射预解 + `/page/{id}` 详情页真值探针校验（漂移时生成 `tools/search_review.html` 人工复核，详见 api_notes.md）。

> 封面 `thumb_url` / `thumbUri` 含 `x-expires` 与 `x-signature`，下载后会过期；如需长期保存，抽取后尽快下载图片到本地或转存。
