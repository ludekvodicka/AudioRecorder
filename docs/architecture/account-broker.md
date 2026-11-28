# Account broker for summary runs

## Decision

**Clean up with AI** starts the `claude` CLI on the default login. A user with several Claude
logins on one machine can name an outside program, an account broker, that picks the login of
each summary run. The owner asked for this on 2026-11-19 together with the other Claude-using
tools; the public app must work unchanged without any broker, so the broker is one optional
setting and the code names no broker product.

The broker contract (the command and its version 1 answer) belongs to the program that answers
it: [Jamat, `docs/architecture/account-broker.md`](https://github.com/ludekvodicka/jamat).
This topic states only what Meeting Recorder does with it.

## Behavior and entry points

- **Setting.** `account_broker_command` in `config.json`, a string, empty by default
  (`config.py` `DEFAULTS`; `validated_config` turns any other type into an empty string). It is
  not in the Settings dialog, like `summary_prompt`.
- **Call site.** `MainWindow.queue_summary` hands the value to `CleanupWorker`, used by the UI
  and by the local API `POST /v1/recordings/summarize`. `CleanupWorker.run` builds the child
  environment as before, removes `SONIOX_API_KEY`, then calls
  `account_broker.prepare(environment, command, "MeetingRecorder", "background")`, which returns
  the child environment and the answer's report command.
- **Usage report** (2026-11-21). The summary run uses `claude -p --output-format json`;
  `_parse_result` reads `result`, `is_error` and `modelUsage`, and output that is no result object
  is read as plain text. When the answer carried a non-empty `reportCommand` and the result has a
  non-empty `modelUsage`, `account_broker.report` runs that command through the OS shell with the
  result JSON on stdin and a 10 s timeout, also for a failed run, because it spent tokens. A
  report that is not `{"ok": true, "value": {"recorded": true}}` is logged once as
  `usage report: <cause>` and changes nothing about the summary.
- **Flow** (`transcription/account_broker.py`). An empty or blank command returns the
  environment unchanged and starts nothing. Otherwise `{caller}` and `{purpose}` are replaced; a
  remaining `{name}` token is no answer. The line runs through the OS shell (a `.cmd` target
  needs one) with stdin closed, stderr discarded and a 10 s timeout; stdout is read as UTF-8
  JSON. The answer is used only when `ok` is `true`, `value.brokerVersion` is the integer 1,
  `value.account.label` is a string, `value.env.set` maps strings to strings and
  `value.env.unset` is a list of strings. The child environment is a copy with every `unset`
  name deleted and every `set` pair assigned. `reason` and `fallback` are not read: a fallback
  answer is applied like any other.
- **Reuse.** An answer is kept per caller and purpose for its `reuseSeconds` (monotonic clock).
  No answer is never kept, so the next summary asks again.
- **Log.** `account broker: <label>` at info level or `account broker: no answer (<cause>)` at
  warning level, written only when it differs from the last line of the process. Logging is off
  unless `AUDIORECORDER_LOG` is set.

## Constraints and trade-offs

- **Timeout ends the whole tree.** The shell may start the broker as a grandchild that keeps
  stdout open. On Windows the process starts with `CREATE_NO_WINDOW` and a timeout runs
  `taskkill /F /T`; on macOS and Linux it starts in its own session and a timeout kills its
  process group. Without this the worker thread would wait on the open pipe.
- **No console window.** `CREATE_NO_WINDOW` keeps the shell and a console broker invisible in
  the windowed build; the flag exists only on Windows.
- **No retry on another login.** A usage limit during a summary fails that summary, as before.

## Verification

`tests/test_account_broker.py` runs a real fake broker through the shell (answer, Main answer,
reuse, unknown placeholder, exit 2, non-JSON, `brokerVersion: 2`, bad `env`, timeout, start
failure, the macOS and Linux start options, the report command of an answer, a recorded report
receiving the result JSON, and a report that is not recorded, exits 2, prints no JSON or times
out). `tests/test_cleanup.py` checks that an empty setting keeps today's environment, that an
answer reaches the `claude` call, that `--output-format json` is passed, and that a run's usage
is reported, also for a failed run, and not without usage or without a report command.
`tests/test_config.py` checks the default and the type check.
