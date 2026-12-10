"""统一错误封装：所有对外错误都走一个信封，前端只需要认 code。

信封形状：
    {"ok": false, "code": "LLM_UNAVAILABLE", "message": "人话",
     "hint": "下一步该干什么", "trace_id": "…", "detail": "调试用，可为空"}

约定：
- 4xx 是调用方问题（参数/路径），5xx 是服务或上游问题；
- 永不把裸堆栈返回给前端；trace_id 同时打到服务端日志，便于对账。
"""
from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .llm import LLMError

log = logging.getLogger("casepilot")


class AppError(Exception):
    def __init__(self, code: str, message: str, *, hint: str = "", status: int = 400, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.status = status
        self.detail = detail or ""


# LLMError.kind -> (code, http_status, 人话, 建议)
_LLM_MAP = {
    "no_key": ("LLM_NO_KEY", 503, "没有配置模型密钥", "在 .env.local 里填 API_KEY 后重启服务"),
    "upstream_4xx": ("LLM_REJECTED", 503, "模型服务拒绝了请求", "多半是密钥失效或额度用尽，检查密钥与余额"),
    "upstream_5xx": ("LLM_UNAVAILABLE", 503, "生成服务暂时不可用，已自动重试", "稍后重试；连续失败说明上游故障"),
    "timeout": ("LLM_TIMEOUT", 504, "模型调用超时，已自动重试", "接口描述可以再精简一点，或稍后重试"),
    "network": ("LLM_NETWORK", 503, "连不上模型服务", "检查网络/代理设置，再重试"),
    "empty": ("LLM_EMPTY", 502, "模型返回了空内容", "重试一次；若持续为空换模型或降 max_tokens"),
    "json_parse": ("LLM_BAD_OUTPUT", 502, "模型输出不是合法 JSON（已尝试多层修复）", "重试即可；失败样本已落盘 data/llm_failures"),
    "batch_failed": ("LLM_BAD_OUTPUT", 502, "这批用例没生成出来（模型分片全部失败）", "减少条数或精简接口描述后重试"),
}


def new_trace_id() -> str:
    return time.strftime("%H%M%S") + "-" + uuid.uuid4().hex[:6]


# 被测接口自己抛的 HTTPException（demo 端点）也给人话建议，别返回空 hint
_HTTP_HINT = {
    400: "参数不合法：检查必填项与取值范围",
    401: "未认证：先登录并把 Authorization 带上",
    403: "无权限：确认账号角色",
    404: "资源不存在：检查 id 或路径",
    409: "状态冲突：如库存不足/重复提交",
    422: "参数校验未通过：检查字段类型",
    429: "触发限流：稍后再试或降低频率",
}


def body(code: str, message: str, hint: str = "", trace: str = "", detail: str = "", **extra) -> dict:
    payload = {"ok": False, "code": code, "message": message, "hint": hint, "trace_id": trace}
    if detail:
        payload["detail"] = detail
    payload.update(extra)
    return payload


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_err(request: Request, exc: AppError):
        tid = new_trace_id()
        log.warning("[%s] %s %s -> %s: %s", tid, request.method, request.url.path, exc.code, exc.message)
        return JSONResponse(status_code=exc.status,
                            content=body(exc.code, exc.message, exc.hint, tid, exc.detail))

    @app.exception_handler(LLMError)
    async def _llm_err(request: Request, exc: LLMError):
        code, status, msg, hint = _LLM_MAP.get(exc.kind, ("LLM_ERROR", 502, "模型调用失败", "稍后重试"))
        tid = new_trace_id()
        log.warning("[%s] %s %s -> %s(%s): %s", tid, request.method, request.url.path, code, exc.kind, exc.detail[:200])
        return JSONResponse(status_code=status, content=body(code, msg, hint, tid, exc.detail[:300]))

    @app.exception_handler(RequestValidationError)
    async def _validation_err(request: Request, exc: RequestValidationError):
        tid = new_trace_id()
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(x) for x in first.get("loc", [])[1:]) or "参数"
        return JSONResponse(status_code=422, content=body(
            "BAD_PARAM", f"参数不合法：{field}", "检查字段名、类型与是否必填", tid))

    @app.exception_handler(StarletteHTTPException)
    async def _http_err(request: Request, exc: StarletteHTTPException):
        tid = new_trace_id()
        return JSONResponse(status_code=exc.status_code,
                            content=body(f"HTTP_{exc.status_code}", str(exc.detail),
                                         _HTTP_HINT.get(exc.status_code, ""), tid))

    @app.exception_handler(Exception)
    async def _any_err(request: Request, exc: Exception):
        tid = new_trace_id()
        log.exception("[%s] 未捕获异常 %s %s", tid, request.method, request.url.path)
        return JSONResponse(status_code=500, content=body(
            "INTERNAL", "服务内部错误", "把 trace_id 报给维护者，可查服务端日志定位", tid,
            f"{type(exc).__name__}: {exc}"[:200]))
