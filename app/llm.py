"""统一的 LLM 客户端：重试、超时、JSON 容错修复、耗时与 token 统计。

v1 的两个致命坑在这里根治：
1. 偶发 500 / 超时 -> 指数退避重试 + 结构化错误（不再裸奔 500 给前端）
2. 输出截断 / 带 markdown 围栏 -> 多层 JSON 修复；截断时保留已完整的用例（部分成功），
   而不是整批 502
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from . import config


class LLMError(RuntimeError):
    def __init__(self, message: str, *, kind: str = "llm_error", detail: str = ""):
        super().__init__(message)
        self.kind = kind
        self.detail = detail


def _client(timeout: float | None = None) -> httpx.Client:
    # trust_env=False：绕开 socks5:// 代理环境变量（v1 踩过的坑）
    # 生成链路要更长的读超时（默认 120s 会把慢生成掐掉），由调用方显式传
    return httpx.Client(trust_env=False, timeout=timeout or config.LLM_TIMEOUT)


def _strip_fences(txt: str) -> str:
    txt = txt.strip()
    txt = re.sub(r"^```(?:json|JSON)?\s*", "", txt)
    txt = re.sub(r"\s*```$", "", txt)
    return txt.strip()


def _scan(txt: str) -> tuple[bool, int | None, list[str]]:
    """扫描括号/字符串状态，返回 (是否完整, 最后一个完整数组元素结束位置, 该位置的括号栈)。"""
    stack: list[str] = []
    in_str = esc = False
    last_elem_end: int | None = None
    stack_at: list[str] = []
    for i, ch in enumerate(txt):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                break
            stack.pop()
            if stack and stack[-1] == "[":
                last_elem_end, stack_at = i + 1, list(stack)
            if not stack:
                return True, i + 1, []
    return False, last_elem_end, stack_at


def _close(stack: list[str]) -> str:
    return "".join("]" if c == "[" else "}" for c in reversed(stack))


def _balanced_slice(txt: str) -> str | None:
    start = min([i for i in (txt.find("{"), txt.find("[")) if i >= 0], default=-1)
    if start < 0:
        return None
    end = _scan(txt[start:])[1]
    if end:
        return txt[start:start + end]
    return None


def _stitch_objects(raw: str) -> str | None:
    """第 7 层修复：缝合模型的对象边界手滑。
    ① 删幻觉空键（"id2":""/"title2":"" 类带数字尾巴的废键值对）
    ② 对象误闭合缝合：`},"key":` → `},{"key":`（括号提前关了的典型手滑）
    """
    s = re.sub(r',?\s*"[A-Za-z_]{1,15}\d"\s*:\s*""', "", raw)
    s = re.sub(r'\}\s*,\s*"([A-Za-z0-9_]+)"\s*:', r'}, {"\1":', s)
    s = re.sub(r'\}\s*,\s*"\{', '}, {', s)  # 对象间多打引号：},"{ → },{
    try:
        json.loads(s)
        return s
    except Exception:
        return s if s != raw else None


def _repair_truncated(raw: str) -> str | None:
    """截断修复：优先保留最后一个完整的数组元素，再补右括号。"""
    s = _strip_fences(raw)
    start = min([i for i in (s.find("{"), s.find("[")) if i >= 0], default=-1)
    if start < 0:
        return None
    body = s[start:]
    ok, elem_end, stack_at = _scan(body)
    if ok:
        return body
    if elem_end:
        cand = body[:elem_end].rstrip().rstrip(",")
        # 若数组元素后还跟着一个不完整的对象，直接丢掉
        return cand + _close(stack_at if stack_at else ["{"])

    # 没有完整元素：从尾部逐步回退，尝试补齐成合法 JSON
    for cut in range(len(body), max(len(body) - 1200, 0), -1):
        cand = body[:cut].rstrip()
        if cand.endswith(","):
            cand = cand[:-1]
        if cand.endswith(":"):
            cand += "null"
        if cand.endswith("{"):
            cand = cand[:-1]
        if cand.endswith('"') and cand.count('"') % 2 == 1:
            pass
        elif cand.count('"') % 2 == 1:
            cand += '"'
        ok2, _, stack2 = _scan(cand)
        if not ok2:
            cand2 = cand + _close(stack2 or [])
        else:
            cand2 = cand
        try:
            json.loads(cand2)
            return cand2
        except Exception:
            continue

    # 最后一档：一条完整用例都没有时，至少保住 design_notes，返回空用例 + 截断标记
    idx = body.find('"cases"')
    if idx > 0:
        head = body[:idx].rstrip().rstrip(",")
        cand = head + ', "cases": [], "_truncated": true}'
        try:
            json.loads(cand)
            return cand
        except Exception:
            pass
    return None


def _escape_ctrl(s: str) -> str:
    """把字符串内部的裸换行/制表符转义（模型常犯的 JSON 错误）。"""
    out, in_str, esc = [], False, False
    for ch in s:
        if in_str:
            if esc:
                esc = False
                out.append(ch)
                continue
            if ch == "\\":
                esc = True
                out.append(ch)
                continue
            if ch == '"':
                in_str = False
                out.append(ch)
                continue
            if ch == "\n":
                out.append("\\n")
                continue
            if ch == "\r":
                out.append("\\r")
                continue
            if ch == "\t":
                out.append("\\t")
                continue
            out.append(ch)
        else:
            if ch == '"':
                in_str = True
            out.append(ch)
    return "".join(out)


def loads_lenient(txt: str) -> Any:
    """五层修复：直接 -> 剥围栏 -> 去尾逗号 -> 括号切片 -> 截断补全。"""
    if isinstance(txt, (dict, list)):
        return txt
    raw = txt or ""
    if not raw.strip():
        raise LLMError("模型返回空内容", kind="empty")
    for cand in (raw.strip(), _strip_fences(raw)):
        if not cand:
            continue
        try:
            return json.loads(cand)
        except Exception:
            pass
        try:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", cand))
        except Exception:
            pass
        sliced = _balanced_slice(cand)
        if sliced:
            for attempt in (sliced, _escape_ctrl(sliced)):
                try:
                    return json.loads(re.sub(r",\s*([}\]])", r"\1", attempt))
                except Exception:
                    continue
    fixed = _repair_truncated(raw)
    if fixed:
        for attempt in (fixed, _escape_ctrl(fixed)):
            try:
                return json.loads(re.sub(r",\s*([}\]])", r"\1", attempt))
            except Exception:
                continue
    # 第 7 层：结构缝合（对象误闭合 + 幻觉空键）
    stitched = _stitch_objects(raw)
    if stitched:
        for attempt in (stitched, _escape_ctrl(stitched)):
            try:
                return json.loads(re.sub(r",\s*([}\]])", r"", attempt))
            except Exception:
                continue
    # 存档失败样本，便于离线加固解析器
    try:
        dump = config.DATA_DIR / "llm_failures"
        dump.mkdir(parents=True, exist_ok=True)
        (dump / f"{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time() * 1000) % 1000}.txt").write_text(raw, encoding="utf-8")
    except Exception:
        pass
    raise LLMError("模型输出不是合法 JSON（已尝试 7 层修复）", kind="json_parse", detail=raw[:600])


def chat(
    system: str,
    user: str,
    *,
    max_tokens: int = 4000,
    temperature: float | None = None,
    json_mode: bool = True,
    timeout: float | None = None,
) -> tuple[Any, dict]:
    """返回 (解析后的对象, 元信息)。失败抛 LLMError（带友好文案）。"""
    if not config.API_KEY:
        raise LLMError("未配置模型密钥（.env.local 里没有 API_KEY）", kind="no_key")
    payload = {
        "model": config.MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": config.TEMPERATURE if temperature is None else temperature,
    }
    last_err: Exception | None = None
    attempts = 0
    t0 = time.time()
    for attempt in range(config.LLM_RETRIES + 1):
        attempts = attempt + 1
        try:
            with _client(timeout) as c:
                r = c.post(
                    f"{config.BASE_URL}/chat/completions",
                    headers={"Authorization": f"Bearer {config.API_KEY}", "Content-Type": "application/json"},
                    json=payload,
                )
            if r.status_code >= 500:
                raise LLMError(f"模型服务 {r.status_code}（第 {attempt + 1} 次尝试）", kind="upstream_5xx", detail=r.text[:300])
            if r.status_code >= 400:
                raise LLMError(f"模型服务拒绝请求 {r.status_code}", kind="upstream_4xx", detail=r.text[:300])
            data = r.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message", {}) or {}
            finish = choice.get("finish_reason")
            content = msg.get("content") or ""
            if not str(content).strip():
                content = msg.get("reasoning_content") or ""
            if not str(content).strip():
                raise LLMError(f"模型返回空内容（finish_reason={finish}）", kind="empty",
                               detail=json.dumps({"finish": finish, "usage": data.get("usage")}, ensure_ascii=False))
            usage = data.get("usage") or {}
            parsed = loads_lenient(content) if json_mode else content
            if isinstance(parsed, dict):
                parsed.setdefault("_truncated", finish == "length")
            meta = {
                "model": config.MODEL,
                "attempts": attempts,
                "elapsed_ms": int((time.time() - t0) * 1000),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "finish_reason": finish,
                "truncated": finish == "length",
            }
            return parsed, meta
        except LLMError as e:
            last_err = e
            if e.kind in ("upstream_4xx", "no_key"):
                break
        except httpx.TimeoutException as e:
            last_err = LLMError("模型调用超时", kind="timeout", detail=str(e))
        except Exception as e:  # 网络/协议层
            last_err = LLMError(f"模型调用失败：{type(e).__name__}", kind="network", detail=str(e)[:300])
        if attempt < config.LLM_RETRIES:
            # 指数退避 2s / 4s：上游抖动时给足恢复时间，又不至于把请求挂死
            time.sleep(min(2 ** (attempt + 1), 8))
    raise last_err or LLMError("模型调用失败", kind="unknown")
