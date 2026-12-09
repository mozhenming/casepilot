"""生成服务：把「自然语言描述 + 历史画像 + 约束」变成结构化用例。

两个关键工程点：
1. 分片生成：单次让模型吐 8 条复杂用例容易顶到输出上限被截断（v1 的 3/20 题 500 就是这个现象），
   这里按 5 条一批生成。
2. 分片并行：批次之间互不依赖，用线程池并发跑，总耗时约等于最慢的一批；
   合并后按「标题 + 请求体」去重，某批失败只丢这批，不影响其他批次。
"""
from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import checker, config, data_bind, llm, models, prompts, setup, store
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


def _dedupe(cases: list) -> list:
    seen, out = set(), []
    for c in cases:
        key = (str(c.get("title", "")).strip(),
               json.dumps(c.get("request") or c.get("ui_steps") or [], ensure_ascii=False))
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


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
    data, meta = llm.chat(system, user, max_tokens=min(8000, 1200 + 900 * n))
    raw = data.get("cases") if isinstance(data, dict) else data
    cases, warnings = models.normalize_cases(raw, kind, base_url=target if kind == "ui" else "")
    if meta.get("truncated") or (isinstance(data, dict) and data.get("_truncated")):
        warnings.append(f"输出被长度截断，保留 {len(cases)} 条完整用例")
    return {"data": data, "meta": meta, "cases": cases, "warnings": warnings}


def _run_batches(kind: str, target: str, intent: str, count: int, constraints: str, refs: str,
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

    checks = checker.check_api(merged, kv) if kind == "api" else checker.check_ui(merged, snapshot, page_text)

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
        },
        "stats": _stats(merged),
    }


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

