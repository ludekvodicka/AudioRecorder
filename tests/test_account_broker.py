import json
import logging
import subprocess
import sys

import pytest

from audiorecorder.transcription import account_broker

_FAKE = r'''
import json, pathlib, sys, time
with open(sys.argv[1], "a") as calls:
    calls.write(" ".join(sys.argv[2:]) + "\n")
mode = pathlib.Path(sys.argv[1] + ".mode").read_text()
if mode == "sleep":
    time.sleep(30)
if mode == "exit2":
    sys.exit(2)
if mode == "text":
    print("not json")
    sys.exit(0)
if mode == "report":
    pathlib.Path(sys.argv[1] + ".stdin").write_bytes(sys.stdin.buffer.read())
answer = json.loads(pathlib.Path(sys.argv[1] + ".answer").read_text(encoding="utf-8"))
line = json.dumps({"ok": True, "value": answer}, ensure_ascii=False)
sys.stdout.buffer.write(line.encode("utf-8"))
'''

ACCOUNT = {
    "brokerVersion": 1,
    "provider": "claude",
    "account": {"id": "prace-1", "label": "Práce", "identityKey": None, "tier": None},
    "env": {
        "set": {"CLAUDE_CONFIG_DIR": "C:\\profiles\\prace-1"},
        "unset": ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"],
    },
    "fallback": False,
    "reason": "chosen",
    "reuseSeconds": 300,
}
MAIN = {
    **ACCOUNT,
    "account": {"id": "main", "label": "Main", "identityKey": None, "tier": None},
    "env": {"set": {}, "unset": ["CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY",
                                 "CLAUDE_CODE_OAUTH_TOKEN"]},
    "fallback": True,
    "reason": "jamat-unavailable",
    "reuseSeconds": 60,
}


def _env(*args):
    return account_broker.prepare(*args)[0]


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setattr(account_broker, "_cache", {})
    monkeypatch.setattr(account_broker, "_last_line", None)


class Fake:
    def __init__(self, directory):
        script = directory / "broker.py"
        script.write_text(_FAKE, encoding="utf-8")
        self.calls = directory / "calls.txt"
        self.command = f'"{sys.executable}" "{script}" "{self.calls}" {{caller}} {{purpose}}'
        self.answer(ACCOUNT)

    def answer(self, value, mode="answer"):
        (self.calls.parent / "calls.txt.answer").write_text(json.dumps(value), encoding="utf-8")
        (self.calls.parent / "calls.txt.mode").write_text(mode, encoding="utf-8")

    def started(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def stdin(self):
        return (self.calls.parent / "calls.txt.stdin").read_text(encoding="utf-8")


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path)


def test_empty_command_returns_the_base_and_starts_nothing(monkeypatch):
    monkeypatch.setattr(
        account_broker.subprocess, "Popen", lambda *a, **k: pytest.fail("broker started")
    )
    base = {"PATH": "x", "CLAUDE_CONFIG_DIR": "inherited"}

    assert _env(base, "", "MeetingRecorder", "background") is base
    assert _env(base, "   ", "MeetingRecorder", "background") is base


def test_an_account_answer_sets_the_profile_and_passes_caller_and_purpose(fake, caplog):
    caplog.set_level(logging.INFO, logger=account_broker.__name__)
    base = {"PATH": "x", "ANTHROPIC_API_KEY": "key"}

    env = _env(base, fake.command, "MeetingRecorder", "background")

    assert env == {"PATH": "x", "CLAUDE_CONFIG_DIR": "C:\\profiles\\prace-1"}
    assert base == {"PATH": "x", "ANTHROPIC_API_KEY": "key"}
    assert fake.started() == ["MeetingRecorder background"]
    assert caplog.messages == ["account broker: Práce"]


def test_a_main_answer_removes_an_inherited_profile(fake):
    fake.answer(MAIN)

    env = _env(
        {"PATH": "x", "CLAUDE_CONFIG_DIR": "inherited"}, fake.command, "M", "background"
    )

    assert env == {"PATH": "x"}


def test_answers_are_reused_for_their_reuse_seconds(fake, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(account_broker.time, "monotonic", lambda: now[0])

    _env({}, fake.command, "MeetingRecorder", "background")
    now[0] += 299
    _env({}, fake.command, "MeetingRecorder", "background")
    assert len(fake.started()) == 1

    now[0] += 2
    _env({}, fake.command, "MeetingRecorder", "background")
    assert len(fake.started()) == 2


@pytest.mark.parametrize(
    "setup,cause",
    [
        (lambda f: setattr(f, "command", f.command + " {model}"), "unknown placeholder {model}"),
        (lambda f: f.answer(ACCOUNT, mode="exit2"), "exit code 2"),
        (lambda f: f.answer(ACCOUNT, mode="text"), "unreadable answer"),
        (lambda f: f.answer({**ACCOUNT, "brokerVersion": 2}), "unreadable answer"),
        (lambda f: f.answer({**ACCOUNT, "env": {"set": {"A": 1}, "unset": []}}),
         "unreadable answer"),
        (lambda f: f.answer(ACCOUNT, mode="sleep"), "timeout after 3 s"),
    ],
)
def test_no_answer_leaves_the_environment_and_logs_one_line(
    fake, monkeypatch, caplog, setup, cause
):
    if cause.startswith("timeout"):
        # Short enough for a test, long enough for an interpreter start on a busy machine.
        monkeypatch.setattr(account_broker, "_TIMEOUT_SECONDS", 3)
    caplog.set_level(logging.INFO, logger=account_broker.__name__)
    setup(fake)
    base = {"PATH": "x", "CLAUDE_CONFIG_DIR": "inherited"}

    first = _env(base, fake.command, "MeetingRecorder", "background")
    second = _env(base, fake.command, "MeetingRecorder", "background")

    assert first is base and second is base
    assert caplog.messages == [f"account broker: no answer ({cause})"]


def test_a_start_failure_is_no_answer(monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise OSError("no shell")

    monkeypatch.setattr(account_broker.subprocess, "Popen", refuse)
    base = {"PATH": "x"}

    assert _env(base, "broker {caller}", "M", "background") is base
    assert "start failed" in caplog.messages[0]


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_other_platforms_start_without_a_windows_flag(monkeypatch, platform):
    monkeypatch.setattr(account_broker.sys, "platform", platform)
    started = {}

    def popen(line, **kwargs):
        started.update(kwargs, line=line)
        raise OSError("stop here")

    monkeypatch.setattr(account_broker.subprocess, "Popen", popen)

    _env({}, "broker {caller} {purpose}", "MeetingRecorder", "background")

    assert started["line"] == "broker MeetingRecorder background"
    assert started["shell"] is True
    assert started["stdin"] is subprocess.DEVNULL
    assert "startupinfo" not in started and "creationflags" not in started
    assert started["start_new_session"] is True


def test_the_answer_hands_over_its_report_command(fake):
    fake.answer({**ACCOUNT, "reportCommand": "broker report --caller MeetingRecorder"})

    env, report_command = account_broker.prepare({}, fake.command, "MeetingRecorder", "background")

    assert env == {"CLAUDE_CONFIG_DIR": "C:\\profiles\\prace-1"}
    assert report_command == "broker report --caller MeetingRecorder"


def test_an_answer_without_a_report_command_or_no_answer_hands_over_none(fake):
    assert account_broker.prepare({}, fake.command, "MeetingRecorder", "background")[1] is None
    assert account_broker.prepare({}, "", "MeetingRecorder", "background")[1] is None


def test_a_recorded_report_receives_the_result_json_and_logs_nothing(fake, caplog):
    caplog.set_level(logging.INFO, logger=account_broker.__name__)
    fake.answer({"recorded": True}, mode="report")
    result = json.dumps(
        {"type": "result", "result": "Shrnutí", "modelUsage": {"m": {"inputTokens": 1}}},
        ensure_ascii=False,
    )

    account_broker.report(fake.command, result)

    assert fake.stdin() == result
    assert caplog.messages == []


@pytest.mark.parametrize(
    "value,mode,cause",
    [
        (
            {"recorded": False, "reason": "jamat-unavailable"},
            "report",
            "not recorded (jamat-unavailable)",
        ),
        ({}, "exit2", "exit code 2"),
        ({}, "text", "unreadable answer"),
        ({}, "sleep", "timeout after 3 s"),
    ],
)
def test_a_failed_report_logs_one_line_and_never_raises(
    fake, monkeypatch, caplog, value, mode, cause
):
    monkeypatch.setattr(account_broker, "_TIMEOUT_SECONDS", 3)
    caplog.set_level(logging.INFO, logger=account_broker.__name__)
    fake.answer(value, mode=mode)

    account_broker.report(fake.command, "{}")
    account_broker.report(fake.command, "{}")

    assert caplog.messages == [f"usage report: {cause}"]
