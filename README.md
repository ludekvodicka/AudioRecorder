# Meeting Recorder

[![CI](https://github.com/ludekvodicka/MeetingRecorder/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ludekvodicka/MeetingRecorder/actions/workflows/ci.yml)
[![Release build](https://github.com/ludekvodicka/MeetingRecorder/actions/workflows/release.yml/badge.svg)](https://github.com/ludekvodicka/MeetingRecorder/actions/workflows/release.yml)
[![Latest release](https://img.shields.io/github/v/release/ludekvodicka/MeetingRecorder)](https://github.com/ludekvodicka/MeetingRecorder/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/ludekvodicka/MeetingRecorder/total)](https://github.com/ludekvodicka/MeetingRecorder/releases)
[![License](https://img.shields.io/github/license/ludekvodicka/MeetingRecorder)](LICENSE)

A desktop application that records a call from both sides at once: what comes out of your
speakers and what goes into your microphone, mixed into one file. Afterwards it sends the
recording to [Soniox](https://soniox.com) for a transcript with speaker labels and timestamps,
and can hand that transcript to the Claude CLI for a summary. During a call it can show live
translated subtitles or a live transcript labelled by speaker, and on Windows it can keep a
snapshot of each slide or shared screen in a Meet or Teams web call. Between calls it does
push-to-talk dictation into any application. An AI agent such as Claude Code or Codex can
drive it through a local API and the bundled agent skill.

Written for Google Meet, Teams and Zoom calls in Czech and English. It runs on Windows, macOS
and Linux; the [support table](#what-works-where) lists the platform differences.

![The main window: the recorder card and the library](docs/screenshots/main-window.png)

- [What it does](#what-it-does)
- [Settings](#settings)
- [What works where](#what-works-where)
- [Install](#install) · [Updates](#updates) · [Set it up](#set-it-up)
- [Headless transcription](#headless-transcription)
- [Control it from an AI agent or a script](#control-it-from-an-ai-agent-or-a-script)
- [Your data stays on your machine](#your-data-stays-on-your-machine)
- [Build from source](#build-from-source)

## What it does

### Records both sides of a call

Press **Record**. The system output and the microphone are captured as two separate tracks
and mixed into one M4A when you stop, each with its own volume. While a recording runs, the
card at the top turns red and shows a pulsing **REC** mark, the elapsed time and two level
meters with the device names, so you can tell at a glance that the right devices are live.

**Mute mic** silences your microphone track without stopping the recording; the card then
shows **Mic muted** and the microphone meter goes flat. A recording without a system audio
source is saved as microphone-only, and the card says so instead of pretending it captured
the call.

On Windows the system track follows the call to whatever output it plays on. When Meet in
your browser plays into Bluetooth headphones while Windows still uses the speakers, the
recording switches to the headphones within about 5 seconds, and the system meter shows the
new device. The system track also keeps time with the microphone through silent stretches,
so both sides stay aligned in the saved recording. See
[system audio follows the call](docs/architecture/output-following.md).

![A recording in progress](docs/screenshots/recording.png)

Capture starts and stops outside the GUI thread. Encoding runs in a bounded background queue,
so the next call can start while the previous one is still being saved. Validated audio is
published atomically. If capture cannot shut down cleanly, the card turns to **Stop failed**
with **Retry stop** and **Details**; the audio recorded so far stays on disk. Audio that a
crash or a log-off left behind is encoded at the next start. The audio is written to disk
while the call runs and is deleted only after the M4A is saved, so a crash during encoding
loses nothing. Live subtitles, live speaker lines and the meeting subject are also kept on
disk while recording, and the recovered recording gets them back.

![Stop failed, with Retry stop](docs/screenshots/stop-failed.png)

### Keeps a library of your recordings

There is no database. Each recording has its own folder in the output folder, named by its
start time and the meeting subject when the recorder saw one, for example
`2026-11-04 10-00-00 - Weekly sync`. The folder holds the `.m4a` and everything made from it,
with the same name: the transcript, the AI summary, live subtitles, the speaker transcript and
the slide snapshots. The list shows the recordings newest first. Each row shows the name, the
duration, the date, a status chip and icons for the files that exist: transcript, AI summary,
live subtitles, speaker transcript and slides. Click an icon to open that file; the Slides icon
opens the folder.

The subject comes from the title of the meeting window: Teams web shows it, a Meet tab shows only
the meeting code, so a Meet call gets a time-only name unless the meeting prompt named it.
Recordings saved by an older version directly in the output folder move into their own folder
at the next start.

Each row offers one action for its state:

| State | Chip | Action |
|---|---|---|
| New recording | Not transcribed | **Transcribe** |
| Interrupted Soniox job | Interrupted | **Resume** |
| Soniox found no speech | No speech | none; delete the `.transcription.json` to transcribe it again |
| Queued or running | Queued, Uploading audio, Transcribing… | none, the row shows progress |
| Done | Transcribed | **Open** the transcript |
| Failed | Failed, with **See details** | **Retry** |

The **⋯** menu holds **Clean up with AI…**, **Open folder**, **Copy folder name**,
**Move to folder…** and **Delete…**. Copy folder name puts the folder name on the clipboard.
Move moves the whole folder. Delete asks first, removes the recording with all its side files
and slides, and removes the folder when nothing else is in it.
A recording that is queued or being processed cannot be moved or deleted until its job ends.
**Add** (the file icon in the header) copies existing audio files (m4a, mp3, wav, ogg, flac,
wma, aac) into the library.

![The menu of a recording](docs/screenshots/recording-menu.png)

The play button plays a recording inside its row, with a seek bar. A recording that has just
been saved flashes briefly so you can find it.

![Playback inside the row](docs/screenshots/playback.png)

### Transcribes

**Transcribe** sends one recording to Soniox, which identifies the language, splits the text
by speaker and timestamps it. The result is saved beside the recording as a `.md` file. If
translation is on and the call turns out to be in another language than the one you set, you
get both: the translation first, the original underneath. Jobs run one at a time in a queue,
and an interrupted job can be resumed instead of paid for twice (see
[Headless transcription](#headless-transcription) for the recovery rules).

### Summarizes

If the [Claude CLI](https://claude.com/claude-code) is installed, **Clean up with AI…** asks it
to read the transcript and write a summary beside it as `.summary.md`. It asks before it
overwrites an existing summary. The prompt is the `summary_prompt` value in the configuration
file, so you can ask for any shape of summary. Without the CLI the action reports that plainly
and nothing else breaks.

With several Claude logins on one machine, an account broker can pick the login for each
summary. Put its command line in `account_broker_command` in the configuration file, with the
placeholders `{caller}` (filled with `MeetingRecorder`) and `{purpose}` (filled with
`background`); quotes inside the JSON string are written `\"`. Before each summary the app
runs that line through the system shell and starts `claude` with the environment the answer
names; it reuses an answer for the time the answer states. While the value is empty nothing
runs, and a broker that fails, times out after 10 seconds or prints something unreadable
leaves the summary on the default login. With `AUDIORECORDER_LOG=info` the log shows
`account broker: <account>` or the reason there was no answer. For example, [Jamat](https://github.com/ludekvodicka/jamat) shows the line to copy in
Tools > Usage > Callers:

```text
node "<home>/.claude/skills/appjamat-v3/scripts/jamat-v3.mjs" --config-identity <id> --channel <channel> accounts pick --caller {caller} --purpose {purpose}
```

### Subtitles a call as it happens

Switch on **Translate** and, while a recording runs, what the other side says appears in a
live panel above the library, newest line at the top: the original in grey, the translation
into your target language below it. The sentence still being spoken sits in a dashed box
above the finished lines. A sentence already in your target language is shown once. What the
subtitles showed is kept beside the recording as `.live.md`, and the recording itself is
transcribed afterwards as usual.

![Live subtitles during a recording](docs/screenshots/live-subtitles.png)

### Labels speakers live

Switch on **Speakers** to send the microphone and the system audio through separate realtime
streams. Your speech is labelled **Me**, the other side is told apart as **Remote 1**,
**Remote 2** and so on, each in its own colour. **Name speakers** maps the remote labels to
participant names; the mapping applies to new lines and to the complete call. After the M4A is
saved, the call is written as `.speakers.md` and structured `.speakers.json`. Live labels are
an aid during the call; the batch transcription afterwards is more accurate.

![Live speaker labels](docs/screenshots/live-speakers.png)

### Keeps the slides

Switch on **Slides** to keep what was shown on screen during a Google Meet or Teams call in
Chrome, Brave or Edge: presented slides, a shared screen or document, and who was in the call.
It is not a screen video. Every 5 seconds of a recording the app takes a still picture of the
browser window whose active tab is the meeting, also when another window covers it, compares
it with what it already kept, and saves only what is new. A one-hour presentation gives a
folder of its slides, not 700 nearly identical pictures. Everything stays on your computer:
nothing is uploaded and the selection runs locally, without AI.

![Slides on during a recording: the blue Slides button and the card line with the number saved](docs/screenshots/slides.png)

What it sorts each picture into:

- **Slides or a shared screen**: kept whenever the picture is new and has settled. A slide
  shown again is not kept twice, and moving camera tiles beside the slide are left out of the
  comparison. Content has to stay for about 5 to 10 seconds to be kept.
- **Only people** (camera tiles or avatars): one snapshot when such a phase starts, and another
  only when the people change, for example when somebody joins.

The meeting window does not have to be full screen, but it must not be minimized, and the
meeting has to be the tab that is shown in its window. The recorder card shows the state under
the recording line: waiting for a Meet or Teams window, watching the meeting with the number
saved, or stopped with the reason. Whatever happens to slide capture, the audio recording goes
on.

After the M4A is saved, the snapshots sit in the recording's folder: JPEG files named by order
and time in the recording, and a `slides.md` that lists them with their times. The Slides icon
on the row opens the folder. Snapshots of an interrupted recording are recovered with its audio
at the next start.

A recording folder with slides looks like this:

```text
2026-11-04 10-00-00 - Weekly sync with design\
    2026-11-04 10-00-00 - Weekly sync with design.m4a
    2026-11-04 10-00-00 - Weekly sync with design.md          (transcript)
    2026-11-04 10-00-00 - Weekly sync with design.summary.md  (AI summary)
    0001 00-00-05.jpg    (people at the start)
    0002 00-02-10.jpg    (first slide, 2 min 10 s into the recording)
    0003 00-03-40.jpg
    slides.md            (every snapshot with its time)
```

Switching Slides on during a recording starts capture at once; switching it off stops it and
keeps what was saved. Slides uses no paid service, so its button turns blue instead of violet
and the cost strip ignores it. It is off by default. It works on Windows only for now; on macOS
and Linux the button is disabled.

**Settings → Slides** sets how often a picture is taken and how much has to change before a
new one is kept. The **(i)** beside each value explains it. **OK** applies the values at once,
also to a recording that is running. Lower **New slide when changed** (for example to 0.5 %)
when somebody types into a shared chart or document and every step should be kept; raise it
when small changes such as notifications or a scrolling chat give too many snapshots. See
[slide snapshots architecture](docs/architecture/slide-snapshots.md).

![Settings, Slides tab](docs/screenshots/settings-slides.png)

### Shows what costs money

Translate, Speakers and Dictation use paid Soniox realtime minutes, so the window always shows
them. A switched-on function turns its button violet, and a violet strip under the header says
what it means right now:

- **Armed for next recording**: Translate or Speakers will start with the next recording.
- **Live, billing now**: a recording runs with live functions, with the number of realtime
  sessions.
- **Dictation on**: each dictation uses realtime minutes.

Switching a function off ends its session immediately, mid-recording included. All three are
off by default.

### Dictates into any application

Switch on **Dictation**, then hold **Ctrl+Space** anywhere and speak: the text is transcribed
live through Soniox and pasted where your caret is when you let go. **Ctrl+Shift+Space**
translates as it goes. The recorder card shows the shortcuts, the text being heard and the last
paste; a small pill at the bottom of the screen shows that it is listening. Your clipboard is
put back afterwards. Dictation and recording do not run at the same time.

![Dictation](docs/screenshots/dictation.png)

### Offers to record when a meeting starts

With meeting detection on, Meeting Recorder offers a recording when a call appears:

- **Browser meetings** on Windows and macOS: Google Meet, Zoom Web and Teams Web in Brave and
  Chrome, through [Browser Agent](https://github.com/ludekvodicka/BrowserAgentExtension).
  Install it from its release (an extension plus a small native host, registered once with
  `browser-agent-host install`), enable **Agent access** and the wanted **Meetings** tools in
  each browser profile. Meeting Recorder asks every 15 seconds over a local OS channel.
  See [browser detection architecture](docs/architecture/browser-agent-meetings.md).
- **Native apps on macOS**: stable Teams, Zoom, Webex and Slack Huddle windows. Modern Teams is
  also recognized from changes to its local media files' metadata; the detector reads no call
  logs, messages or meeting content.
- **macOS Calendar**, a separate opt-in for imminent events with attendees or a conference link.

The prompt is a small window that stays on top. It names the app and the meeting and says
when a live function will add cost. These signals only offer a recording; they never start or
stop one by themselves.

![Meeting detected](docs/screenshots/meeting-prompt.png)

On macOS, qualified Teams and Zoom calls can also start and stop a recording automatically,
after a visible countdown that you can cancel. This is opt-in and needs Accessibility access,
a supervised test and an approval of the tested app version, see
[native lifecycle notes](docs/native-lifecycle.md) and
[the real-call checklist](docs/native-call-test-checklist.md). Approval expires when the app
version or the matcher changes. Unknown or hidden call controls never stop a recording.

![Automatic start](docs/screenshots/meeting-prompt-automatic.png)
![Automation countdown](docs/screenshots/automation-countdown.png)

On macOS, closing the main window keeps Meeting Recorder in the menu bar so detection stays
available: its menu starts or stops a recording and opens the app. Prompts can use native
notifications with actions, with the in-app windows as fallback.

### Records calls by itself on Windows

With **Record calls automatically, without asking** on, a call starts a recording at once,
with no prompt and no countdown. Windows records which program holds the microphone, the
information behind the microphone icon in the taskbar. A call is:

- Teams (new or classic), Zoom, Webex or Slack desktop holding the microphone, or
- a browser (Brave, Chrome, Edge, Firefox) holding the microphone while a Meet or Teams web
  window is open. After that, the browser's hold alone keeps the call, so you can switch tabs.

With **Stop and save the recording when the call ends** on, the recording is saved once the
call has released the microphone for 30 seconds, also a recording you started yourself.
Stopping a recording by hand during the call is respected: the same call does not start it
again. Every change the watch sees is written to `call-detection.log` in the settings folder
(program names, no titles). See [automatic call recording](docs/architecture/automatic-call-recording.md).

### Asks to stop when the call ends

When the Meet or Teams web window of a running recording is gone for 30 seconds, a small window
on top asks **The call seems to have ended**, with **Stop and save** and **Keep recording**. It
only asks; the recording never stops on this by itself. On Windows the end of the call is the
release of the microphone instead, and with automatic stop on it saves without asking. Keep recording means no further
question until the meeting window is back and gone again. The window closes by itself when the
meeting comes back. A minimized meeting window still counts as the call. On Windows this works
for Meet and Teams web in Chrome, Brave and Edge; with meeting detection on, every meeting that
detection reports counts too. See [call end prompt](docs/architecture/call-end-prompt.md).

![The call seems to have ended](docs/screenshots/call-end-prompt.png)

### Follows your light or dark theme

The window follows the operating system's colour scheme.

![Light theme](docs/screenshots/light-theme.png)

### Takes commands from an AI agent

Ask Claude Code or Codex to "record this call" or "stop the recording and transcribe it". Once
you allow the local API in **Settings > AI agents** and install the bundled skill, the agent can
start the app, record, mute, transcribe, summarize and organize recordings, and read the
transcript files it gets back. The API listens on `127.0.0.1` only and needs a token. See
[Control it from an AI agent or a script](#control-it-from-an-ai-agent-or-a-script).

![Settings, AI agents tab](docs/screenshots/settings-ai-agents.png)

## Settings

Open Settings with the gear icon. **OK** saves, **Cancel** discards. The General tab is what
you see on Windows and Linux; macOS adds the options shown further down.

![Settings, General tab](docs/screenshots/settings-general.png)

| Group | Setting | What it does |
|---|---|---|
| General | **Output folder** | Where recordings, transcripts and side files are saved. Default `~/MeetingRecorder`; an unchanged `~/AudioRecordings` of an older version is renamed to it at start |
| | **Record calls automatically, without asking** (Windows) | Starts a recording as soon as a call holds the microphone. Off by default |
| | **Stop and save the recording when the call ends** (Windows) | Saves the recording once the call has released the microphone for 30 seconds; off, the recorder asks |
| Meeting detection | **Show a recording prompt when a meeting is detected** | Turns on browser, native and calendar detection. Off by default |
| | **Browser agent** | Shows the connected browser profiles and their enabled meeting tools, or why it is not connected |
| | **Download**, **Extension folder** | The Browser Agent download page and, once installed, the local extension folder to load in the browser. Each has a copy button |
| Audio devices | **System audio source** | Default, None (microphone only), or a specific output or monitor source |
| | **Microphone** | Default or a specific microphone. Devices are remembered by name, so a replugged headset is found again |
| | **System volume**, **Mic volume** | Mix level of each track in the saved file, 0 to 200 % |
| Transcription | **Language** | Czech, English or Auto-detect: the language hint for transcripts, subtitles and dictation |
| | **Enable translation** | Adds a translation to the transcript |
| | **Target language** | English or Czech: the translation language for transcripts, subtitles and Ctrl+Shift+Space |
| Soniox API | **API key** | Stored in the operating system keyring. Leave it blank to keep the stored key; `SONIOX_API_KEY` in the environment overrides it |

On macOS, Settings adds automation, login and native call detection:

![Settings on macOS](docs/screenshots/settings-macos.png)

| Group | Setting | What it does |
|---|---|---|
| General | **Automatically start qualified native calls** | Starts a recording for an approved Teams or Zoom call after the start countdown |
| | **Automatically stop recordings started by automation** | Stops such a recording when the call ends, after the stop countdown |
| | **Transcribe each recording with Soniox when it is saved (paid)** | Starts **Transcribe** for every saved or recovered recording. Off by default. Without an API key the status bar says so |
| | **Start countdown**, **Stop countdown** | 5 to 120 seconds, default 5. The countdown window lets you cancel |
| | **Absence grace (advanced)** | How long the call controls may be missing before a stop counts, 15 to 180 seconds, default 45 |
| | **Meeting prompts** | Native macOS notifications or in-app windows |
| | **Login status**, **Launch at login** | Registers the app as a login item so detection is available after sign-in |
| Meeting detection | **Use macOS Calendar for scheduled meeting prompts** | Reads upcoming events with attendees or a conference link. Calendar access is asked for only after you turn this on |
| Native meeting detection | **Inspect native Teams/Zoom call controls** | Reads call-control names through Accessibility, not chat text or participants |
| | Supervised test, diagnostics export, version approval | The steps that qualify one app version for automatic start and stop |

The **Slides** tab sets when Slides keeps a snapshot (screenshot in
[Keeps the slides](#keeps-the-slides)). The **(i)** button beside each value
explains it on hover or click. **OK** applies the values at once, also to a recording that is
running. **Restore defaults** sets them back. A new sample is compared with each kept snapshot
on its own, not with an average of them, so many kept slides do not stop new ones.

| Setting | Default | What it does |
|---|---|---|
| **Sample every** | 5 s | How often the meeting window is grabbed and compared, 1 to 60 seconds |
| **New slide when changed** | 4 % | Share of the still part of the window that must differ from every kept snapshot. Lower it, for example to 0.5 %, to keep text typed into a shared chart or document |
| **Settled when changing under** | 2 % | A sample counts only when less than this share changed since the previous one |
| **Cell change level** | 6 levels | How much the brightness of one cell (1/48 x 1/27 of the window) must change to count |
| **Content when detail covers** | 12 % | Detailed still area that makes a view a slide or shared screen instead of a people view |
| **New people view when changed** | 15 % | Layout change that keeps another view of the people |

The **Readiness** tab checks what recording and detection need on this computer: notification
and microphone access, the Soniox credential, the last capture test and the native call-control
state. **Test Audio (3 seconds)** makes a short test recording; unattended automatic capture
needs one that passed for the current devices.

![Settings, Readiness tab](docs/screenshots/settings-readiness.png)

The **AI agents** tab allows the local API (off by default), shows its port, bearer token and
status, and installs the agent skill for Claude Code and Codex. See
[Control it from an AI agent or a script](#control-it-from-an-ai-agent-or-a-script).

Not in the dialog, only in the configuration file: `summary_prompt`, the instruction given to
the Claude CLI for **Clean up with AI**, and `account_broker_command`, the optional
[account broker](#summarizes) of that run. The Translate, Speakers and Slides buttons remember
their last state; Dictation starts off.

## What works where

The maintainer runs this on Windows. macOS and Linux are built by CI and exercised by the
automated tests, but nobody is using them daily, so treat them as community-supported and
please report what you find.

| | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Microphone recording | yes | yes, asks for permission | yes |
| System audio | yes, from the output the call plays on | native on macOS 13+; BlackHole fallback | needs a `.monitor` source, see below |
| Transcription and summaries | yes | yes | yes |
| Live subtitles (Translate) | yes | yes on macOS 13+ | only with a monitor source |
| Live speaker labels | yes | yes on macOS 13+ | only with a monitor source |
| Slide snapshots (Slides) | Meet and Teams web in Chrome, Brave, Edge | no | no |
| Native meeting popup | no | Teams, Zoom, Webex, Slack Huddles | no |
| Automatic start and stop | yes, from who holds the microphone | qualified Teams and Zoom versions | no |
| Browser meeting popup | Browser Agent (Brave/Chrome) | Browser Agent (Brave/Chrome) | not supported |
| Calendar meeting signal | no | opt-in through EventKit | no |
| Dictation hotkey | yes | yes, needs Accessibility permission | X11 only, not on Wayland |
| Paste after dictation | yes | yes, sends Cmd+V | X11, and needs `xclip` or `xsel` |
| Tested by the maintainer | yes | no | no |

**System audio.** Windows records an output device through WASAPI loopback: the default
output, or the device chosen as **System audio source**. During the recording it follows the
call: when the call app or browser plays on another device, for example headphones chosen in
Meet, the recording switches to that device within about 5 seconds. Without a known call
app, a device that stays silent for 15 seconds while you speak is replaced by the device that
plays. Each switch shows on the system meter and in `call-detection.log`. See
[system audio follows the call](docs/architecture/output-following.md). On macOS 13 or
newer, leaving the system source on **Default** uses ScreenCaptureKit and needs no virtual
audio device. The first recording asks for Screen & System Audio Recording permission; grant
it in System Settings > Privacy & Security and restart Meeting Recorder when macOS requests
that.

The explicit routed-input choices remain available:

- **Linux** - PulseAudio and pipewire-pulse create a `.monitor` source for every output. Pick
  the monitor of the output you are listening on. If it does not appear in the list, route the
  application to it with `pavucontrol` instead.
- **macOS 12 or an explicit compatibility setup** - install a virtual audio device such as
  [BlackHole](https://github.com/ExistentialAudio/BlackHole), create a multi-output device in
  Audio MIDI Setup that feeds both your speakers and BlackHole, then pick BlackHole here.

On Linux and macOS 12, without a routed system source the recording is microphone-only, and
the recorder card says so.

**Wayland.** No application can watch the keyboard globally on Wayland, so dictation is turned
off there and its button says why. Recording and transcription are unaffected.

## Install

Download the build for your platform from
[Releases](https://github.com/ludekvodicka/MeetingRecorder/releases).

Unless a release explicitly says it is notarized, its builds are unsigned. Check the SHA256
of your download against `SHA256SUMS.txt` in the same release before running it:

```sh
sha256sum Meeting-Recorder-0.10.0-x64.exe                    # Linux or Git Bash
shasum -a 256 Meeting-Recorder-0.10.0-arm64.dmg              # macOS
certutil -hashfile Meeting-Recorder-0.10.0-x64.exe SHA256    # Windows Command Prompt
```

- **Windows** - a single `.exe`, or the same executable in a `.zip`. SmartScreen will warn
  about an unknown publisher.
- **macOS** - a `.dmg`, **Apple Silicon only**, because that is what the build runners are.
  On an Intel Mac, build from source. Gatekeeper refuses unsigned applications, so run
  `xattr -cr "/Applications/Meeting Recorder.app"` after copying it across. The DMG also
  contains a next-meeting quick start.
- **Linux** - an `.AppImage`, or a `.tar.gz` if you prefer to unpack it yourself. Needs
  PulseAudio or pipewire-pulse, and `xclip` or `xsel` for dictation.

**Browser Agent, optional.** To get the recording offer for Google Meet, Zoom Web and Teams
Web in Brave or Chrome on Windows and macOS, install
[Browser Agent](https://github.com/ludekvodicka/BrowserAgentExtension) from its release.
Recording, transcription and the other functions work without it.

## Updates

Packaged builds check GitHub Releases 45 seconds after start and then every two hours. The
version label at the right of the status bar shows the result: the plain version when there is
nothing new, otherwise the update state. Click it for the release notes and the actions.

The release workflow marks the packages it publishes as official. Official Windows and Linux
AppImage packages download, verify and install a new release themselves; macOS and the
unpacked Linux package only notify. A package you build yourself, or one built in a fork, is
not official and only notifies, so an official release never silently replaces your own
changes. Set `MEETING_RECORDER_BUILD_CHANNEL=official` at build time only when official
releases should replace that build. Source runs do not check.

## Set it up

**Soniox API key.** Transcription, live subtitles, live speakers and dictation all go through
Soniox, which is a paid service. Create an account, generate a key, and paste it into
Settings. It is stored in the operating system keyring, not in a configuration file. For
development or on a machine with no keyring you can set `SONIOX_API_KEY` in the environment
instead, which takes precedence. Recording itself needs no key.

**Claude CLI, optional.** Only needed for Clean up with AI. Install
[Claude Code](https://claude.com/claude-code). Shell launches use your PATH; on macOS, Finder
launches also look in the Homebrew and standard Claude/per-user installation locations.

**Audio devices.** Leaving both on Default is right for most Windows machines and for macOS 13
or newer.

**macOS permissions.** The first recording asks for Microphone and Screen & System Audio
Recording access. After granting screen/audio capture, restart the app. Dictation separately
needs Accessibility access so the global hotkey and Cmd+V can reach other applications.
Calendar access is requested only after its Settings checkbox is enabled; EventKit exposes no
read-only tier, but Meeting Recorder only reads a narrow upcoming-event window and never edits
events. Focus modes can suppress notification banners.

For a complete install-to-first-call walkthrough, use
[the next-meeting quick start](docs/next-meeting-quick-start.md).

## Headless transcription

Transcribe a file without the GUI, from a source checkout with dependencies installed:

```sh
python -m audiorecorder.transcription.cli "/path/to/meeting.m4a" --language auto --json
```

Installing the package also provides `meeting-transcribe` with the same arguments. It uploads
the recording to Soniox using the OS keyring credential or `SONIOX_API_KEY` (which takes
precedence). No GUI, recording device or prompt is used. Credential lookup runs in an isolated
subprocess with a ten-second timeout; on macOS, Keychain interaction is disabled for it. If
access requires approval or unlock, the command exits with an error before any upload. Never
put the key in a command argument, repository or transcript.

- `--language` overrides the app setting; `auto` identifies the language without a hint.
- The command writes the original-language transcript, without translation. To resume a GUI
  job, keep the same language and translation settings.
- `--dry-run` validates the input and destination without reading credentials or uploading.
- `--help` and `--version` are available.

The `.md` beside the audio is published atomically and never overwrites an existing file.
Existing nonempty transcripts are skipped; empty output files need manual review before a
retry. GUI and CLI jobs share an OS lock in `.transcription.lock`; the file stays on disk, but
the OS releases it even after a crash. Do not remove it to bypass an active job. Legacy
`.md.transcribing` files still block processing: check that the old CLI job has stopped before
removing one.

A `.transcription.json` beside the audio saves the remote file and job IDs and settings,
without credentials or transcript content. **Resume** in the app, or the same CLI command with
matching settings, retrieves an existing job after a crash or network failure. Jobs resume only
on explicit action, never automatically at startup. If a submission response was lost before
the job ID was saved, the app stops and asks you to check Soniox rather than submit another
paid job. Interrupted jobs from versions before job IDs were saved cannot be recovered from
local state, and retrying them may incur another charge. Moves, renames and deletes share the
lock and carry the side files along. See
[batch transcription architecture](docs/architecture/batch-transcription.md).

Exit codes: `0` completed/skipped/dry-run, `1` operational failure, `2` invalid input,
`130` interrupted. With `--json`, the final result contains `status`, `audio`, `transcript`
and an optional `message`. Results go to stdout, errors and progress to stderr. Provider error
bodies are not printed because they may contain sensitive data.

## Control it from an AI agent or a script

The running app can take commands over HTTP on `127.0.0.1`: start and stop a recording, mute
the microphone, switch the live functions, list recordings, transcribe, summarize, import,
rename, move and delete them, switch dictation, change the transcription language, and quit.
An agent can also start the app first.

1. In **Settings > AI agents**, turn on **Allow the local API** and press **OK**. A bearer token
   is created; **New token** replaces it and refuses clients that kept the old one.
2. Press **Install for Claude Code and Codex**. It copies the `meeting-recorder` skill into
   `~/.claude/skills` and `~/.codex/skills` (or `$CODEX_HOME/skills`). Press it again after an
   update. A skill folder that is a link, as in a development checkout, is left as it is.
3. Ask the agent, for example "record this call" or "stop the recording and transcribe it".

The skill uses `skills/meeting-recorder/mrctl.py`, a client that needs only Python 3.9 or newer:

```sh
python skills/meeting-recorder/mrctl.py start --launch --wait
python skills/meeting-recorder/mrctl.py stop --wait
python skills/meeting-recorder/mrctl.py transcribe latest --wait
python skills/meeting-recorder/mrctl.py recordings --limit 5
```

The client reads the address and token from `api.json` in the settings directory, which the app
writes while the API is allowed and removes when you switch it off. Any other HTTP client can
send the same requests with `Authorization: Bearer <token>`;
[the skill](skills/meeting-recorder/SKILL.md) lists every endpoint. The listener answers only
requests addressed to `127.0.0.1` or `localhost`, so a web page cannot reach it through a
domain of its own. Commands never open a dialog: a refusal comes back as
`{"ok": false, "code", "message"}`. See [the local API architecture](docs/architecture/local-api.md).

## Your data stays on your machine

Recordings, transcripts, summaries and slide snapshots are files in the output folder you
choose, and nothing scans, syncs or uploads them on its own.

Audio leaves your computer only when you ask for it: **Transcribe** uploads that one recording
to Soniox, dictation streams your microphone to Soniox while you hold the key, **Translate**
streams the other side of the call while it is on and a recording runs, and **Speakers**
streams the microphone and system tracks to separate Soniox realtime sessions while it is on
and a recording runs. Meeting detection stays local: native window titles, optional Calendar
events and Browser Agent meeting tab metadata are not uploaded. Browser Agent's meeting tools
query only their granted meeting sites; Meeting Recorder requests no other tools or page
content. **Clean up with AI** runs the Claude CLI on your machine, which sends the transcript
to Anthropic under whatever agreement your Claude account has. Read the privacy terms of both
services and decide whether the calls you record belong there. There is no telemetry and no
account of our own. The local API for agents is off until you allow it, listens on
`127.0.0.1` only and refuses every request without its token.

**Slides** snapshots never leave your computer: no function uploads them, transcription
included. A snapshot shows the whole meeting window, including the browser's tabs and address
bar, but never another window. To find the meeting, the app reads the titles of Chrome, Brave
and Edge windows on this computer; it reads no other window's title or contents.

The Soniox key is held by the operating system keyring: Credential Manager on Windows, Keychain
on macOS, Secret Service on Linux. Settings live in your user configuration directory
(`%LOCALAPPDATA%\AudioRecorder` on Windows, `~/Library/Application Support/AudioRecorder` on
macOS, `~/.config/AudioRecorder` on Linux), never next to the executable. That directory and
the keyring entry still carry the application's original name, so an upgrade finds the
settings and the key that are already there.

Recording a call may need everyone's consent where you live. That is on you, not on the tool.

## Build from source

Python 3.12 or newer.

```sh
pip install -e ".[dev]"
python -m audiorecorder
```

Checks and packaging:

```sh
ruff check .
pytest
python scripts/build.py package   # writes installers into release/
```

On macOS, PyInstaller ad-hoc signs local builds and `package` smoke-tests the frozen runtime
before creating the DMG. The packaging command removes the unpackaged app from `dist/` after
the DMG succeeds so macOS cannot register two app bundles with the same identifier and attach
Screen Recording permission to the wrong copy. Run `build` instead when you explicitly need
the unpackaged app. For a distributable Developer ID build, first store a `notarytool` profile
in Keychain, then run:

```sh
MACOS_CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" \
MACOS_NOTARY_PROFILE="meeting-recorder-notary" \
python scripts/build.py package
```

The command signs with hardened runtime, submits the DMG to Apple, staples the ticket, and
verifies both the ticket and Gatekeeper assessment. Credentials stay in Keychain; the profile
name is the only notarization value passed to the build.

Linux also needs the Qt and PortAudio system libraries; the list CI installs is in
`.github/workflows/ci.yml`. The AppImage step needs `appimagetool` on PATH.

The tests cover the parts that need no hardware: the transcript format, mixing maths, device
selection, native PCM conversion, settings, the recording scanner, push-to-talk logic, slide
selection, the meeting window rules and the window's state handling. macOS CI also builds
and starts the frozen runtime in smoke-test mode.
Real capture still needs a machine, and `docs/manual-test-checklist.md` lists what to try before
a release. The look of the interface is described in
[the UI design system](docs/architecture/ui-design-system.md).

## Contributing

Bug reports and focused pull requests are welcome, see [CONTRIBUTING.md](CONTRIBUTING.md). For
security issues follow [SECURITY.md](SECURITY.md) rather than opening a public issue.

## Licence

GPL-3.0-only, see [LICENSE](LICENSE). The application links PyQt6, which is itself GPL-3.0, so
the builds are GPL v3 and so is the source. Everything else that ships inside a build, including
the bundled fonts and icons, is listed in [THIRD-PARTY.md](THIRD-PARTY.md).
