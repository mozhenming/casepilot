"""生成服务：把「自然语言描述 + 历史画像 + 约束」变成结构化用例。

两个关键工程点：
1. 分片生成：单次让模型吐 8 条复杂用例容易顶到输出上限被截断（v1 的 3/20 题 500 就是这个现象），
   这里按 5 条一批生成。
2. 分片并行：批次之间互不依赖，用线程池并发跑，总耗时约等于最慢的一批；
   合并后按「标题 + 请求体」去重，某批失败只丢这批，不影响其他批次。
"""
from __future__ import annotations

import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import api_runner, checker, config, data_bind, llm, models, prompts, setup, store
from .llm import LLMError

BATCH_API = 6
BATCH_UI = 4
PARALLEL = 2


def _batches(n: int, size: int) -> list[int]:
    out, left = [], max(1, n)
    while left > 0:
        take = min(size, left)
        out.append(take)
        left -= take
    return out


def _case_sig(c: dict) -> tuple:
    """去重签名：方法 + 路径 + 断言集 + 请求体。标题不同但请求/断言完全一致 → 判重复。"""
    if c.get("ui_steps") and not c.get("request"):
        steps = [(s.get("action"), s.get("target"), s.get("value")) for s in c["ui_steps"]]
        return ("UI", "", json.dumps(steps, ensure_ascii=False)[:600], "")
    req = c.get("request") or {}
    asserts = []
    for a in c.get("assertions") or []:
        asserts.append(f"{a.get('type')}:{a.get('path') or a.get('name') or ''}:{a.get('op')}:{a.get('value')}")
    body = req.get("body")
    try:
        body_key = json.dumps(body, ensure_ascii=False, sort_keys=True)
    except Exception:
        body_key = str(body)
    return (str(req.get("method", "GET")).upper(), str(req.get("path", "")),
            "|".join(sorted(asserts)), body_key[:400])


def _dedupe(cases: list) -> list:
    """按场景签名去重；同一场景保留信息更全的那条（manual_steps/rationale 更长）。"""
    best: dict[tuple, dict] = {}
    order: list[tuple] = []
    for c in cases:
        key = _case_sig(c)
        old = best.get(key)
        if old is None:
            best[key] = c
            order.append(key)
            continue
        def richness(x: dict) -> int:
            return (len(x.get("manual_steps") or []) * 40 + len(str(x.get("rationale") or ""))
                    + len(json.dumps(x.get("request") or {}, ensure_ascii=False)))
        if richness(c) > richness(old):
            best[key] = c
    return [best[k] for k in order]


def _renumber(cases: list, prefix: str) -> list:
    for i, c in enumerate(cases, 1):
        c["id"] = f"{prefix}-{i:03d}"
    return cases


def _stats(cases: list) -> dict:
    return {
        "categories": dict(Counter(c.get("category", "") for c in cases)),
        "priorities": dict(Counter(c.get("priority", "") for c in cases)),
        "design_methods": dict(Counter(c.get("design_method", "") for c in cases)),
    }


def _one_batch(kind: str, target: str, intent: str, n: int, constraints: str, refs: str,
               style: str, snapshot: list | None, focus: str, test_data: str = "",
               page_text: str = "") -> dict:
    if kind == "api":
        user = prompts.api_user(target, intent, n, constraints, refs, style, focus, test_data)
        system = prompts.API_SYSTEM
    else:
        user = prompts.ui_user(target, intent, n, (constraints + "\n" + style).strip(), snapshot, refs,
                               page_text, test_data)
        system = prompts.UI_SYSTEM
    data, meta = llm.chat(system, user, max_tokens=min(8000, 1200 + 900 * n),
                          timeout=config.GEN_TIMEOUT)
    raw = data.get("cases") if isinstance(data, dict) else data
    cases, warnings = models.normalize_cases(raw, kind, base_url=target if kind == "ui" else "")
    if meta.get("truncated") or (isinstance(data, dict) and data.get("_truncated")):
        warnings.append(f"输出被长度截断，保留 {len(cases)} 条完整用例")
    return {"data": data, "meta": meta, "cases": cases, "warnings": warnings}


def _run_batches_once(kind: str, target: str, intent: str, count: int, constraints: str, refs: str,
                      style: str, snapshot: list | None = None, test_data: str = "", page_text: str = "") -> dict:
    batches = _batches(count, BATCH_API if kind == "api" else BATCH_UI)
    focus_hints = ["优先覆盖正向主流程与关键契约", "优先覆盖边界值与参数校验", "优先覆盖异常、安全与幂等"]
    jobs = [(i + 1, n, focus_hints[i % len(focus_hints)]) for i, n in enumerate(batches)]

    results, warnings = [], []
    if len(jobs) == 1:
        try:
            results.append(_one_batch(kind, target, intent, jobs[0][1], constraints, refs, style, snapshot,
                                      jobs[0][2], test_data, page_text))
        except Exception as e:
            warnings.append(f"生成失败：{e}")
            raise
    else:
        with ThreadPoolExecutor(max_workers=min(PARALLEL, len(jobs))) as ex:
            futures = [(j, ex.submit(_one_batch, kind, target, intent, j[1], constraints, refs, style, snapshot,
                                     j[2], test_data, page_text))
                       for j in jobs]
            for j, fut in futures:
                try:
                    results.append(fut.result())
                except Exception as e:
                    warnings.append(f"第 {j[0]} 批（{j[1]} 条）失败：{e}")
        if not results:
            raise LLMError("；".join(warnings) or "所有分片生成都失败了", kind="batch_failed")

    all_cases, notes, metas = [], "", []
    for r in results:
        all_cases += r["cases"]
        warnings += r["warnings"]
        metas.append(r["meta"])
        if not notes and isinstance(r["data"], dict):
            notes = r["data"].get("design_notes") or ""
    merged = _dedupe(all_cases)
    if len(merged) < len(all_cases):
        warnings.append(f"合并重复用例 {len(all_cases) - len(merged)} 条")
    merged = _renumber(merged, "UI" if kind == "ui" else "API")
    if not merged:
        warnings.append("没有产出可用用例：可减少条数或简化输入后重试")

    # 测试数据绑定 + 生成后自检（确定性校验，不花 token）
    kv = data_bind.parse_kv(test_data)
    bound = 0
    for c in merged:
        bound += data_bind.bind_api_case(c, kv) if kind == "api" else data_bind.bind_ui_case(c, kv)
    if bound:
        warnings.append(f"已按测试数据绑定 {bound} 处参数")

    # 前置条件落成可执行步骤（「已登录」→ 真的先登录）
    fixed = 0
    if kind == "ui":
        for c in merged:
            fixed += 1 if setup.inject_ui_login(c, kv, target) else 0
    else:
        for c in merged:
            fixed += 1 if setup.inject_api_token(c, kv) else 0
    if fixed:
        warnings.append(f"为 {fixed} 条用例补齐了前置步骤/凭据")

    # B2：断言分层——模型没标 level 的用规则推断补齐，并分别统计「标注率 / 兜底率」
    annotated = fallback = total_a = 0
    for c in merged:
        for a in c.get("assertions") or []:
            total_a += 1
            if a.get("level") is None:
                a["level"] = api_runner.infer_level(a)
                a["level_source"] = "inferred"
                fallback += 1
            elif a.get("level_source") == "model":
                annotated += 1

    checks = checker.check_api(merged, kv) if kind == "api" else checker.check_ui(merged, snapshot, page_text)
    if kind == "api":
        checks += checker.check_coverage(merged, target)

    level_meta = {
        "level_total": total_a,
        "level_annotated": annotated,
        "level_fallback": fallback,
        "level_annotated_rate": round(annotated / total_a * 100, 1) if total_a else 0.0,
        "level_fallback_rate": round(fallback / total_a * 100, 1) if total_a else 0.0,
    }

    return {
        "kind": kind,
        "design_notes": notes,
        "cases": merged,
        "warnings": warnings,
        "checks": checks,
        "check_summary": checker.summarize(checks),
        "meta": {
            "model": config.MODEL,
            "batches": len(batches),
            "attempts": sum(m.get("attempts", 1) for m in metas),
            "elapsed_ms": max((m.get("elapsed_ms", 0) for m in metas), default=0),
            "completion_tokens": sum(m.get("completion_tokens") or 0 for m in metas),
            "truncated": any(m.get("truncated") for m in metas),
            "style_used": bool(style),
            "requested": count,
            **level_meta,
        },
        "stats": _stats(merged),
    }


def _login_hint(target: str, test_data: str) -> str:
    """A1：登录/鉴权类描述但测试数据没账号 → 提前给提示，别让 401 被误判成缺陷。"""
    low = (target or "").lower()
    if not any(w in low for w in ("登录", "注册", "鉴权", "认证", "login", "token", "password", "auth")):
        return ""
    kv = data_bind.parse_kv(test_data or "")
    keys = {str(k).strip().lower() for k in kv}
    if keys & {"username", "user", "password", "pass", "account", "email"}:
        return ""
    return ("被测描述含登录/鉴权，但「测试数据」里没有账号密码：建议填 username=... 与 password=...，"
            "否则 401 类失败大概率是用例数据问题，而不是缺陷")


def _run_batches(kind: str, target: str, intent: str, count: int, constraints: str, refs: str,
                 style: str, snapshot: list | None = None, test_data: str = "", page_text: str = "") -> dict:
    """整批重试：单次调用 240s；180s 只算「首次失败之后」的额外重试预算（单独计时）。

    - 首次调用慢（比如 200s）不占用 180s 预算，仍有权重试；
    - 重试最多 2 次（共 3 次尝试），退避 2s/4s；
    - 重试用尽返回结构化错误或部分结果，不把最后一条错误吞掉。
    """
    t_start = time.monotonic()
    first_fail_at: float | None = None
    attempts = 0
    budget_hit = False
    out: dict | None = None
    last_err: Exception | None = None

    while True:
        attempts += 1
        try:
            out = _run_batches_once(kind, target, intent, count, constraints, refs, style, snapshot,
                                    test_data, page_text)
            if out.get("cases"):
                break
        except Exception as e:  # noqa: BLE001 - 统一转成「这批没成」
            last_err = e
            out = None
        if first_fail_at is None:
            first_fail_at = time.monotonic()
        retry_used = time.monotonic() - first_fail_at
        if attempts >= 3:
            break
        if retry_used >= config.GEN_RETRY_BUDGET:
            budget_hit = True
            break
        time.sleep(2 if attempts == 1 else 4)

    if out is None:
        raise last_err or LLMError("生成失败：模型多次返回空结果", kind="batch_failed")

    now = time.monotonic()
    if first_fail_at is None:
        first_fail_at = now
    out["meta"].update({
        "attempts_total": attempts,
        "first_ms": int((first_fail_at - t_start) * 1000),
        "retry_ms": int((now - first_fail_at) * 1000) if attempts > 1 else 0,
        "retry_budget_ms": int(config.GEN_RETRY_BUDGET * 1000),
        "budget_exceeded": budget_hit,
    })
    if not out.get("cases"):
        out.setdefault("warnings", []).append(
            f"本次没有产出用例（已整批尝试 {attempts} 次，重试耗时 {out['meta']['retry_ms']}ms）")
    hint = _login_hint(target, test_data)
    if hint:
        out.setdefault("warnings", []).insert(0, hint)
    return out


def generate_api(target: str, intent: str = "", count: int = 8, constraints: str = "",
                 refs: str = "", extend_text: str = "", use_style: bool = True, test_data: str = "") -> dict:
    style = store.style_profile("api") if use_style else ""
    extra = "\n".join(x for x in [constraints,
                                 f"续写要求（避免重复，只补空白）：\n{extend_text}" if extend_text else ""] if x)
    out = _run_batches("api", target, intent, count, extra, refs, style, test_data=test_data)
    if use_style:
        h = store.style_hint(8)
        out["meta"]["style_mix"] = {"normal": h["normal"], "legacy": h["legacy"]}
    return out


def generate_ui(url: str, intent: str = "", count: int = 4, constraints: str = "",
                snapshot: list | None = None, refs: str = "", use_style: bool = True,
                test_data: str = "", page_text: str = "") -> dict:
    style = store.style_profile("ui") if use_style else ""
    return _run_batches("ui", url, intent, count, constraints, refs, style, snapshot, test_data, page_text)


def model_info() -> dict:
    return {"model": config.MODEL, "base_url": config.BASE_URL, "key": bool(config.API_KEY),
            "temperature": config.TEMPERATURE}

