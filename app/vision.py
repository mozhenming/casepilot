"""视觉适配层：能插图就用视觉模型描述页面，插不了就退化成 DOM 文本快照。

硬要求：调用方只认 `describe()` / `available()`，换模型只改配置不改调用方。
降级时必须让日志显式写出「视觉降级」，不许假装自己看过图。
"""
from __future__ import annotations

import base64
import json
import os
import pathlib

import httpx

from . import config

VISION_MODEL = os.getenv("CP_VISION_MODEL", config.MODEL)
ENABLED = os.getenv("CP_VISION", "auto")  # auto | on | off

_state: dict[str, object] = {"probed": False, "ok": False, "why": ""}


def available() -> bool:
    return bool(_state["ok"])


def status() -> dict:
    return {"available": bool(_state["ok"]), "model": VISION_MODEL,
            "probed": bool(_state["probed"]), "reason": _state["why"],
            "mode": "vision" if _state["ok"] else "dom-fallback"}


def _post(messages: list, max_tokens: int = 200) -> str:
    with httpx.Client(trust_env=False, timeout=30) as c:
        r = c.post(f"{config.BASE_URL}/chat/completions",
                   headers={"Authorization": f"Bearer {config.API_KEY}", "Content-Type": "application/json"},
                   json={"model": VISION_MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": 0})
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code}: {r.text[:160]}")
    data = r.json()
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    return (msg.get("content") or "").strip()


def probe(sample_png: bytes | None = None) -> dict:
    """探针：传一张小图问「图里有什么」，能正常回话就算支持视觉。"""
    if ENABLED == "off":
        _state.update(probed=True, ok=False, why="配置关闭（CP_VISION=off）")
        return status()
    if not config.API_KEY:
        _state.update(probed=True, ok=False, why="没有模型密钥")
        return status()
    img = sample_png or _tiny_png()
    b64 = base64.b64encode(img).decode()
    try:
        txt = _post([{"role": "user", "content": [
            {"type": "text", "text": "这张图里有什么？一句话回答。"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ]}], max_tokens=60)
        ok = bool(txt) and "error" not in txt.lower()[:40]
        _state.update(probed=True, ok=ok, why="" if ok else f"模型未按图片回答：{txt[:80]}")
    except Exception as e:
        _state.update(probed=True, ok=False, why=f"探针失败：{str(e)[:120]}")
    return status()


def _tiny_png() -> bytes:
    """1x1 红点 PNG（不依赖 PIL）。"""
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def describe(screenshot_path: str | pathlib.Path) -> str:
    """返回页面视觉描述；不可用时返回空串，由调用方走 DOM 快照。"""
    if not _state["probed"]:
        probe()
    if not _state["ok"]:
        return ""
    try:
        raw = pathlib.Path(screenshot_path).read_bytes()
        b64 = base64.b64encode(raw).decode()
        return _post([{"role": "user", "content": [
            {"type": "text", "text": "这是网页截图。用不超过 80 字描述：当前在哪个页面、最显眼的可交互元素、有没有报错或弹层。"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ]}], max_tokens=160)
    except Exception:
        return ""


def context_for_agent(page, shot_path: str = "") -> dict:
    """给 Agent 的一步上下文：优先视觉描述，其次 DOM 文本。"""
    via = "dom"
    vision = describe(shot_path) if shot_path else ""
    if vision:
        via = "vision"
    try:
        dom = page.locator("body").inner_text(timeout=3000)[:1200]
    except Exception:
        dom = ""
    return {"vision": vision, "dom": dom, "via": via}


def meta() -> dict:
    return {"vision": status()}
