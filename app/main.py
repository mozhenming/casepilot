# CasePilot · AI 接口测试工具 — FastAPI 入口
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.responses import StreamingResponse, HTMLResponse, JSONResponse
from pathlib import Path
from . import generator, runner, checker, exporter, db

app = FastAPI(title="CasePilot", description="AI 接口测试工具：生成用例→执行→报告")


@app.get("/", response_class=HTMLResponse)
def index():
    return (Path(__file__).parent.parent / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/api/ping")
def ping(msg: str = "pong"):
    """自带 demo 接口（演示/自测不依赖外网）：GET /api/ping?msg=hi"""
    return {"echo": msg, "len": len(msg)}


@app.post("/api/generate")
def api_generate(payload: dict):
    """核心：AI 生成用例（含设计思路）。payload: {api_info, refs?, extend_ids?, case_count?}"""
    api_info = payload.get("api_info", "").strip()
    if not api_info:
        return JSONResponse({"error": "缺少接口信息"}, 400)
    refs = payload.get("refs", "")
    style = db.style_hint()  # 亮点③ 风格学习（有历史就注入）
    if payload.get("extend_ids"):  # 亮点② 续写上下文
        refs += "\n\n已有用例（接着编写，不要重复）：\n" + db.extend_from(payload["extend_ids"], api_info)
    data = generator.generate(api_info, refs=refs, style_hint=style,
                              case_count=payload.get("case_count", 8))
    db.save_cases(api_info, data.get("cases", []))  # 存历史
    return data


@app.post("/api/run")
def api_run(payload: dict):
    """核心：批量执行 + 报告。payload: {cases, base_url?}"""
    return runner.run_suite(payload.get("cases", []), payload.get("base_url", ""))


@app.post("/api/check")
def api_check(payload: dict):
    """亮点⑥：用例自检（覆盖率+补漏建议）"""
    return checker.check_suite(payload.get("cases", []))


@app.get("/api/history")
def api_history(limit: int = 30):
    """亮点②：历史用例列表"""
    return db.list_cases(limit)


@app.post("/api/export")
def api_export(payload: dict):
    """亮点①：Excel 导出"""
    data = exporter.to_xlsx(payload.get("cases", []), payload.get("api_info", ""))
    return StreamingResponse(iter([data]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": "attachment; filename=casepilot_cases.xlsx"})


@app.post("/api/upload_refs")
def api_upload_refs(file: UploadFile = File(...)):
    """亮点④：参考资料上传（txt/md，返回文本供生成时引用）"""
    text = file.file.read().decode("utf-8", "ignore")
    return {"filename": file.filename, "text": text[:8000]}
