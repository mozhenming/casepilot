"""安全边界测试：四条红线各一条，真跑（不依赖服务与网络）。

运行：python tests/test_safety.py    或    pytest tests/test_safety.py -q
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import safety  # noqa: E402

CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def test_reject_non_http_scheme():
    for bad in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "data:text/html,<h1>x", "ftp://example.com"):
        try:
            safety.check_target(bad)
        except safety.SafetyError as e:
            assert e.code == "SAFETY_SCHEME", e.code
        else:
            raise AssertionError(f"未拦截：{bad}")


@case
def test_reject_external_host():
    try:
        safety.check_target("https://example.com/login")
    except safety.SafetyError as e:
        assert e.code == "SAFETY_HOST", e.code
    else:
        raise AssertionError("外站未被拦截")
    # 显式放行才允许
    assert safety.check_target("https://example.com/login", allow_external=True) is False


@case
def test_readonly_blocks_write():
    safety.check_action("goto", readonly=True)
    safety.check_action("expect_text", readonly=True)
    for act in ("click", "fill", "press"):
        try:
            safety.check_action(act, readonly=True)
        except safety.SafetyError as e:
            assert e.code == "SAFETY_READONLY", e.code
        else:
            raise AssertionError(f"只读模式未拦截写动作：{act}")


@case
def test_captcha_detected():
    assert safety.detect_captcha("请完成验证后继续")
    assert safety.detect_captcha("Please solve the CAPTCHA") == "captcha"
    assert safety.detect_captcha("拖动滑块完成拼图") == "滑块"
    assert safety.detect_captcha("用户名或密码错误") is None


@case
def test_local_whitelist():
    for ok in ("http://127.0.0.1:8600/demo/shop", "http://localhost:8600/", "http://127.0.0.1/"):
        assert safety.check_target(ok) is True, ok


def main() -> int:
    failed = 0
    for fn in CASES:
        try:
            fn()
            print(f"  PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {type(e).__name__}: {e}")
    print(f"安全边界 {len(CASES) - failed}/{len(CASES)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
