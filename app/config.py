"""运行配置：env 加载、路径、LLM 参数。所有密钥只从环境/.env.local 读取，不进代码。"""
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent          # 仓库根
REPO = ROOT


def _load_env() -> None:
    for p in (ROOT / ".env.local", REPO / ".env.local"):
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

API_KEY = os.getenv("OPENAI_COMPATIBLE_API_KEY") or os.getenv("MIMO_API_KEY") or ""
BASE_URL = (os.getenv("MIMO_BASE_URL") or "https://api.xiaomimimo.com/v1").rstrip("/")
MODEL = os.getenv("MIMO_MODEL") or "mimo-v2.6-flash"
TEMPERATURE = float(os.getenv("MIMO_TEMPERATURE", "0.2"))
LLM_TIMEOUT = float(os.getenv("MIMO_TIMEOUT", "120"))
LLM_RETRIES = int(os.getenv("MIMO_RETRIES", "2"))
# 生成链路单次调用预算：批量出题本来就慢，给足 240s；180s 只用于「首次失败后的额外重试」，
# 详见 generator._run_batches（不把慢生成的重试机会吃光）。
GEN_TIMEOUT = float(os.getenv("MIMO_GEN_TIMEOUT", "240"))
GEN_RETRY_BUDGET = float(os.getenv("MIMO_GEN_RETRY_BUDGET", "180"))

DATA_DIR = ROOT / "data"
SHOT_DIR = DATA_DIR / "shots"
REPORT_DIR = DATA_DIR / "reports"
DB_PATH = DATA_DIR / "casepilot.db"
for _d in (DATA_DIR, SHOT_DIR, REPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# 浏览器：优先用本机已安装的 Edge/Chrome（免下载 140MB 内核），失败再退 chromium
BROWSER_CHANNELS = [c.strip() for c in os.getenv("CP_BROWSER_CHANNEL", "msedge,chrome,").split(",")]
HEADLESS = os.getenv("CP_HEADLESS", "1") not in ("0", "false", "False")
VIEWPORT = {"width": 1440, "height": 900}
# 登录态复用（B3）：同一次执行里，前一条用例登录成功后，后续「以登录为前置」的用例
# 直接恢复 storage_state 并跳过登录步骤。设为 0 可关闭（benchmark 用）。
AUTH_REUSE = os.getenv("CP_AUTH_REUSE", "1") not in ("0", "false", "False")

# Playwright 内核缓存目录：机器上已有就把路径写进环境变量 PLAYWRIGHT_BROWSERS_PATH
# （不要写进代码，产品里不出现本机绝对路径）。留空表示用 Playwright 默认位置。
BROWSERS_PATH = os.getenv("PLAYWRIGHT_BROWSERS_PATH", "")


def browser_env() -> dict:
    """给子进程（导出的脚本 / playwright install）用的环境快照。"""
    env = dict(os.environ)
    if BROWSERS_PATH:
        env["PLAYWRIGHT_BROWSERS_PATH"] = BROWSERS_PATH
    return env

DEFAULT_ENV = {
    "base_url": "http://127.0.0.1:8600",
}


# ---- 运行时可改的 LLM 配置（设置面板热更新，保存即生效并持久化回 .env.local） ----

def mask_key(key: str = "") -> str:
    """密钥脱敏显示：只给尾 4 位，任何接口都不得回明文。"""
    k = key or API_KEY
    return ("*" * 8 + k[-4:]) if len(k) >= 8 else ("" if not k else "已设置")


def _write_env(**kv: str) -> None:
    """把 LLM 配置写回 .env.local（保留其他行；该文件已在 .gitignore）。"""
    p = ROOT / ".env.local"
    lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
    keys = {
        "OPENAI_COMPATIBLE_API_KEY": kv.get("api_key"),
        "MIMO_BASE_URL": kv.get("base_url"),
        "MIMO_MODEL": kv.get("model"),
        "MIMO_TEMPERATURE": kv.get("temperature"),
    }
    seen = set()
    out = []
    for line in lines:
        name = line.split("=", 1)[0].strip() if "=" in line else ""
        if name in keys and keys[name] is not None:
            out.append(f"{name}={keys[name]}")
            seen.add(name)
        else:
            out.append(line)
    for name, val in keys.items():
        if val is not None and name not in seen:
            out.append(f"{name}={val}")
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def update_llm(*, base_url: str = None, model: str = None,
               api_key: str = None, temperature: float = None) -> dict:
    """热更新 LLM 配置：改内存立即生效 + 持久化 .env.local。api_key 传空/None 表示不改。"""
    global BASE_URL, MODEL, API_KEY, TEMPERATURE
    if base_url:
        BASE_URL = base_url.rstrip("/")
    if model:
        MODEL = model.strip()
    if api_key:
        API_KEY = api_key.strip()
    if temperature is not None:
        TEMPERATURE = float(temperature)
    _write_env(base_url=BASE_URL, model=MODEL, api_key=API_KEY, temperature=str(TEMPERATURE))
    return {"base_url": BASE_URL, "model": MODEL,
            "temperature": TEMPERATURE, "key_mask": mask_key()}
