"""CasePilot v2 · FastAPI 入口

相对 v1 的变化：
- 全局异常处理：模型 500/超时/JSON 解析失败返回结构化错误，不再把 500 甩给前端
- 新增界面测试链路（生成 -> 执行 -> 报告）与探索式 Agent
- 自带可测的 demo API（含鉴权/参数校验/404 分支），演示不依赖外网
- 执行结果落库 + 单文件 HTML 报告
"""
from __future__ import annotations

import io
import json
import re
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import (api_runner, browser_agent, codegen, config, errors, exporter, generator, prompts,
               reports, safety, store, traffic, ui_agent, ui_resolver, ui_runner, vision)
from .errors import AppError
from .llm import LLMError
from .safety import SafetyError

app = FastAPI(title="CasePilot", description="AI 测试用例平台：接口 + 界面 + 报告")
errors.install(app)
STATIC = config.ROOT / "static"
DEMO_USERS = {"demo": "demo123", "tester": "test123"}
PRODUCTS = [
    {"id": 1, "name": "机械键盘 K87", "price": 399, "stock": 100},
    {"id": 2, "name": "人体工学椅", "price": 1299, "stock": 3},
    {"id": 3, "name": "4K 显示器", "price": 1899, "stock": 0},
]
ORDERS: dict[str, dict] = {}
TOKENS: dict[str, str] = {}

# 路径段白名单（防 ../ 穿越）与执行并发闸门（本机工具，2 条并发足够）
_SAFE_SEG = re.compile(r"^[A-Za-z0-9._-]{1,140}$")
_RUN_SLOTS = threading.BoundedSemaphore(2)


# ------------------------------------------------------------------ 基础
@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/demo/shop", response_class=HTMLResponse)
def demo_shop():
    return (STATIC / "demo" / "shop.html").read_text(encoding="utf-8")


# 静态资源：tokens.css / app.css / icons.js / demo 素材
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


@app.get("/api/health")
def health():
    return {"ok": True, "model": generator.model_info(), "browser_channels": config.BROWSER_CHANNELS,
            "time": time.strftime("%Y-%m-%d %H:%M:%S")}


@app.get("/api/ping")
def ping(msg: str = "pong"):
    return {"echo": msg, "len": len(msg)}


@app.get("/api/settings")
def api_settings():
    """模型与密钥设置（只回脱敏值，绝不回明文密钥）。"""
    return {"ok": True, "base_url": config.BASE_URL, "model": config.MODEL,
            "temperature": config.TEMPERATURE,
            "key_set": bool(config.API_KEY), "key_mask": config.mask_key()}


@app.post("/api/settings")
def api_settings_save(payload: dict):
    """保存 LLM 配置：热更新即时生效 + 持久化 .env.local（不进 git）。key 留空表示不改。"""
    base_url = str(payload.get("base_url") or "").strip()
    model = str(payload.get("model") or "").strip()
    api_key = str(payload.get("api_key") or "").strip()
    temp = payload.get("temperature")
    if base_url and not base_url.startswith(("http://", "https://")):
        raise AppError("BAD_PARAM", "模型网关地址必须是 http(s) 开头",
                       hint="例如 https://api.xiaomimimo.com/v1")
    if len(model) > 100:
        raise AppError("BAD_PARAM", "模型名过长", hint="一般不超过 100 字符")
    if temp not in (None, ""):
        try:
            temp = float(temp)
        except (TypeError, ValueError):
            raise AppError("BAD_PARAM", "温度必须是数字", hint="0-2 之间，常用 0.2")
        if not 0 <= temp <= 2:
            raise AppError("BAD_PARAM", "温度超出范围", hint="0-2 之间，常用 0.2")
    st = config.update_llm(base_url=base_url or None, model=model or None,
                           api_key=api_key or None,
                           temperature=temp if temp not in (None, "") else None)
    return {"ok": True, **st, "key_set": bool(config.API_KEY)}


@app.post("/api/settings/test")
def api_settings_test(payload: dict):
    """用表单里的配置试连一次模型（不落盘），返回人话结果。"""
    import httpx as _httpx
    base_url = (str(payload.get("base_url") or "").strip() or config.BASE_URL).rstrip("/")
    model = str(payload.get("model") or "").strip() or config.MODEL
    api_key = str(payload.get("api_key") or "").strip() or config.API_KEY
    temp = payload.get("temperature")
    temp = float(temp) if temp not in (None, "") else config.TEMPERATURE
    if not api_key:
        return {"ok": False, "message": "还没填 API Key", "hint": "填好密钥再测试连接"}
    if not base_url.startswith(("http://", "https://")):
        return {"ok": False, "message": "模型网关地址必须是 http(s) 开头",
                "hint": "例如 https://api.xiaomimimo.com/v1"}
    t0 = time.time()
    try:
        r = _httpx.post(f"{base_url}/chat/completions",
                        json={"model": model, "messages": [{"role": "user", "content": "ping"}],
                              "max_tokens": 4, "temperature": temp},
                        headers={"Authorization": "Bearer " + api_key,
                                 "Content-Type": "application/json"},
                        timeout=20, trust_env=False)
    except _httpx.TimeoutException:
        return {"ok": False, "message": "连接超时（20 秒）", "hint": "检查网关地址与网络"}
    except Exception as e:
        return {"ok": False, "message": f"连不上网关（{type(e).__name__}）",
                "hint": "检查地址是否写对、网络是否可达"}
    if r.status_code == 200:
        return {"ok": True, "elapsed_ms": int((time.time() - t0) * 1000),
                "message": f"连接成功，模型 {model} 可用"}
    try:
        detail = (r.json().get("error") or {}).get("message", "")[:120]
    except Exception:
        detail = r.text[:120]
    msg = {401: "密钥无效或已过期", 403: "没有权限（可能额度用尽）",
           404: "网关地址或模型名不对"}.get(r.status_code, f"上游返回 {r.status_code}")
    return {"ok": False, "message": msg, "hint": detail or "对照提示检查密钥 / 模型名 / 网关地址"}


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
    if kind not in ("api", "ui"):
        raise AppError("BAD_PARAM", f"不支持的执行类型：{kind}", hint="kind 只能是 api 或 ui")
    cases = payload.get("cases") or []
    if not isinstance(cases, list) or not cases:
        raise AppError("BAD_PARAM", "没有可执行的用例", hint="先生成或用例粘贴用例再执行")
    if len(cases) > 200:
        raise AppError("BAD_PARAM", f"一次最多执行 200 条（收到 {len(cases)} 条）", hint="分批执行")
    if not all(isinstance(c, dict) for c in cases):
        raise AppError("BAD_PARAM", "用例必须是对象数组", hint="检查前端提交结构")
    if not _RUN_SLOTS.acquire(blocking=False):
        raise AppError("RUN_BUSY", "已有执行任务在跑", status=429, hint="等当前任务结束再点执行（并发上限 2）")
    try:
        env = dict(payload.get("env") or {})
        if kind == "ui":
            target = str(payload.get("base_url") or payload.get("target") or env.get("base_url") or "")
            base = target
            if not base.startswith("http"):
                base = "http://127.0.0.1:8600" + ("" if base.startswith("/") else "/") + base
            run = ui_runner.run_suite(cases, base)
            run["run_id"] = run.get("run_id") or uuid.uuid4().hex[:8]
        else:
            env.setdefault("base_url", str(payload.get("base_url") or payload.get("target") or
                                           config.DEFAULT_ENV["base_url"]))
            target = str(payload.get("target") or env["base_url"])
            run = api_runner.run_suite(cases, env)
            run["run_id"] = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
            run["base_url"] = env["base_url"]
        name, path = reports.save(run, payload.get("title") or "")
        meta = {"categories": {}, "priorities": {}}
        for c in cases:
            meta["categories"][c.get("category", "")] = meta["categories"].get(c.get("category", ""), 0) + 1
            meta["priorities"][c.get("priority", "")] = meta["priorities"].get(c.get("priority", ""), 0) + 1
        store.save_run(kind, target, run, name, meta)
    finally:
        _RUN_SLOTS.release()
    return {"ok": True, "run": run, "report": name, "report_url": f"/reports/{name}"}


@app.get("/shots/{run_id}/{name}")
def get_shot(run_id: str, name: str):
    if not _SAFE_SEG.match(run_id) or not _SAFE_SEG.match(name):
        raise AppError("BAD_PATH", "截图路径不合法", status=404)
    path = (config.SHOT_DIR / run_id / name).resolve()
    if not str(path).startswith(str(config.SHOT_DIR.resolve())) or not path.exists():
        raise AppError("NOT_FOUND", "截图不存在", status=404)
    return FileResponse(path, media_type="image/jpeg")


@app.get("/reports/{name}")
def get_report(name: str):
    if not _SAFE_SEG.match(name):
        raise AppError("BAD_PATH", "报告路径不合法", status=404)
    path = (config.REPORT_DIR / name).resolve()
    if not str(path).startswith(str(config.REPORT_DIR.resolve())) or not path.exists():
        raise AppError("NOT_FOUND", "报告不存在", status=404)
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


# ------------------------------------------------------------------ 浏览器代理（会话式）
def _sess(sid: str):
    s = browser_agent.get(sid)
    if not s:
        raise AppError("SESSION_NOT_FOUND", "会话不存在或已过期", status=404, hint="重新开始一次代理")
    return s


@app.post("/api/agent/start")
def api_agent_start(payload: dict):
    url = str(payload.get("url") or "").strip()
    if not url:
        raise AppError("BAD_PARAM", "需要页面地址", hint="例如 /demo/shop 或 http://127.0.0.1:8600/demo/shop")
    # 先把协议拦掉（file:/javascript:/data:/盘符），别让后面的参数校验把安全错误盖住
    if "://" in url or re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:", url):
        try:
            safety.check_scheme(url)
        except SafetyError as e:
            raise AppError(e.code, e.message, hint=e.hint, status=403)
    mode = (payload.get("mode") or "goal").lower()
    if mode not in ("goal", "record"):
        raise AppError("BAD_PARAM", f"不支持的模式：{mode}", hint="mode 只能是 goal 或 record")
    if mode == "goal" and not str(payload.get("goal") or "").strip():
        raise AppError("BAD_PARAM", "目标驱动模式需要一句测试目标", hint="例如：用 demo/demo123 登录并确认出现欢迎语")
    try:
        out = browser_agent.start(
            url=url, goal=str(payload.get("goal") or ""), mode=mode,
            readonly=payload.get("readonly"), allow_external=bool(payload.get("allow_external")),
            max_steps=int(payload.get("max_steps") or 12),
            max_seconds=int(payload.get("max_seconds") or 180),
            max_tokens=int(payload.get("max_tokens") or 60000))
    except SafetyError as e:
        raise AppError(e.code, e.message, hint=e.hint, status=403)
    except Exception as e:
        raise AppError("AGENT_START_FAILED", f"启动失败：{type(e).__name__}", status=500, detail=str(e)[:200])
    store.add_feedback("agent", f"start {mode} {url}")  # 只做轻量审计痕迹
    return {"ok": True, **out}


@app.get("/api/agent/stream")
def api_agent_stream(session_id: str, start: int = 0):
    s = _sess(session_id)
    return StreamingResponse(browser_agent.stream_events(s.id, start), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/agent/session/{session_id}")
def api_agent_state(session_id: str):
    s = browser_agent.SESSIONS.get(session_id)
    if s:
        return s.snapshot_state()
    archived = store.agent_session(session_id)
    if archived:
        return archived
    raise AppError("SESSION_NOT_FOUND", f"会话 {session_id} 不存在", status=404,
                   hint="会话可能已过期；GET /api/agent/sessions 看历史")


@app.get("/api/agent/sessions")
def api_agent_sessions():
    return {"sessions": browser_agent.list_sessions(), "vision": vision.status()}


@app.post("/api/agent/pause")
def api_agent_pause(payload: dict):
    s = _sess(str(payload.get("session_id") or ""))  # 统一走 404 SESSION_NOT_FOUND，别漏成 500
    return browser_agent.pause(s.id)


@app.post("/api/agent/resume")
def api_agent_resume(payload: dict):
    s = _sess(str(payload.get("session_id") or ""))
    return browser_agent.resume(s.id)


@app.post("/api/agent/stop")
def api_agent_stop(payload: dict):
    s = _sess(str(payload.get("session_id") or ""))
    return browser_agent.stop(s.id, force=bool(payload.get("force")))


@app.post("/api/agent/export_script")
def api_agent_export(payload: dict):
    s = _sess(str(payload.get("session_id") or ""))
    code = browser_agent.export_script(s.id)
    return Response(content=code, media_type="text/x-python",
                    headers={"Content-Disposition": f'attachment; filename="agent-{s.id}.py"'})


@app.post("/api/agent/scrape")
def api_agent_scrape(payload: dict):
    s = _sess(str(payload.get("session_id") or ""))
    spec = str(payload.get("spec") or "").strip()
    if not spec:
        raise AppError("BAD_PARAM", "要说明抽什么数据", hint="例如：抽取商品名、价格、库存")
    try:
        out = browser_agent.scrape(s.id, spec, int(payload.get("limit") or 20))
    except LLMError:
        raise
    except Exception as e:
        raise AppError("SCRAPE_FAILED", f"抽取失败：{type(e).__name__}", status=502, detail=str(e)[:200])
    if payload.get("xlsx"):
        data = browser_agent.rows_to_xlsx(out["columns"], out["rows"])
        return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="scrape.xlsx"'})
    return {"ok": True, **out}


@app.post("/api/agent/run_test")
def api_agent_run_test(payload: dict):
    s = _sess(str(payload.get("session_id") or ""))
    cases = payload.get("cases") or []
    if not isinstance(cases, list) or not cases:
        raise AppError("BAD_PARAM", "没有可执行的用例", hint="先在该页面生成界面用例再跑")
    run = ui_runner.run_suite(cases, s.url)
    run["run_id"] = run.get("run_id") or uuid.uuid4().hex[:8]
    name, _ = reports.save(run, payload.get("title") or f"会话 {s.id} 用例执行")
    store.save_run("ui", s.url, run, name, {"source": "agent", "session": s.id})
    return {"ok": True, "run": run, "report": name, "report_url": f"/reports/{name}"}


# ------------------------------------------------------------------ 流量转用例
@app.post("/api/import_traffic")
async def api_import_traffic(request: Request):
    """HAR 文件上传或 JSON 列表（{entries:[...]} / [...]）→ 固化断言后的用例。"""
    ct = (request.headers.get("content-type") or "").lower()
    if "multipart" in ct:
        form = await request.form()
        f = form.get("file")
        raw = await f.read() if f is not None else b""
    else:
        raw = await request.body()
    if not raw:
        raise AppError("BAD_PARAM", "没有收到流量数据", hint="上传浏览器导出的 HAR，或 POST 一个请求列表")
    try:
        text = raw.decode("utf-8", "ignore").strip()
    except Exception:
        raise AppError("BAD_PARAM", "文件编码无法识别", hint="请导出 UTF-8 的 HAR")
    if not text.startswith(("{", "[")):
        print(f"[traffic] 收到 {len(raw)} 字节，开头={text[:60]!r}", flush=True)
    try:
        data = json.loads(text)
    except Exception as e:
        print(f"[traffic] JSON 解析失败：{e}；len={len(text)} 开头={text[:80]!r}", flush=True)
        raise AppError("BAD_PARAM", "不是合法 JSON", hint="HAR 就是 Network 面板导出的 .har 文件")
    if isinstance(data, dict) and ("log" in data or "entries" in data):
        out = traffic.from_har(data)
    elif isinstance(data, list):
        out = traffic.from_list(data)
    elif isinstance(data, dict) and isinstance(data.get("requests"), list):
        out = traffic.from_list(data["requests"])
    else:
        raise AppError("BAD_PARAM", "识别不了这个结构", hint="支持 HAR，或 [{method,url,status,headers,body}]")
    if not out["cases"]:
        raise AppError("NO_CASES", "没有解析出可用请求", hint="可能都是静态资源；换个接口抓一次")
    levels = {"L1": 0, "L2": 0, "L3": 0, "L4": 0, "L5": 0}
    deep = 0
    for c in out["cases"]:
        top = 0
        for a in c.get("assertions") or []:
            lv = int(a.get("level") or api_runner.infer_level(a) or 1)
            levels[f"L{lv}"] = levels.get(f"L{lv}", 0) + 1
            top = max(top, lv)
        if top >= 4:
            deep += 1
    return {"ok": True, **out, "levels": levels, "deep_cases": deep}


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


@app.get("/api/regression")
def api_regression():
    """最近一次回归记录（scripts/run_all.py 写 runs/last_regression.json）。"""
    f = config.ROOT / "runs" / "last_regression.json"
    if not f.exists():
        return {"ok": True, "record": None, "hint": "还没跑过：python scripts/run_all.py"}
    try:
        return {"ok": True, "record": json.loads(f.read_text(encoding="utf-8"))}
    except Exception as e:
        raise AppError("REGRESSION_BAD", "回归记录读不出来", status=500, detail=str(e)[:160])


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


