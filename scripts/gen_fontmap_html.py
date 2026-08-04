# -*- coding: utf-8 -*-
"""生成 PUA 字体映射校验页面（手动校验 + 直接保存工具）。

把与映射表同源的站方字体 base64 内嵌进单文件 HTML，把 font_mapping_library.json 的每条
「PUA 码位 -> 真实字符」渲染成对照卡片：
  - 左边（蓝色大字）用站方字体渲染 PUA 码位，显示网页上用户实际看到的真字形；
  - 右边输入框是当前映射表给出的字符。
两边字形应一致；不一致即映射错误，可直接在输入框改，改完点「保存到 font_mapping_library.json」
用浏览器文件写入 API 直接覆盖映射文件（localStorage 同时留存，刷新不丢）。

用法:
    python gen_fontmap_html.py [--font path/to.otf] [--out out.html]
默认字体: <repo>/assets/fonts/old_599ab49090584e23.otf
默认输出: <repo>/tools/font_mapping_review.html
"""
import argparse
import base64
import datetime
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def find_repo_root():
    """向上找包含 SKILL.md 的目录作为仓库根。"""
    p = HERE
    for _ in range(5):
        if os.path.exists(os.path.join(p, "SKILL.md")):
            return p
        p = os.path.dirname(p)
    # 兜底：scripts -> repo 为 3 层
    return os.path.dirname(os.path.dirname(os.path.dirname(HERE)))


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>番茄字体映射校验</title>
<style>
  @font-face {{
    font-family: 'FanqieObf';
    src: url(data:font/{mime};base64,{font_b64}) format('{fmt}');
    font-display: block;
  }}
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{
    background:#16181d; color:#e8eaed;
    font-family:'Segoe UI','Microsoft YaHei',sans-serif;
    padding:24px; max-width:1100px; margin:0 auto;
  }}
  h1 {{ font-size:20px; margin-bottom:2px; }}
  .sub {{ color:#9aa0a6; font-size:13px; margin-bottom:14px; }}

  /* —— 顶部说明：可扫读的图例 + 步骤 —— */
  .intro {{
    background:#1e2229; border:1px solid #2a2e36; border-radius:10px;
    padding:14px 18px; margin-bottom:14px; font-size:13px; line-height:1.7;
  }}
  .legend {{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:10px; }}
  .legend .demo {{ display:flex; align-items:center; gap:8px; }}
  .legend .g-obf {{
    font-family:'FanqieObf'; font-size:30px; color:#63b3ed; line-height:1;
  }}
  .legend .g-map-static {{
    font-size:26px; color:#e8eaed; background:#22262e;
    border:1px solid #3a3f4a; border-radius:8px; padding:2px 8px;
  }}
  .legend .arrow {{ color:#4a5568; font-size:16px; }}
  .legend .txt {{ color:#cbd5e0; }}
  .legend .txt b {{ color:#63b3ed; }}
  ol.steps {{ margin:4px 0 8px 20px; color:#cbd5e0; }}
  ol.steps li {{ margin:3px 0; }}
  ol.steps b {{ color:#f6ad55; }}
  .note {{
    color:#9aa0a6; border-left:3px solid #c05621; padding-left:10px;
    font-size:12.5px; margin-top:4px;
  }}

  .toolbar {{
    position:sticky; top:0; z-index:10;
    background:#16181d; padding:12px 0; margin-bottom:12px;
    display:flex; gap:10px; align-items:center; flex-wrap:wrap;
    border-bottom:1px solid #2a2e36;
  }}
  .btn {{
    background:#2b6cb0; border:none; color:#fff; padding:8px 16px;
    border-radius:8px; font-size:14px; cursor:pointer;
  }}
  .btn:hover {{ background:#3182ce; }}
  .btn.ghost {{ background:#22262e; border:1px solid #3a3f4a; color:#cbd5e0; }}
  .btn.warn {{ background:#c05621; }}
  .stats {{ color:#9aa0a6; font-size:13px; margin-left:auto; }}
  .stats b {{ color:#68d391; }}
  .stats .edited-n {{ color:#f6ad55; }}
  .grid {{
    display:grid; grid-template-columns:repeat(auto-fill,minmax(150px,1fr));
    gap:10px;
  }}
  .card {{
    background:#1e2229; border:1px solid #2a2e36; border-radius:10px;
    padding:10px; text-align:center; position:relative;
  }}
  .card.edited {{ border-color:#f6ad55; background:#241f18; }}
  .card .cp {{ font-size:11px; color:#718096; font-family:Consolas,monospace; }}
  .pair {{ display:flex; align-items:center; justify-content:center; gap:8px; margin:8px 0; }}
  .g-obf {{
    font-family:'FanqieObf'; font-size:40px; line-height:1;
    color:#63b3ed; min-width:44px;
  }}
  .arrow {{ color:#4a5568; font-size:14px; }}
  .g-map {{
    width:44px; height:48px; text-align:center; font-size:32px;
    background:#22262e; border:1px solid #3a3f4a; border-radius:8px;
    color:#e8eaed; font-family:'Microsoft YaHei',sans-serif;
  }}
  .card.edited .g-map {{ border-color:#f6ad55; color:#f6ad55; }}
  .g-map:focus {{ outline:none; border-color:#63b3ed; }}
  #toast {{
    position:fixed; bottom:24px; left:50%; transform:translateX(-50%);
    background:#2d3748; color:#e8eaed; padding:10px 24px; border-radius:8px;
    font-size:14px; opacity:0; transition:opacity .3s; pointer-events:none;
  }}
  #toast.show {{ opacity:1; }}
</style>
</head>
<body>
<h1>番茄小说 PUA 字体映射校验</h1>
<div class="sub">参考字体: {font_name} ｜ 映射来源: font_mapping_library.json（{n} 条）｜ 生成于 {gen_time}</div>

<div class="intro">
  <div class="legend">
    <div class="demo">
      <span class="g-obf">字</span><span class="arrow">→</span><span class="g-map-static">字</span>
    </div>
    <div class="txt">
      <b>左（蓝字）</b>＝用站方字体渲染的 PUA 码位，即网页上用户实际看到的真字形；
      <b>右（输入框）</b>＝映射表当前字符。两者应当相同。
    </div>
  </div>
  <ol class="steps">
    <li>逐张核对：左右字形<b>不一致</b>即映射可能有误。</li>
    <li>直接在右侧输入框改正（改后卡片变<b>橙框</b>），改动自动存浏览器，刷新不丢。</li>
    <li>核对完点 <b>「保存修改」</b> 直接覆盖映射文件（不支持的浏览器自动降级为下载）。</li>
  </ol>
  <div class="note">⚠️ 校验映射的权威依据是书籍详情页明文标题，而非肉眼比字形——番茄站内并行多套混淆字体，本页参考字形仅来自与映射表同源的 otf 字体。</div>
</div>

<div class="toolbar">
  <button class="btn ghost" id="btnOnlyEdited">只看已修改</button>
  <button class="btn warn" id="btnReset">恢复默认</button>
  <button class="btn" id="btnSave">保存修改</button>
  <span class="stats">共 <b id="nTotal">0</b> 条 ｜ 已修改 <b class="edited-n" id="nEdited">0</b> 条</span>
</div>

<div class="grid" id="grid"></div>
<div id="toast"></div>

<script>
const MAPPING = {mapping_json};
const LS_KEY = 'fanqie_fontmap_edits_v1';
let edits = {{}};
try {{ edits = JSON.parse(localStorage.getItem(LS_KEY) || '{{}}'); }} catch(e) {{}}

const grid = document.getElementById('grid');
const entries = Object.entries(MAPPING).sort((a,b) => a[0].codePointAt(0) - b[0].codePointAt(0));
document.getElementById('nTotal').textContent = entries.length;

let onlyEdited = false;

function cpHex(ch) {{ return ch.codePointAt(0).toString(16).toUpperCase(); }}

function render() {{
  grid.innerHTML = '';
  let editedCount = 0;
  for (const [pua, orig] of entries) {{
    const cur = (pua in edits) ? edits[pua] : orig;
    const isEdited = (pua in edits) && edits[pua] !== orig;
    if (isEdited) editedCount++;
    if (onlyEdited && !isEdited) continue;
    const card = document.createElement('div');
    card.className = 'card' + (isEdited ? ' edited' : '');
    card.innerHTML = `
      <div class="cp">U+${{cpHex(pua)}}</div>
      <div class="pair">
        <span class="g-obf">${{pua}}</span>
        <span class="arrow">→</span>
        <input class="g-map" maxlength="2" value="${{cur.replace(/"/g,'&quot;')}}" data-pua="${{pua}}">
      </div>`;
    grid.appendChild(card);
  }}
  document.getElementById('nEdited').textContent = editedCount;
}}

grid.addEventListener('input', e => {{
  if (!e.target.classList.contains('g-map')) return;
  const pua = e.target.dataset.pua;
  const val = e.target.value;
  if (val === MAPPING[pua]) delete edits[pua];
  else edits[pua] = val;
  localStorage.setItem(LS_KEY, JSON.stringify(edits));
  const card = e.target.closest('.card');
  card.classList.toggle('edited', pua in edits);
  let n = 0; for (const k in edits) if (edits[k] !== MAPPING[k]) n++;
  document.getElementById('nEdited').textContent = n;
}});

document.getElementById('btnOnlyEdited').addEventListener('click', function() {{
  onlyEdited = !onlyEdited;
  this.textContent = onlyEdited ? '显示全部' : '只看已修改';
  render();
}});

function mergedJson() {{
  const out = {{}};
  for (const [pua, orig] of entries) out[pua] = (pua in edits) ? edits[pua] : orig;
  return JSON.stringify(out, null, 2);
}}

function toast(msg) {{
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2200);
}}

// 优先用 File System Access API 直接写回映射文件；不支持则降级为下载
async function saveToFile() {{
  const json = mergedJson();
  if (window.showSaveFilePicker) {{
    try {{
      const handle = await window.showSaveFilePicker({{
        suggestedName: 'font_mapping_library.json',
        types: [{{ description: 'JSON', accept: {{ 'application/json': ['.json'] }} }}]
      }});
      const w = await handle.createWritable();
      await w.write(json);
      await w.close();
      toast('已直接写入 font_mapping_library.json');
      return;
    }} catch (e) {{
      if (e && e.name === 'AbortError') return;  // 用户取消，不降级
      console.warn('showSaveFilePicker 失败，降级为下载', e);
    }}
  }}
  const blob = new Blob([json], {{type:'application/json'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'font_mapping_library.json';
  a.click();
  toast('浏览器不支持直写，已下载 font_mapping_library.json');
}}

document.getElementById('btnSave').addEventListener('click', saveToFile);

document.getElementById('btnReset').addEventListener('click', () => {{
  if (!confirm('确定清除全部手动修改？')) return;
  edits = {{}};
  localStorage.removeItem(LS_KEY);
  render();
}});

render();
</script>
</body>
</html>
"""

MIME = {"woff2": "woff2", "woff": "woff", "otf": "otf", "ttf": "ttf"}
FMT = {"woff2": "woff2", "woff": "woff", "otf": "opentype", "ttf": "truetype"}


def main():
    repo = find_repo_root()
    ap = argparse.ArgumentParser()
    # ⚠️ 默认必须用与映射表同源的 otf！首页 woff2 (dc027189e0ba4cd) 是另一套
    # 混淆方案（同码位字形 0/352 相同），用它渲染会显示"全错"的假象。
    ap.add_argument("--font", default=os.path.join(repo, "assets", "fonts", "old_599ab49090584e23.otf"))
    ap.add_argument("--out", default=os.path.join(repo, "tools", "font_mapping_review.html"))
    args = ap.parse_args()

    ext = os.path.splitext(args.font)[1].lower().lstrip(".")
    fmt = FMT.get(ext, "opentype")
    mime = MIME.get(ext, "otf")

    with open(os.path.join(HERE, "font_mapping_library.json"), encoding="utf-8") as f:
        mapping = json.load(f)
    with open(args.font, "rb") as f:
        font_b64 = base64.b64encode(f.read()).decode()

    html = TEMPLATE.format(
        font_b64=font_b64,
        fmt=fmt,
        mime=mime,
        font_name=os.path.basename(args.font),
        n=len(mapping),
        gen_time=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        mapping_json=json.dumps(mapping, ensure_ascii=False),
    )
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"OK -> {args.out}  (font={os.path.basename(args.font)}, {len(mapping)} entries)")


if __name__ == "__main__":
    main()
