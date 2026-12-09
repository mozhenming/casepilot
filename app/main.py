"""CasePilot v2 · FastAPI 入口

相对 v1 的变化：
- 全局异常处理：模型 500/超时/JSON 解析失败返回结构化错误，不再把 500 甩给前端
- 新增界面测试链路（生成 -> 执行 -> 报告）与探索式 Agent
- 自带可测的 demo API（含鉴权/参数校验/404 分支），演示不依赖外网
- 执行结果落库 + 单文件 HTML 报告
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from . import api_runner, codegen, config, exporter, generator, prompts, reports, store, ui_agent, ui_resolver, ui_runner
from .llm import LLMError

app = FastAPI(title="CasePilot v2", description="AI 测试用例平台：接口 + 界面 + 报告")
STATIC = config.ROOT / "static"
DEMO_USERS = {"demo": "demo123", "tester": "test123"}
PRODUCTS = [
    {"id": 1, "name": "机械键盘 K87", "price": 399, "stock": 100},
    {"id": 2, "name": "人体工学椅", "price": 1299, "stock": 3},
    {"id": 3, "name": "4K 显示器", "price": 1899, "stock": 0},
]
ORDERS: dict[str, dict] = {}
TOKENS: dict[str, str] = {}


# ------------------------------------------------------------------ 基础
@app.exception_handler(LLMError)
def _llm_err(_: Request, exc: LLMError):
    return JSONResponse(status_code=502, content={"error": {
        "message": str(exc), "kind": exc.kind, "detail": exc.detail[:300],
        "hint": "模型服务不稳定时会自动重试；仍失败可稍后再试或换模型"}})


@app.exception_handler(Exception)
def _any_err(_: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"error": {
        "message": f"{type(exc).__name__}: {exc}", "kind": "server_error"}})


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/demo/shop", response_class=HTMLResponse)
def demo_shop():
    return (STATIC / "demo" / "shop.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health():
    return {"ok": True, "model": generator.model_info(), "browser_channels": config.BROWSER_CHANNELS,
            "time": time.strftime("%Y-%m-%d %H:%M:%S")}


@app.get("/api/ping")
def ping(msg: str = "pong"):
    return {"echo": msg, "len": len(msg)}


# ------------------------------------------------------------------ 演示用被测接口
@app.post("/api/demo/login")
def demo_login(payload: dict):
    u, p = str(payload.get("username", "")), str(payload.get("password", ""))
    if not u or not p:
        raise HTTPException(400, "用户名和密码均为必填")
    if DEMO_USERS.get(u) != p:
        raise HTTPException(401, "用户名或密码错误")
    token = uuid.uuid4().hex
    TOKENS[token] = u
    return {"code": 0, "data": {"token": token, "username": u}}


@app.get("/api/demo/products")
def demo_products(q: str = "", page: int = 1, size: int = 10):
    if size < 1 or size > 50:
        raise HTTPException(400, "size 必须在 1-50 之间")
    items = [p for p in PRODUCTS if not q or q.lower() in p["name"].lower()]
    start = (max(page, 1) - 1) * size
    return {"total": len(items), "page": page, "items": items[start:start + size]}


@app.post("/api/demo/orders")
def demo_create_order(payload: dict, request: Request):
    auth = request.headers.get("authorization", "")
    token = auth.replace("Bearer ", "").strip()
    if not token or token not in TOKENS:
        raise HTTPException(401, "未登录或 token 无效")
    pid = payload.get("product_id")
    qty = payload.get("qty")
    if not isinstance(pid, int) or not isinstance(qty, int):
        raise HTTPException(400, "product_id 与 qty 必须为整数")
    if qty < 1 or qty > 99:
        raise HTTPException(400, "qty 必须在 1-99 之间")
    prod = next((p for p in PRODUCTS if p["id"] == pid), None)
    if not prod:
        raise HTTPException(404, "商品不存在")
    if prod["stock"] < qty:
        raise HTTPException(409, "库存不足")
    oid = uuid.uuid4().hex[:8]
    ORDERS[oid] = {"order_id": oid, "product": prod["name"], "qty": qty,
                   "amount": prod["price"] * qty, "user": TOKENS[token]}
    return {"code": 0, "data": ORDERS[oid]}


@app.get("/api/demo/orders/{oid}")
def demo_get_order(oid: str):
    if oid not in ORDERS:
        raise HTTPException(404, "订单不存在")
    return {"code": 0, "data": ORDERS[oid]}


# ------------------------------------------------------------------ 生成
@app.post("/api/generate")
def api_generate(payload: dict):
    kind = (payload.get("kind") or "api").lower()
    count = int(payload.get("count") or (6 if kind == "ui" else 8))
    count = max(2, min(count, 20))
    if kind == "ui":
        url = str(payload.get("target") or payload.get("url") or "").strip()
        if not url:
            raise HTTPException(400, "请填写被测页面地址")
        snapshot = payload.get("snapshot")
        page_text = payload.get("page_text", "")
        if not snapshot:
            try:
                snapshot, page_text = _scan(url)
            except Exception:
                snapshot, page_text = [], ""
        return generator.generate_ui(url, payload.get("intent", ""), count,
                                     payload.get("constraints", ""), snapshot, payload.get("refs", ""),
                                     test_data=payload.get("test_data", ""), page_text=page_text)
    target = str(payload.get("target") or payload.get("api_info") or "").strip()
    if not target:
        raise HTTPException(400, "请填写接口信息（URL/cURL/文本描述）")
    extend = payload.get("extend_text", "")
    return generator.generate_api(target, payload.get("intent", ""), count,
                                  payload.get("constraints", ""), payload.get("refs", ""), extend,
                                  test_data=payload.get("test_data", ""))


@app.post("/api/upload_refs")
async def upload_refs(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > 512 * 1024:
        raise HTTPException(413, "参考资料请控制在 512KB 以内")
    text = raw.decode("utf-8", "ignore")
    return {"filename": file.filename, "text": text[:12000], "chars": len(text)}


# ------------------------------------------------------------------ 执行
@app.post("/api/run")
def api_run(payload: dict):
    kind = (payload.get("kind") or "api").lower()
    cases = payload.get("cases") or []
    if not cases:
        raise HTTPException(400, "没有可执行的用例")
    env = dict(payload.get("env") or {})
    target = str(payload.get("target") or env.get("base_url") or "")
    if kind == "ui":
        base = str(payload.get("base_url") or target or "")
        if not base.startswith("http"):
            base = "http://127.0.0.1:8600" + ("" if base.startswith("/") else "/") + base
        run = ui_runner.run_suite(cases, base)
        run["run_id"] = run.get("run_id") or uuid.uuid4().hex[:8]
    else:
        env.setdefault("base_url", target or config.DEFAULT_ENV["base_url"])
        run = api_runner.run_suite(cases, env)
        run["run_id"] = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        run["base_url"] = env["base_url"]
    name, path = reports.save(run, payload.get("title") or "")
    meta = {"categories": {}, "priorities": {}}
    for c in cases:
        meta["categories"][c.get("category", "")] = meta["categories"].get(c.get("category", ""), 0) + 1
        meta["priorities"][c.get("priority", "")] = meta["priorities"].get(c.get("priority", ""), 0) + 1
    store.save_run(kind, target, run, name, meta)
    return {"run": run, "report": name, "report_url": f"/reports/{name}"}


@app.get("/shots/{run_id}/{name}")
def get_shot(run_id: str, name: str):
    path = (config.SHOT_DIR / run_id / name).resolve()
    if not str(path).startswith(str(config.SHOT_DIR.resolve())) or not path.exists():
        raise HTTPException(404, "截图不存在")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/reports/{name}")
def get_report(name: str):
    path = (config.REPORT_DIR / name).resolve()
    if not str(path).startswith(str(config.REPORT_DIR.resolve())) or not path.exists():
        raise HTTPException(404, "报告不存在")
    return FileResponse(path, media_type="text/html")


# ------------------------------------------------------------------ 界面扫描 / Agent
def _scan(url: str) -> tuple[list[dict], str]:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = ui_runner.launch(p)
        ctx = b.new_context(viewport=config.VIEWPORT, locale="zh-CN")
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(600)
            return ui_resolver.snapshot(page), ui_resolver.page_text(page)
        finally:
            try:
                ctx.close(); b.close()
            except Exception:
                pass


@app.post("/api/ui/scan")
def api_scan(payload: dict):
    url = str(payload.get("url") or "").strip()
    if not url:
        raise HTTPException(400, "请填写页面地址")
    if url.startswith("/"):
        url = "http://127.0.0.1:8600" + url
    try:
        snap, text = _scan(url)
    except Exception as e:
        raise HTTPException(502, f"页面打开失败：{e}")
    return {"url": url, "elements": snap, "count": len(snap), "page_text": text[:1500]}


@app.post("/api/ui/agent")
def api_agent(payload: dict):
    goal = str(payload.get("goal") or "").strip()
    url = str(payload.get("url") or "").strip()
    if not goal or not url:
        raise HTTPException(400, "需要页面地址与测试目标")
    if url.startswith("/"):
        url = "http://127.0.0.1:8600" + url
    steps = max(3, min(int(payload.get("max_steps") or 8), 12))
    run = ui_agent.run_goal(url, goal, steps)
    name, _ = reports.save({"kind": "ui", "total": 1, "passed": 1 if run.get("passed") else 0,
                            "pass_rate": 100.0 if run.get("passed") else 0.0,
                            "duration_ms": run.get("duration_ms", 0), "run_id": run.get("run_id"),
                            "base_url": url, "results": [{
                                "case": {"id": "AGENT", "title": goal, "priority": "P1", "design_method": "探索式"},
                                "passed": bool(run.get("passed")),
                                "timeline": [{"i": t["step"], "action": t["action"], "target": t.get("target", ""),
                                              "value": t.get("value", ""), "ok": t.get("ok"), "note": t.get("note", ""),
                                              "shot": t.get("shot", ""), "ms": t.get("ms", 0)} for t in run.get("trace", [])],
                                "duration_ms": run.get("duration_ms", 0), "error": "" if run.get("passed") else run.get("summary", ""),
                                "attribution": {"label": "通过" if run.get("passed") else "待确认", "confidence": 0.6,
                                                "reason": run.get("summary", "")}}]}, "Agent 探索报告")
    run["report_url"] = f"/reports/{name}"
    return run


# ------------------------------------------------------------------ 导出 / 历史
@app.post("/api/export")
def api_export(payload: dict):
    cases = payload.get("cases") or []
    if not cases:
        raise HTTPException(400, "没有可导出的用例")
    fmt = (payload.get("format") or "xlsx").lower()
    title = payload.get("title") or "CasePilot 测试用例"
    if fmt == "xlsx":
        data = exporter.to_xlsx(cases, title)
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="casepilot-{int(time.time())}.xlsx"'})
    if fmt == "md":
        return Response(exporter.to_markdown(cases, title), media_type="text/markdown; charset=utf-8")
    if fmt == "pytest":
        return Response(codegen.to_pytest(cases), media_type="text/x-python; charset=utf-8")
    if fmt == "playwright":
        base = payload.get("base_url") or config.DEFAULT_ENV["base_url"]
        return Response(codegen.to_playwright(cases, base), media_type="text/x-python; charset=utf-8")
    raise HTTPException(400, f"不支持的导出格式：{fmt}")


@app.get("/api/runs")
def api_runs(kind: str | None = None, limit: int = 20):
    return store.list_runs(kind, limit)


@app.get("/api/stats")
def api_stats(kind: str | None = None):
    return store.stats(kind)


@app.post("/api/feedback")
def api_feedback(payload: dict):
    store.add_feedback(payload.get("kind", "api"), payload.get("content", ""))
    return {"ok": True, "profile": store.style_profile(payload.get("kind", "api"))}


@app.get("/api/style")
def api_style(kind: str = "api"):
    hint = store.style_hint(8)
    return {"profile": store.style_profile(kind),
            "sample_mix": {"normal": hint["normal"], "legacy": hint["legacy"]}}


@app.get("/api/history")
def api_history(limit: int = 50, legacy: str = "all"):
    """用例资产列表：历史续写的数据源（v1 迁移进来的老用例 legacy=1）。"""
    flag = None if legacy in ("all", "", None) else legacy in ("1", "true", "True")
    return {"cases": store.list_cases(max(1, min(limit, 200)), flag),
            "total": store.count_cases(flag)}


