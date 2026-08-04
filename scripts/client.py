"""fanqie 采集共享客户端。

- FanqieHttp: 轻量 JSON 接口客户端（榜单等无需浏览器的接口）
- browser_session(): Playwright 无头会话（搜索 / 书库渲染用）
"""
from __future__ import annotations

import json
import os
import random
import time
import urllib.parse
import urllib.request

BASE = "https://fanqienovel.com"

# 持久化会话文件：保存 cookie + localStorage（含滑块验证/登录态），供后续抓取复用，
# 避免每次都作为"全新匿名访客"触发站方风控滑块。含登录态，禁止提交到仓库。
HERE = os.path.dirname(os.path.abspath(__file__))
SESSION_PATH = os.path.join(HERE, ".session_state.json")


# 拟人化请求层：固定 UA / 固定间隔本身是最强的 bot 特征。
# 这里提供 UA 池轮换 + 间隔抖动 + 偶发长停顿，降低被路由级封禁的概率。
USER_AGENTS = [
    # Windows 桌面 Chrome（主流，占多数）
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
    # macOS 桌面 Chrome
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    # 安卓移动端（国内小说站移动流量占比高）
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 12; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36",
    # Edge（同内核，混入少量降低单一指纹）
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0",
]


def random_ua() -> str:
    """从 UA 池随机取一个，模拟不同浏览器/设备。"""
    return random.choice(USER_AGENTS)


def human_sleep(base: float, *, long_prob: float = 0.08,
                long_lo: float = 4.0, long_hi: float = 14.0) -> None:
    """拟人化停顿：在 base 基础上随机抖动（0.5x~1.9x），并按小概率插入一次长停顿。

    真人浏览会在中途偶尔停一会儿，固定间隔反而更像脚本。
    """
    t = base * random.uniform(0.5, 1.9)
    if random.random() < long_prob:
        t += random.uniform(long_lo, long_hi)
    time.sleep(t)


def has_session(path: str | None = None) -> bool:
    """是否存在已保存的持久化会话。"""
    return os.path.exists(path or SESSION_PATH)


def save_session(context, path: str | None = None) -> str:
    """把当前浏览器上下文的 cookie + localStorage 落盘到 storage_state 文件。"""
    p = path or SESSION_PATH
    context.storage_state(path=p)
    return p
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Origin": BASE,
    "Referer": BASE + "/",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


class FanqieHttp:
    """极简 JSON 客户端，带重试与限速。"""

    def __init__(self, base: str = BASE, timeout: int = 15, pause: float = 0.5):
        self.base = base
        self.timeout = timeout
        self.pause = pause

    def get_json(self, path: str, params: dict | None = None) -> dict:
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params, encoding="utf-8")
        time.sleep(self.pause)
        req = urllib.request.Request(url, headers=HEADERS)
        last = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read().decode("utf-8", "ignore"))
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"请求失败 {url}: {last}")


def browser_session(headless: bool = True, proxy: str | None = None, session_path: str | None = None,
                   user_agent: str | None = None):
    """返回 (playwright, browser, context)。调用方负责关闭。

    proxy: 可选代理地址，如 "http://host:port"、"http://user:pass@host:port"、
           "socks5://host:port"。传入后该 context 的所有请求走该代理（用于代理池轮换）。
    session_path: 持久化会话文件路径。存在时通过 storage_state 注入 cookie + localStorage，
                  复用此前手动滑块/登录后的验证态，避免重复触发风控。
                  传 None 或文件不存在 → 新建空白上下文。
    user_agent: 显式指定 UA（排障/确定性场景）。留 None 则从 USER_AGENTS 池随机取一个，
                模拟不同设备/浏览器，避免单一 UA 指纹。
    """
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=headless)
    context_kwargs = dict(
        user_agent=user_agent or random_ua(),
        locale="zh-CN",
        viewport={"width": 1280, "height": 1600},
    )
    if proxy:
        context_kwargs["proxy"] = {"server": proxy}
    if session_path and os.path.exists(session_path):
        context_kwargs["storage_state"] = session_path
    context = browser.new_context(**context_kwargs)
    return pw, browser, context
