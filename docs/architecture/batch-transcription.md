# Batch transcription and recording-file ownership

The CLI and Qt UI share a synchronous use case instead of making headless callers construct
QObject workers. The boundaries are:

- `transcription/client.py`: Soniox HTTP requests, authentication headers and status polling.
  Polling uses elapsed monotonic time; it never publishes local transcript files.
- `transcription/service.py`: options, upload/resume/translation orchestration, rendering and
  atomic publication. It accepts a progress callback and an injectable client, and imports no Qt.
- `transcription/soniox.py`: the Qt adapter. It converts service progress, return values and
  exceptions into signals; thread ownership remains with `ui/processing.py`.
- `transcription/cli.py`: argument/result formatting and headless credential lookup. JSON keys,
  exit codes, dry-run behavior, no-clobber output and provider-error redaction remain stable.
- `transcription/jobs.py`: process-shared locks and checkpoint schema validation. Both recovery
  and recording-list status use the same parser. Unknown versions, invalid field types and
  polling stages with missing provider IDs are rejected before network work begins.

`TranscriptionOptions.from_config` owns language-hint and automatic-language rules for both
entry points. The CLI deliberately disables translation; GUI recovery of a translated job
still requires matching settings. Version-1 checkpoints and existing transcripts remain
compatible. A submission whose response was lost remains blocked for manual provider review.

Transcript publication is the success commit point. If writing the final completed checkpoint
fails after publication, the operation still succeeds: the earlier checkpoint retains remote
IDs, and another invocation preserves/skips the existing transcript.

A finished job in which Soniox found no speech is a result, not a failure: the checkpoint gets
the final stage `empty`, the lock is discarded and `EmptyTranscript` is raised. Another
invocation raises it again without any provider call, so no retry pays for the same job;
deleting the `.transcription.json` allows a new job. The CLI exits with status `empty`. The GUI
worker reports a completion without output, so no error dialog opens: the row shows the neutral
chip No speech without an action, and the status bar says "No speech found". Other readers of the
recording folder take the stage as the final outcome. An empty
translation of a nonempty original stays an error.

## File operations

`RecordingManager` owns move, rename and delete, including every sidecar in
`SIDECAR_SUFFIXES`. UI code selects paths and presents errors. It does not move sidecars itself.
All mutations acquire the same recording lock used by GUI and CLI transcription; transfers
hold both source and destination locks until audio and sidecars have moved together.

Transfers preflight every destination, including orphan sidecars and dangling symlinks, so
another recording's transcript/recovery state is never intentionally overwritten. An ordinary
transfer failure rolls back completed file moves while locks remain held. If rollback also
fails, the error names the remaining destination paths for recovery. This is not a multi-file
transaction across a machine crash or filesystem failure.

A `.transcription.lock` file is removed only after the work it protected is final: a delete, a
completed move, or a published transcript (`TranscriptionJob.discard_lock`). A process that
still holds the old inode then finds no recording or an existing transcript, so it has nothing
left to do. A failed transcription keeps its lock file for the retry. Never unlink a lock while
work depends on it, and never use its mere existence as evidence that a job is running. The
kernel releases ownership when its process exits. On Windows a lock another process holds open
cannot be removed and stays until the next discard. Legacy `.md.transcribing` markers retain
their manual-review behavior.

Final files are published with a hard link, which never overwrites. FAT32, exFAT, cloud drives
and some network shares have no hard links; there `atomic_files.publish_new` renames instead,
after checking that the target does not exist.

## Validation

The existing provider-mocked CLI, Qt-worker, queue, recovery, translation and sidecar tests
characterize the shared behavior. Additional regression cases deny all PyQt6 imports while
running both CLI dry-run and successful transcription, reject malformed checkpoints without
network work, inject a failed final status write, refuse mutations under active source or
destination locks, and restore files after an injected sidecar-transfer failure. No real
provider upload, new audio capture or user-file mutation is required for these checks.
