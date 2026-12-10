"""solver：把数据集里的一道题跑成「一次生成」，只负责调用，不判分。"""
from __future__ import annotations

import time

import httpx

DEFAULT_BASE = "http://127.0.0.1:8600"


def solve(api_info: str, *, base: str = DEFAULT_BASE, count: int = 8, timeout: float = 300) -> dict:
    t0 = time.time()
    try:
        r = httpx.post(f"{base}/api/generate",
                       json={"kind": "api", "target": api_info, "count": count},
                       timeout=timeout, trust_env=False)  # trust_env=False：绕开 socks5:// 代理环境变量（同 llm.py 的坑）
        elapsed = int((time.time() - t0) * 1000)
        if r.status_code != 200:
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            return {"ok": False, "status": r.status_code, "elapsed_ms": elapsed,
                    "error": body.get("code") or f"HTTP {r.status_code}", "message": body.get("message", "")}
        data = r.json()
        return {"ok": True, "status": 200, "elapsed_ms": elapsed, "data": data,
                "cases": data.get("cases") or [], "notes": data.get("design_notes") or "",
                "meta": data.get("meta") or {}}
    except Exception as e:  # 网络/超时
        return {"ok": False, "status": 0, "elapsed_ms": int((time.time() - t0) * 1000),
                "error": type(e).__name__, "message": str(e)[:200]}
