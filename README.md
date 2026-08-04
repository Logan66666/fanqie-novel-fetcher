# fanqie-novel-fetcher · 番茄小说资料采集

采集 [fanqienovel.com](https://fanqienovel.com) 的书名、作者、简介与阅读数据。
原站点用 PUA 私有区字体混淆文本，本工具可在采集时自动解码为准确真实的文字。

[能力介绍](https://logan66666.github.io/fanqie-novel-fetcher/fanqie_skill_intro.html) · [SKILL.md](./SKILL.md)

## 能力一览

| 命令 | 说明 | 方式 |
|------|------|------|
| `search` | 按关键词搜书（书名/作者/题材），支持最热/相关/最新排序 | 浏览器注入签名 + PUA 解码 |
| `library` | 按分类+性别翻页采集书库内容，覆盖全部 260 个分类 | 纯 HTTP，无需浏览器 |
| `categories` | 列出/刷新全量分类（260 个，可 `--refresh` 更新），自动转接口参数 | 纯 HTTP |

**配套能力**：PUA 字体自动解码（自动映射）、缺口自动校验告警、持久化会话复用（降低风控）、本地明文缓存（减少重复请求）、可选代理池轮换、多格式导出（CSV / JSON / Markdown）。

## 快速上手

```bash
# 安装依赖（仅 search 需要浏览器）
pip install playwright && playwright install chromium

# 关键词搜索——按最热排序，取前 30 本，导出 CSV
python scripts/fanqie.py search 修仙 --top 30 --format csv

# 书库筛选——玄幻男频，翻 3 页，导出 JSON
python scripts/fanqie.py library --category 玄幻 --gender 男频 --pages 3 --format json

# 列出全部分类（260 个）
python scripts/fanqie.py categories --format list

# 首次使用建议先过一次验证（弹窗手动滑块，之后自动复用会话）
python scripts/fanqie.py auth
```

输出写入 `data/{search,library}/` 目录。`library` 和 `categories` 为纯标准库运行，无需任何第三方包；仅 `search` 需要 Playwright + Chromium。

## 安装

把本目录整体复制到 Skill 宿主的 skills 目录：

- 用户级：`~/.skills/fanqie-novel-fetcher/`
- 项目级：`<项目>/.skills/fanqie-novel-fetcher/`

或在仓库根目录原地运行 CLI（如上方的快速上手示例）。

## License

仅供个人研究 / 选题分析使用，请遵守站点速率限制与 robots 规则。

## 致谢

- [Linux.do](https://linux.do) 社区的技术讨论与思路启发。
