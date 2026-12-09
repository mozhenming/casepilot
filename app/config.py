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
