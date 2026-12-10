"""投喂深度对比实验：四档投喂（一句话→+接口文档→+PRD 规则→+示例用例）各生成一次，
对比「喂什么料出什么菜」。被测对象取自 VKB 真实项目（视频知识库搜索接口）。
用法：python scripts/feed_experiment.py   （CasePilot 需在 8600 运行）
产物：runs/feed-exp/档1.json ... 档4.json + 对比摘要打印
"""
import json
import pathlib
import urllib.request

BASE = "http://127.0.0.1:8600"
OUT = pathlib.Path(__file__).resolve().parent.parent / "runs" / "feed-exp"
OUT.mkdir(parents=True, exist_ok=True)

COMMON = "视频知识库的搜索接口：输入关键词搜索视频，返回视频列表。"
API_DOC = (
    "【接口文档】GET /api/search?q=关键词&page=1&size=20 → 200 时返回 "
    "{groups:[{title, items:[{aweme_id, local_video_id, title, author, duration}]}], total}；"
    "q 必填 1-200 字；size 1-50 越界返回 400；未登录返回 401。"
)
PRD_RULES = (
    "【PRD 业务规则】正式模式下，演示条目（aweme_id 以 demo/mock 开头，"
    "或 local_video_id 指向 is_demo 身份证）不得出现在搜索结果；"
    "演示模式下放行且每条打 is_demo=true 标；搜索结果按主题分组聚合。"
)
STYLE = (
    "【用例风格要求（照此写）】断言只认四类证据：HTTP 状态码 / 响应字段具体值 / 响应结构 / 明确的比较规则，"
    "禁止「界面正常」类模糊表述；每条用例必须带设计理由。"
    "示例：用例「正式模式搜索不出演示条目」→ 步骤：正式模式 GET /api/search?q=demo → "
    "断言：items 中所有 aweme_id 不以 demo/mock 开头 → 理由：业务规则「演示内容不得进搜索结果」。"
)

STAGES = [
    ("档1-一句话", COMMON + "请生成测试用例。"),
    ("档2-加接口文档", COMMON + API_DOC + "请生成测试用例。"),
    ("档3-加PRD规则", COMMON + API_DOC + PRD_RULES + "请生成测试用例。"),
    ("档4-加示例风格", COMMON + API_DOC + PRD_RULES + STYLE + "请生成测试用例。"),
]


def generate(desc: str) -> dict:
    body = json.dumps({"kind": "api", "target": desc, "count": 8},
                      ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=200).read())


def judge(cases: list) -> dict:
    """简单统计：条数 / L5 痕迹 / 是否打到『演示条目过滤』规则 / 平均断言数。"""
    txt = json.dumps(cases, ensure_ascii=False)
    hit_demo_rule = ("demo" in txt.lower() or "mock" in txt.lower() or "演示" in txt) \
        and ("不得" in txt or "不应" in txt or "剔除" in txt or "不出现" in txt or "is_demo" in txt)
    n = len(cases)
    asserts_n = sum(len(c.get("assertions") or []) for c in cases)
    return {"条数": n, "断言总数": asserts_n,
            "平均断言": round(asserts_n / n, 1) if n else 0,
            "打到演示条目过滤规则": hit_demo_rule}


def main():
    rows = []
    for name, desc in STAGES:
        print(f"[{name}] 生成中…", flush=True)
        r = generate(desc)
        cases = r.get("cases", [])
        (OUT / f"{name}.json").write_text(
            json.dumps({"target": desc, "cases": cases,
                        "design_notes": r.get("design_notes", "")},
                       ensure_ascii=False, indent=1), encoding="utf-8")
        stat = judge(cases)
        rows.append((name, stat))
        print(f"[{name}] 完成：{stat}", flush=True)
    print("\n==== 投喂深度对比 ====")
    for name, s in rows:
        print(f"{name}: 条数 {s['条数']} | 平均断言 {s['平均断言']} | "
              f"打到「演示条目过滤」: {'是' if s['打到演示条目过滤规则'] else '否'}")


if __name__ == "__main__":
    main()
