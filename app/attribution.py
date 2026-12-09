"""失败归因：把「失败」拆成 环境问题 / 用例问题 / 疑似缺陷。

这是 v1 最缺的一层：报告只告诉你 passed=false，面试官一定会问
「你怎么知道这是产品的锅，还是你的用例写错了？」——归因就是答案。
规则优先（可解释、零成本、稳定），LLM 只作为可选的二次裁决。
"""
from __future__ import annotations

ENV_WORDS = ("连接失败", "超时", "NameResolution", "SSL", "Connection", "Proxy", "Errno")


def classify_failure(case: dict, result: dict) -> dict:
    if result.get("passed"):
        return {"label": "通过", "confidence": 1.0, "reason": "全部断言通过"}

    err = str(result.get("error") or "")
    code = result.get("status_code")
    asserts = result.get("assertions") or []
    failed = [a for a in asserts if not a.get("ok")]

    if err:
        if any(w in err for w in ENV_WORDS):
            return {"label": "环境问题", "confidence": 0.9,
                    "reason": f"请求未到达业务逻辑：{err[:80]}。先查服务是否启动、base_url/端口/网络是否正确"}
        return {"label": "环境问题", "confidence": 0.6, "reason": f"执行期异常：{err[:80]}"}

    if code is None:
        return {"label": "环境问题", "confidence": 0.7, "reason": "没有拿到响应"}

    if code >= 500:
        return {"label": "疑似缺陷", "confidence": 0.85,
                "reason": f"服务端返回 {code}：接口自身报错，优先当作缺陷提单（附请求与 trace）"}

    if code in (401, 403):
        return {"label": "用例问题", "confidence": 0.7,
                "reason": f"返回 {code}：多为鉴权上下文没准备好（token 未提取/已过期），先确认 preconditions"}

    # 断言层面归因
    types = {a.get("type") for a in failed}
    if "jsonpath" in types or "schema" in types:
        missing = [a["desc"] for a in failed if a.get("type") in ("jsonpath", "schema")][:2]
        return {"label": "待确认", "confidence": 0.55,
                "reason": f"响应结构与断言不一致：{'；'.join(missing)}。可能是接口契约变更（真缺陷），也可能是用例断言写错"}
    if "status" in types and code and 400 <= code < 500:
        return {"label": "待确认", "confidence": 0.5,
                "reason": f"实际 {code}，与期望状态码不符：若该参数本就应被拒绝，则是用例设计问题；否则是校验规则缺陷"}
    if "latency" in types:
        return {"label": "疑似缺陷", "confidence": 0.6,
                "reason": f"响应 {result.get('latency_ms')}ms，超过阈值：定位慢查询/外部依赖"}
    if "body_contains" in types:
        return {"label": "待确认", "confidence": 0.5,
                "reason": "响应文案/字段内容不符：可能是文案变更、编码问题或用例期望过时"}
    return {"label": "待确认", "confidence": 0.4, "reason": "断言不通过，需人工判断是缺陷还是用例问题"}


def classify_ui_failure(case: dict, result: dict) -> dict:
    if result.get("passed"):
        return {"label": "通过", "confidence": 1.0, "reason": "全部步骤与断言通过"}
    err = str(result.get("error") or "")
    if "找不到元素" in err:
        return {"label": "用例问题", "confidence": 0.65,
                "reason": "定位失败：多半是用例里的控件描述与页面文案不一致，或页面改版；先改用例 target，别急着提单"}
    if "页面没有出现" in err:
        return {"label": "疑似缺陷", "confidence": 0.6,
                "reason": "操作后断言文案未出现：先看截图确认是功能没生效，还是文案被改动（文案变更也常被判为缺陷）"}
    if "URL" in err or "url" in err.lower():
        return {"label": "待确认", "confidence": 0.5, "reason": "跳转不符合预期：可能是路由变更或权限拦截"}
    if any(w in err for w in ENV_WORDS) or "Timeout" in err or "ERR_" in err:
        return {"label": "环境问题", "confidence": 0.8, "reason": f"页面/网络层失败：{err[:80]}"}
    return {"label": "待确认", "confidence": 0.4, "reason": err[:100] or "步骤失败，需人工看截图"}


def summarize(results: list[dict]) -> dict:
    buckets: dict[str, int] = {}
    for r in results:
        label = (r.get("attribution") or {}).get("label", "未归因")
        buckets[label] = buckets.get(label, 0) + 1
    return buckets
