# 站点 URL 规律（Site Map）

| 功能 | URL 模板 | 数据来源 |
| --- | --- | --- |
| 关键词搜索 | `https://fanqienovel.com/search/<关键词(URL编码)>` | XHR `GET /api/author/search/search_book/v1`（需 a_bogus 签名） |
| 书库筛选 | `https://fanqienovel.com/library?enter_from=menu` | XHR `GET /api/author/library/book_list/v0/` |
| 书籍详情 | `https://fanqienovel.com/page/<bookId>` | 页面 SSR 明文（`<title>` / JSON-LD `author` / `window.__INITIAL_STATE__.abstract`）；`/book/<bookId>` 路由 404 |
| 作者主页 | `https://fanqienovel.com/author/<authorId>` | `/api/author/homepage/...` |

## 数据来源说明

- 搜索与书库均为客户端渲染 SPA，纯抓取 HTML 拿不到列表（SSR 的 `__INITIAL_STATE__` 中对应列表为空或未注入）。
- **搜索（search）**：需 a_bogus 签名，**走 Playwright**，在 `page.evaluate(async () => fetch('/api/...'))` 内调用，由站内 fetch 拦截器自动补签名。
- **书库（library）**：**纯 HTTP GET** 即可拿到结构化数据（实测无 a_bogus 校验），由 `scripts/client.FanqieHttp`（urllib）发起。
- 分类筛选在书库页通过 UI 选择，对应 `category_id` 见 `scripts/categories.json`（已与线上 `/api/author/book/category_list/v0/` 校验一致）。
- 搜索与书库的文本字段经 PUA 字体混淆（library 由 `font_mapping_library.json` 解码；search 也可能含 PUA 且随会话轮换，经 `font_mapping_search.json` 预解 + 详情页真值探针校验），详见 `references/api_notes.md`。
