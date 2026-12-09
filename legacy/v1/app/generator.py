# AI 用例生成器：接口信息 → 结构化测试用例（含设计思路 rationale）
# LLM：MiMo（openai-compatible），key 从 .env.local 读
import json, re, urllib.request, pathlib
# 禁用代理（socks5:// env 会被 urllib 误读；MiMo 直连可达）
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))

ROOT = pathlib.Path(__file__).resolve().parent.parent
_env = (ROOT / ".env.local").read_text(encoding="utf-8") if (ROOT / ".env.local").exists() else ""
KEY = re.search(r"API_KEY=(\S+)", _env).group(1) if _env else ""
BASE = "https://api.xiaomimimo.com/v1"
MODEL = "mimo-v2.6-flash"

SYSTEM = """你是资深测试工程师，专精接口测试用例设计（等价类划分/边界值分析/异常场景）。
输出严格的 JSON（不要 markdown 代码块），结构：
{
  "design_notes": "整体设计思路：先覆盖什么再覆盖什么，为什么",
  "cases": [
    {
      "id": "TC001",
      "title": "简洁的用例名",
      "category": "等价类-有效|等价类-无效|边界值|异常|安全",
      "priority": "P0|P1|P2",
      "steps": "操作步骤（请求方法+路径+参数示例）",
      "expected": "期望结果",
      "assertion": {"type": "status|body_contains|json_field", "expected": "200 或期望值"},
      "rationale": "为什么设计这条：等价类代表值/边界怎么选的/异常怎么构造的"
    }
  ]
}
要求：每条用例必须有 rationale（设计思路）；覆盖有效等价类、无效等价类、边界值、异常至少各 1 条；断言要具体可执行。"""


def generate(api_info: str, refs: str = "", style_hint: str = "", case_count: int = 8) -> dict:
    """生成用例集。refs=参考资料（需求/文档），style_hint=历史风格提示。"""
    user = f"接口信息：\n{api_info}\n\n请生成约 {case_count} 条测试用例。"
    if refs:
        user += f"\n\n参考资料（用例设计必须贴合这些业务）：\n{refs[:3000]}"
    if style_hint:
        user += f"\n\n历史用例风格（请沿用命名/粒度/断言偏好）：\n{style_hint[:1500]}"
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        "max_tokens": 3000, "temperature": 0.3,
    }).encode()
    req = urllib.request.Request(f"{BASE}/chat/completions", data=body, headers={
        "Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=120).read())
    txt = r["choices"][0]["message"].get("content", "")
    # 容错：剥掉可能的 markdown 代码块
    txt = re.sub(r"^```(json)?|```$", "", txt.strip(), flags=re.M).strip()
    try:
        data = json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", txt, re.S)
        data = json.loads(m.group(0)) if m else {"design_notes": "", "cases": []}
    return data


if __name__ == "__main__":
    out = generate("POST https://httpbin.org/post，JSON 参数 name(string,必填), age(int,选填)")
    print(json.dumps(out, ensure_ascii=False, indent=1)[:800])
