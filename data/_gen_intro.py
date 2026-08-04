# -*- coding: utf-8 -*-
import json, os

BASE = r"D:\11_WorkSpace\novel-skills"
FILES = {
    "玄幻 · 男频": "data/library/library_玄幻_男频_20260804_131611.json",
    "都市 · 男频": "data/library/library_都市_男频_20260804_131622.json",
    "古代言情 · 女频": "data/library/library_古代言情_女频_20260804_131645.json",
    "现代言情 · 女频": "data/library/library_现代言情_女频_20260804_131648.json",
}

def parse_readers(s):
    if not s:
        return 0.0
    s = s.replace("人在读", "").replace(" ", "").strip()
    try:
        if "亿" in s:
            return float(s.replace("亿", "")) * 1e8
        if "万" in s:
            return float(s.replace("万", "")) * 1e4
        return float(s)
    except Exception:
        return 0.0

samples = {}
for label, rel in FILES.items():
    with open(os.path.join(BASE, rel), encoding="utf-8") as f:
        data = json.load(f)
    rows = []
    for b in data:
        rows.append({
            "name": b.get("book_name", ""),
            "author": b.get("author", ""),
            "words": b.get("word_count", ""),
            "readers": b.get("read_count", ""),
            "status": b.get("status", ""),
            "url": b.get("url", ""),
            "abs": (b.get("abstract", "") or "").replace("\n", " ")[:70],
            "_r": parse_readers(b.get("read_count", "")),
        })
    rows.sort(key=lambda x: x["_r"], reverse=True)
    for r in rows[:8]:
        r.pop("_r", None)
    samples[label] = rows

with open(os.path.join(BASE, "scripts/categories.json"), encoding="utf-8") as f:
    catj = json.load(f)
cat_list = catj["categories"]
cats = []
for c in cat_list:
    n = c.get("name", "")
    if not n:
        continue
    cats.append({"n": n, "g": c.get("genders", [])})
cats.sort(key=lambda x: x["n"])
CATS = {"total": len(cats), "items": cats}

sj = json.dumps(samples, ensure_ascii=False).replace("</", "<\\/")
cj = json.dumps(CATS, ensure_ascii=False).replace("</", "<\\/")

HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>fanqie-novel-fetcher · 番茄小说资料采集</title>
<style>
  :root{
    --bg:#0e1014; --panel:#161a21; --panel2:#1c212b; --line:#262c38;
    --fg:#dde2ea; --muted:#9aa3b2; --accent:#38bdf8; --accent2:#34d399;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;
    line-height:1.6;font-size:15px}
  .wrap{max-width:1000px;margin:0 auto;padding:32px 22px 80px}
  a{color:var(--accent);text-decoration:none}
  a:hover{text-decoration:underline}
  header.hero{border-bottom:1px solid var(--line);padding-bottom:22px;margin-bottom:30px}
  .badge{display:inline-block;font-size:12px;color:var(--muted);border:1px solid var(--line);
    padding:2px 9px;border-radius:999px;margin-bottom:12px}
  h1{font-size:30px;margin:0 0 8px;letter-spacing:.5px}
  h1 .v{font-size:14px;color:var(--muted);font-weight:400;margin-left:8px}
  .lead{color:var(--muted);max-width:700px;margin:0}
  h2{font-size:20px;margin:42px 0 16px;padding-left:11px;border-left:3px solid var(--accent)}
  h3{font-size:15px;margin:0 0 6px;color:var(--fg)}
  .grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
  @media(max-width:720px){.grid3{grid-template-columns:1fr}}
  .card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px}
  .card .tag{font-size:12px;color:var(--accent2);font-weight:600}
  .card p{color:var(--muted);font-size:13.5px;margin:6px 0 0}
  .mini{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:14px}
  @media(max-width:720px){.mini{grid-template-columns:1fr}}
  .mini .card{padding:12px}
  pre{background:var(--panel2);border:1px solid var(--line);border-radius:8px;
    padding:14px 16px;overflow-x:auto;font-size:13px;color:#cdd6e4;
    font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
  code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
  /* 滚动条：适配深色主题 */
  .pills,pre{scrollbar-width:thin;scrollbar-color:#33405a var(--panel2)}
  .pills::-webkit-scrollbar,pre::-webkit-scrollbar{width:10px;height:10px}
  .pills::-webkit-scrollbar-track,pre::-webkit-scrollbar-track{background:var(--panel2);border-radius:6px}
  .pills::-webkit-scrollbar-thumb,pre::-webkit-scrollbar-thumb{background:#33405a;border-radius:6px}
  .pills::-webkit-scrollbar-thumb:hover,pre::-webkit-scrollbar-thumb:hover{background:var(--accent)}
  .tabs{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0 14px}
  .tab{background:var(--panel);border:1px solid var(--line);color:var(--muted);
    padding:7px 13px;border-radius:8px;cursor:pointer;font-size:13.5px}
  .tab.active{background:var(--accent);color:#06212e;border-color:var(--accent);font-weight:600}
  table{width:100%;border-collapse:collapse;font-size:13.5px;margin-top:4px}
  th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}
  th{color:var(--muted);font-weight:600;background:var(--panel)}
  td.n{color:var(--muted);width:30px}
  .bk{font-weight:600;color:var(--fg)}
  .stat{font-size:13px;color:var(--muted);margin:4px 0 12px}
  .pills{display:flex;flex-wrap:wrap;gap:7px;max-height:232px;overflow:auto;
    background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}
  .pill{font-size:12.5px;color:var(--fg);background:var(--panel2);border:1px solid var(--line);
    padding:4px 10px;border-radius:999px}
  .note{font-size:12.5px;color:var(--muted);margin-top:8px}
  footer{margin-top:50px;border-top:1px solid var(--line);padding-top:18px;
    color:var(--muted);font-size:12.5px}
  /* 侧边目录 */
  html{scroll-behavior:smooth}
  .repo{margin-top:14px;font-size:13.5px}
  .repo a{font-weight:600}
  .toc{position:fixed;top:50%;transform:translateY(-50%);left:18px;width:172px;
    background:var(--panel);border:1px solid var(--line);border-radius:12px;
    padding:14px 12px;z-index:30;box-shadow:0 8px 24px rgba(0,0,0,.35)}
  .toc h4{margin:0 0 10px;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);font-weight:600}
  .toc a{display:block;color:var(--muted);text-decoration:none;font-size:13px;
    padding:6px 10px;border-radius:7px;margin-bottom:2px;transition:background .15s,color .15s}
  .toc a:hover{background:var(--panel2);color:var(--fg)}
  .toc a.active{background:var(--accent);color:#06212e;font-weight:600}
  @media(max-width:1380px){.toc{display:none}}
</style>
</head>
<body>
<nav class="toc" id="toc">
  <h4>目录</h4>
  <a href="#capabilities">能做什么</a>
  <a href="#features">配套能力</a>
  <a href="#usage">命令行用法</a>
  <a href="#samples">真实采集结果</a>
  <a href="#categories">分类覆盖</a>
  <a href="#install">安装与依赖</a>
</nav>
<div class="wrap">
  <header class="hero">
    <span class="badge">Skill · 数据采集 · 番茄小说网</span>
    <h1>fanqie-novel-fetcher <span class="v">v2.4.1</span></h1>
    <p class="lead">采集 fanqienovel.com 的书名、作者、简介与阅读数据。站点用 PUA 私有区字体混淆文本，本工具在采集时自动解码为干净文字，可直接用于题材调研与竞品库搭建。</p>
    <p class="repo"><a href="https://github.com/Logan66666/fanqie-novel-fetcher.git" target="_blank" rel="noopener">GitHub 项目地址 ↗ github.com/Logan66666/fanqie-novel-fetcher</a></p>
  </header>

  <h2 id="capabilities">能做什么</h2>
  <div class="grid3">
    <div class="card">
      <div class="tag">关键词搜索</div>
      <h3>search</h3>
      <p>按书名 / 作者 / 题材搜书。浏览器内 fetch 自动补签名，默认按最热排序，支持相关 / 最新。</p>
    </div>
    <div class="card">
      <div class="tag">书库筛选</div>
      <h3>library</h3>
      <p>按分类 + 性别翻页采集。纯 HTTP，无需浏览器；内置 362 条 PUA 映射自动解码。</p>
    </div>
    <div class="card">
      <div class="tag">分类查询</div>
      <h3>categories</h3>
      <p>共 260 个分类（男频 / 女频 / 不限），名称自动转接口参数；也可直接列出全部分类名。</p>
    </div>
  </div>

  <h2 id="features">配套能力</h2>
  <div class="mini">
    <div class="card"><h3>PUA 字体解码</h3><p>私有区乱码还原为可读文字，library 映射已实测 100% 还原。</p></div>
    <div class="card"><h3>缺口自动校验</h3><p>出现未收录码位即生成复核页并告警，未确认前不当作可信结论。</p></div>
    <div class="card"><h3>持久化会话</h3><p>auth 手动过一次验证，cookie 落盘复用，降低风控触发。</p></div>
    <div class="card"><h3>本地明文缓存</h3><p>按 book_id 缓存干净文本，复跑优先命中、尽量不触网。</p></div>
    <div class="card"><h3>可选代理池</h3><p>封禁时按 book 轮换代理换 IP（需自备基础设施）。</p></div>
    <div class="card"><h3>多格式导出</h3><p>统一输出 csv / json / markdown，写入 data/ 目录。</p></div>
  </div>

  <h2 id="usage">命令行用法</h2>
  <pre>python scripts/fanqie.py search 修仙 --top 30 --format csv
python scripts/fanqie.py search 修仙 --top 30 --sort latest
python scripts/fanqie.py library --category 玄幻 --gender 男频 --pages 3 --format json
python scripts/fanqie.py categories --format list

# 首次使用建议先过一次验证，之后 search 自动复用会话
python scripts/fanqie.py auth</pre>
  <p class="note">library / categories / 解码均为纯标准库，无需第三方包；仅 search 需要 <code>playwright</code> + chromium。</p>

  <h2 id="samples">真实采集结果</h2>
  <p class="stat">以下为本次运行 <code>library</code> 实时采集、已自动解码 PUA 混淆的样本（每个分类按在读人数取前 8 本）：</p>
  <div class="tabs" id="tabs"></div>
  <div id="table"></div>

  <h2 id="categories">分类覆盖</h2>
  <p class="stat" id="catstat"></p>
  <div class="tabs" id="catfilter" style="margin-top:0">
    <button class="tab active" data-f="all">全部</button>
    <button class="tab" data-f="M">男频</button>
    <button class="tab" data-f="F">女频</button>
    <button class="tab" data-f="B">跨频道</button>
  </div>
  <div class="pills" id="pills"></div>
  <p class="note">分类名经 <code>categories.resolve()</code> 自动转成接口参数；点击上方按钮可按频道筛选。频道归属以前端书库 <code>/library</code> 切「读者」tab 的实际请求（女生 <code>gender=0</code> / 男生 <code>gender=1</code>）逐类派生，覆盖全部 260 个分类。</p>

  <h2 id="install">安装与依赖</h2>
  <pre>pip install playwright   # 仅 search 需要
playwright install chromium</pre>
  <p class="note">将本目录整体复制到宿主的 skills 目录（如 <code>~/.skills/fanqie-novel-fetcher/</code>）即可被相应工具加载。采集仅用于个人研究，遵守站点速率限制，不要高频并发。</p>

  <footer>
    fanqie-novel-fetcher · 番茄小说资料采集 · 数据来自 fanqienovel.com（采集时解码 PUA 字体混淆）。
  </footer>
</div>

<script>
const SAMPLES = __SAMPLES_JSON__;
const CATS = __CATS_JSON__;
const tabsEl = document.getElementById('tabs');
const tableEl = document.getElementById('table');
let active = Object.keys(SAMPLES)[0];

function render(){
  tabsEl.innerHTML = '';
  Object.keys(SAMPLES).forEach(l=>{
    const b = document.createElement('button');
    b.className = 'tab' + (l === active ? ' active' : '');
    b.textContent = l;
    b.onclick = () => { active = l; render(); };
    tabsEl.appendChild(b);
  });
  const rows = SAMPLES[active] || [];
  const t = document.createElement('table');
  t.innerHTML = '<thead><tr><th>#</th><th>书名</th><th>作者</th><th>字数</th><th>在读</th><th>状态</th><th>详情</th></tr></thead>';
  const tb = document.createElement('tbody');
  rows.forEach((r, i)=>{
    const tr = document.createElement('tr');
    const meta = [String(i+1), r.name, r.author, r.words, r.readers, r.status];
    meta.forEach((c, idx)=>{
      const td = document.createElement('td');
      if (idx === 0) td.className = 'n';
      if (idx === 1) td.className = 'bk';
      td.textContent = c;
      tr.appendChild(td);
    });
    const td = document.createElement('td');
    const a = document.createElement('a');
    a.href = r.url; a.target = '_blank'; a.textContent = '打开';
    td.appendChild(a);
    tr.appendChild(td);
    tb.appendChild(tr);
  });
  t.appendChild(tb);
  tableEl.innerHTML = '';
  tableEl.appendChild(t);
}

const catstat = document.getElementById('catstat');
const pillsEl = document.getElementById('pills');
let catFilter = 'all';
function gtype(g){
  if (g.length === 1 && g[0] === -1) return 'U';
  if (g.includes(1) && g.includes(2)) return 'B';
  if (g.includes(1)) return 'M';
  if (g.includes(2)) return 'F';
  return 'U';
}
function renderCats(){
  const items = CATS.items.filter(it => catFilter === 'all' ? true : gtype(it.g) === catFilter);
  catstat.textContent =
    '共 ' + CATS.total + ' 个分类：男频 ' + CATS.items.filter(i=>gtype(i.g)==='M').length +
    ' / 女频 ' + CATS.items.filter(i=>gtype(i.g)==='F').length +
    ' / 跨频道 ' + CATS.items.filter(i=>gtype(i.g)==='B').length +
    '（部分分类跨频道，故分项之和大于总数）。';
  pillsEl.innerHTML = '';
  items.forEach(it=>{
    const s = document.createElement('span');
    s.className = 'pill';
    s.textContent = it.n;
    pillsEl.appendChild(s);
  });
}
document.querySelectorAll('#catfilter .tab').forEach(b=>{
  b.onclick = () => {
    document.querySelectorAll('#catfilter .tab').forEach(x=>x.classList.remove('active'));
    b.classList.add('active');
    catFilter = b.dataset.f;
    renderCats();
  };
});
renderCats();

render();

// 侧边目录：滚动高亮当前章节
(function(){
  const links = Array.from(document.querySelectorAll('#toc a'));
  const secs = links.map(a => document.getElementById(a.getAttribute('href').slice(1)));
  function onScroll(){
    const y = window.scrollY + 160;
    let idx = 0;
    secs.forEach((s, i) => { if (s && s.offsetTop <= y) idx = i; });
    links.forEach((a, i) => a.classList.toggle('active', i === idx));
  }
  window.addEventListener('scroll', onScroll, {passive:true});
  window.addEventListener('resize', onScroll);
  onScroll();
})();
</script>
</body>
</html>
"""

HTML = HTML.replace("__SAMPLES_JSON__", sj).replace("__CATS_JSON__", cj)

out = os.path.join(BASE, "fanqie_skill_intro.html")
with open(out, "w", encoding="utf-8") as f:
    f.write(HTML)
print("written:", out)
print("samples:", {k: len(v) for k, v in samples.items()})
print("categories total:", CATS["total"], "items:", len(CATS["items"]))
