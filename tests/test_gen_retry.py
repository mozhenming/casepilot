"""A2/A1 单测：整批重试预算语义 + 登录数据提示。

跑法：python -m pytest tests/test_gen_retry.py -q
重点验证「180s 只算首次失败之后」——首次慢（200s）不应吃掉重试机会。
"""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import generator  # noqa: E402
from app.llm import LLMError  # noqa: E402


class FakeTime:
    """可控时钟：monotonic 可被业务代码推进，sleep 直接快进。"""

    def __init__(self) -> None:
        self.t = 0.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, sec: float) -> None:
        self.t += sec


def _out(cases=1):
    return {"cases": [{"title": "t"}] * cases, "warnings": [], "checks": [], "meta": {}, "design_notes": ""}


def _call():
    return generator._run_batches("api", "POST /login", "", 2, "", "", "")


def test_retry_three_attempts_then_raise(monkeypatch):
    fake = FakeTime()
    monkeypatch.setattr(generator, "time", fake)
    calls = {"n": 0}

    def boom(*a, **kw):
        calls["n"] += 1
        raise LLMError("上游 500", kind="upstream_5xx")

    monkeypatch.setattr(generator, "_run_batches_once", boom)
    try:
        _call()
        raise AssertionError("应当抛出 LLMError")
    except LLMError:
        pass
    assert calls["n"] == 3, f"应共尝试 3 次，实际 {calls['n']}"
    assert fake.t == 6.0, f"退避应为 2s+4s，实际推进 {fake.t}s"


def test_slow_first_attempt_does_not_eat_retry_budget(monkeypatch):
    """首次 200s 才失败，仍应有重试机会；重试耗时只从首次失败后算。"""
    fake = FakeTime()
    monkeypatch.setattr(generator, "time", fake)
    calls = {"n": 0}

    def slow_fail_then_ok(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            fake.t += 200
            raise LLMError("超时", kind="timeout")
        return _out(2)

    monkeypatch.setattr(generator, "_run_batches_once", slow_fail_then_ok)
    out = _call()
    assert calls["n"] == 2
    assert out["meta"]["attempts_total"] == 2
    assert out["meta"]["first_ms"] == 200_000, out["meta"]
    assert out["meta"]["retry_ms"] == 2_000, out["meta"]
    assert out["meta"]["budget_exceeded"] is False


def test_retry_budget_stops_early(monkeypatch):
    """首次失败后重试已耗 190s（>180s 预算）→ 不再尝试第三次。"""
    fake = FakeTime()
    monkeypatch.setattr(generator, "time", fake)
    calls = {"n": 0}

    def fail_slow(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            fake.t += 190
        raise LLMError("上游抖动", kind="upstream_5xx")

    monkeypatch.setattr(generator, "_run_batches_once", fail_slow)
    try:
        _call()
        raise AssertionError("应当抛出 LLMError")
    except LLMError:
        pass
    assert calls["n"] == 2, f"预算耗尽后不应再试，实际 {calls['n']} 次"


def test_empty_result_is_retried(monkeypatch):
    fake = FakeTime()
    monkeypatch.setattr(generator, "time", fake)
    calls = {"n": 0}

    def empty_then_ok(*a, **kw):
        calls["n"] += 1
        return _out(0) if calls["n"] == 1 else _out(1)

    monkeypatch.setattr(generator, "_run_batches_once", empty_then_ok)
    out = _call()
    assert calls["n"] == 2 and len(out["cases"]) == 1


def test_login_hint():
    login_text = "POST /auth/login JSON {username,password}，失败 401"
    assert "测试数据" in generator._login_hint(login_text, "")
    assert generator._login_hint(login_text, "username=demo\npassword=demo123") == ""
    assert generator._login_hint("GET /products 列表分页", "") == ""
