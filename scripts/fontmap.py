# -*- coding: utf-8 -*-
"""番茄小说 PUA 字体反爬解码。

library 接口返回的文本字段（书名/作者/简介/阅读量/字数）中大量字符被替换为
Unicode 私有区（U+E3E8-U+E55F 附近，共 362 个）码位。`font_mapping_library.json`
（来源：Logan66666/noval-ranks-mcp-server 项目 OCR 结果，已实测验证正确）
提供 PUA 字符 -> 真实字符 的映射。

用法:
    from fontmap import decode_text
    real = decode_text(raw)  # 非 PUA 字符原样保留
"""
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_MAPPING = None


def get_mapping():
    """加载 PUA->真实字符映射（惰性、缓存）。"""
    global _MAPPING
    if _MAPPING is None:
        path = os.path.join(_HERE, "font_mapping_library.json")
        with open(path, encoding="utf-8") as f:
            _MAPPING = json.load(f)
    return _MAPPING


def decode_text(s, missing=None, mapping=None):
    """把字符串中的 PUA 混淆字符替换为真实字符；未知字符原样保留。

    missing:  可选 set。若传入，会把映射表未收录的 PUA 字符（U+E000–U+F8FF）加入其中，
              供调用方触发人工校验流程。
    mapping:  可选 dict。指定使用的 PUA→真字映射；缺省用库内默认映射（library 字体）。
    """
    if not s:
        return s
    m = mapping if mapping is not None else get_mapping()
    out = []
    for ch in s:
        if 0xE000 <= ord(ch) <= 0xF8FF and ch not in m:
            if missing is not None:
                missing.add(ch)
            out.append(ch)  # 未知 PUA 字符原样保留（显示为方框）
        else:
            out.append(m.get(ch, ch))
    return "".join(out)


def find_missing(s, mapping=None):
    """返回字符串中映射表未收录的 PUA 字符集合（不解码，仅用于缺口检测）。
    mapping: 可选 dict，缺省用库内默认映射。"""
    if not s:
        return set()
    m = mapping if mapping is not None else get_mapping()
    return {ch for ch in s if 0xE000 <= ord(ch) <= 0xF8FF and ch not in m}


def regen_review_html():
    """重新生成字体映射校验页 tools/font_mapping_review.html（基于当前映射表 + 同源字体）。

    返回 HTML 绝对路径；生成脚本失败时仍返回目标路径，便于调用方提示用户手动生成。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.abspath(os.path.join(here, "..", "tools", "font_mapping_review.html"))
    try:
        subprocess.run(
            [sys.executable, os.path.join(here, "gen_fontmap_html.py")],
            check=True, capture_output=True, text=True,
        )
    except Exception as e:  # 生成失败不应阻断主流程
        print(f"[warn] 自动生成字体校验页失败: {e}", file=sys.stderr)
    return out


def load_mapping_file(path):
    """加载 PUA→真字映射 JSON（键为 PUA 字符本身，如 "\\ue4b0"）。"""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_search_mapping():
    """加载 search 接口专用字体映射 font_mapping_search.json（若存在）。
    返回 dict 或 None（尚未构建时）。search 与 library 用不同混淆字体，需各自一套映射。"""
    here = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(here, "font_mapping_search.json")
    if os.path.exists(p):
        try:
            return load_mapping_file(p)
        except Exception as e:
            print(f"[warn] 加载 search 映射失败: {e}", file=sys.stderr)
            return None
    return None


def pua_ratio(s):
    """返回字符串中 PUA 字符占比（0-1），用于检测映射是否失效/字体轮换。"""
    if not s:
        return 0.0
    n = sum(1 for ch in s if 0xE000 <= ord(ch) <= 0xF8FF)
    return n / len(s)
