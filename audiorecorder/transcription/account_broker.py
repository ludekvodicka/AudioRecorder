"""Optional account broker for Claude runs.

The setting is one command line with the placeholders {caller} and {purpose}. Before a
Claude run the line is run through the OS shell, and its stdout names the account to use
and the change to the environment of the `claude` process. After the run, an answer's
report command receives the run's result JSON, so the broker can count its tokens. An
empty setting calls nothing, and any failure leaves the run as it would be without a setting.

Behavior and limits: docs/architecture/account-broker.md.
"""

import contextlib
import json
import logging
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time

log = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10
_PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")

_lock = threading.Lock()
_cache = {}
_last_line = None


def prepare(base, command, caller, purpose):
    """The environment for a `claude` child and the answer's report command.

    The environment is `base` changed by the broker's answer, or `base` itself when the
    setting is empty or the broker gives no answer. The report command is None unless the
    answer carries a non-empty `reportCommand`."""
    if not command or not command.strip():
        return base, None
    answer, cause = _answer(command, caller, purpose)
    if answer is None:
        _log(f"account broker: no answer ({cause})", logging.WARNING)
        return base, None
    _log(f"account broker: {answer['account']['label']}", logging.INFO)
    environment = dict(base)
    for name in answer["env"]["unset"]:
        environment.pop(name, None)
    environment.update(answer["env"]["set"])
    report_command = answer.get("reportCommand")
    valid_report = (
        report_command if isinstance(report_command, str) and report_command else None
    )
    return environment, valid_report


def report(report_command, result_json):
    """Hands one run's result JSON to the answer's report command on stdin. Never raises:
    a failure changes nothing about the run and is logged once."""
    cause = _report(report_command, result_json)
    if cause is not None:
        _log(f"usage report: {cause}", logging.WARNING)


def _report(report_command, result_json):
    try:
        process = subprocess.Popen(
            report_command, shell=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, **_hidden_detached(),
        )
    except OSError as error:
        return f"start failed: {error}"
    try:
        stdout, _ = process.communicate(result_json.encode("utf-8"), timeout=_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        return f"timeout after {_TIMEOUT_SECONDS} s"
    if process.returncode != 0:
        return f"exit code {process.returncode}"
    try:
        document = json.loads(stdout.decode("utf-8"))
    except ValueError:
        return "unreadable answer"
    is_ok = isinstance(document, dict) and document.get("ok") is True
    value = document.get("value") if is_ok else None
    if not isinstance(value, dict):
        return "unreadable answer"
    if value.get("recorded") is not True:
        return f"not recorded ({value.get('reason')})"
    return None


def _answer(command, caller, purpose):
    key = (caller, purpose)
    with _lock:
        kept = _cache.get(key)
        if kept is not None and time.monotonic() < kept[0]:
            return kept[1], None
    line = command.replace("{caller}", caller).replace("{purpose}", purpose)
    unknown = _PLACEHOLDER.search(line)
    if unknown:
        return None, f"unknown placeholder {unknown.group(0)}"
    try:
        process = subprocess.Popen(
            line, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, **_hidden_detached(),
        )
    except OSError as error:
        return None, f"start failed: {error}"
    try:
        stdout, _ = process.communicate(timeout=_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        return None, f"timeout after {_TIMEOUT_SECONDS} s"
    if process.returncode != 0:
        return None, f"exit code {process.returncode}"
    try:
        document = json.loads(stdout.decode("utf-8"))
    except ValueError:
        return None, "unreadable answer"
    answer = document.get("value") if isinstance(document, dict) else None
    if not (isinstance(document, dict) and document.get("ok") is True and _readable(answer)):
        return None, "unreadable answer"
    reuse = answer.get("reuseSeconds")
    if type(reuse) in (int, float) and math.isfinite(reuse) and reuse > 0:
        with _lock:
            _cache[key] = (time.monotonic() + reuse, answer)
    return answer, None


def _readable(answer):
    if not isinstance(answer, dict):
        return False
    version = answer.get("brokerVersion")
    if type(version) is not int or version != 1:
        return False
    account, env = answer.get("account"), answer.get("env")
    if not isinstance(account, dict) or not isinstance(account.get("label"), str):
        return False
    if not isinstance(env, dict):
        return False
    pairs, names = env.get("set"), env.get("unset")
    return (
        isinstance(pairs, dict)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in pairs.items())
        and isinstance(names, list)
        and all(isinstance(name, str) for name in names)
    )


def _hidden_detached():
    # The shell starts the broker, which may start more processes; a timeout has to end
    # them all, so they share a process group (POSIX) or are ended as a tree (Windows).
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def _kill_tree(process):
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    # A grandchild that escaped the kill may still hold stdout; never read it again.
    process.stdout.close()


def _log(line, level):
    global _last_line
    with _lock:
        if line == _last_line:
            return
        _last_line = line
    log.log(level, "%s", line)
