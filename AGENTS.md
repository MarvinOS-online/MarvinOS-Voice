# Notes for coding agents (MarvinOS Voice)

MarvinOS Voice is a separate desktop app. It dictates into the clipboard and reads the clipboard aloud. Do **not** fold it into `marvinos-desktop`. Do **not** add a listen port. Do **not** change the MarvinOS Whisper or TTS HTTP contracts.

This tree ships `marvinos-voice`. ISO pins and stages that `.deb`. Do not rebuild the ISO from this repo.

## Desktop icon

The desktop app icon is [`src/voice/icons/marvinos-voice.png`](src/voice/icons/marvinos-voice.png).
The Debian installer must install that file as
`/usr/share/icons/hicolor/512x512/apps/marvinos-voice.png`. The desktop
launcher `Icon=` must be `marvinos-voice`. Do not leave the launcher on
`audio-input-microphone`.

AIFS Chat and Files pause microphone/Whisper use while this app is dictating. That pause is live only while the Voice PID in the flag file is still running, so a dictation may last longer than 10 minutes.

Work on branch **`nextgen`** unless the owner asks otherwise.

## Command line

Other applications launch Voice with `marvinos-voice`. The process is a unique GTK application: a second call raises the existing window and applies the new options. Do **not** add a listen port for this.

Helper: `src/voice/cli.py`.

| Option | Effect |
|---|---|
| `--grammar` / `--no-grammar` | Set the Grammar toggle and save it. `--grammar` does not turn Grammar on while a coding GPU hold is active |
| `--organize` / `--no-organize` | Set the Organize toggle and save it. `--organize` does not turn Organize on while a coding GPU hold is active |
| `--save-recording` / `--no-save-recording` | Set the Save recording toggle and save it |
| `--save-memo` / `--no-save-memo` | Set the Save memo toggle and save it |
| `--language LANG` | Set dictation language (`en`, `es`, …, `auto`) |
| `--listen` | Press Listen: start recording, or stop if already recording. Minimize after the copy |
| `--stop` | Stop the current dictation and transcribe it |
| `--toggle` | Press Listen: start recording, or stop if already recording |
| `--dismiss-when-done` | Minimize the window after the finished dictation is copied |
| `--read` | Read the clipboard aloud |
| `--preferences` | Open the language dialog |
| `--voice` | Open the Chat and Files voice dialog |
| `--help` / `--version` | Print help or version and exit |

Omitted switches keep the saved values in `~/.config/marvinos/voice.json`. Dictation language and the Grammar / Organize / Save recording / Save memo toggles stay in that file.

## Top bar

Ship a GNOME Shell extension `voice@marvinos`. It adds a microphone button to the top bar. A click runs `marvinos-voice --toggle --dismiss-when-done`. That press starts Listen, or stops it if recording is already running. After the finished dictation is copied to the clipboard, Voice minimizes. If an input field was highlighted in the previous window when Listen started, Voice pastes the clipboard into that field. Skip that paste when Save recording or Save memo is on at the end of the recording. Autostart `marvinos-voice-panel` enables the extension for the logged-in user. Do not add a listen port for this.

Helper: `src/voice/paste.py`. Before the Voice window is presented, remember the current active window. After the finished text is on the clipboard, switch back to that window and paste. Use Ctrl+V, or Ctrl+Shift+V in a terminal. A second top-bar click while recording keeps the original window. If Save recording or Save memo is on when recording ends, leave the previous window alone.

## Dictation flag

When Listen starts, write the flag **before** opening the microphone:

```text
~/.config/marvinos/dictation-active
```

The file is JSON owned by this process:

```json
{"pid": 12345, "starttime": 987654321}
```

- `pid` is `os.getpid()`.
- `starttime` is field 22 of `/proc/<pid>/stat` (the value after the `)` in that line, index 19 of the remaining fields). Chat uses it to reject PID reuse.

Remove the file when recording and transcription finish, on error, and on window close. Leave another process’s flag alone.

Chat and Files treat the flag as active only while that PID is alive, not a zombie, owned by the same user, and matching `starttime` when present. An empty file is **not** active. A crashed Voice process therefore cannot deafen wake listen. Do not rely on file mtime or a 10-minute timeout.

Record with `pw-record` into temp files named `marvinos-dictate-*.wav`. Chat `kill_orphaned_recorders()` must keep ignoring `marvinos-dictate`.

Helper: `src/voice/dictation.py` (`begin_dictation` / `end_dictation`).

## Reuse Chat voice preferences

Chat, Files, and MarvinOS Settings already own the user’s speech endpoints and TTS voice. Voice reuses that store. Do not add a second voice picker, Speech Dispatcher path, or local faster-whisper model.

Canonical files in the AIFS tree (`../MarvinOS-AIFS` or `/usr/lib/marvinos-desktop` after install):

| What | Where |
|---|---|
| Saved prefs | `~/.config/marvinos/desktop.json` |
| Defaults and clamping | `desktop/gnome/config.py` `load()` |
| TTS kwargs from prefs | `desktop/gnome/voice_tts.py` `voice_options()` / `synthesize_pref()` |
| Prefs dialog | `desktop/gnome/voice_prefs.py` `show_voice_prefs()` / `append_voice_prefs()` |
| HTTP client | `desktop/gnome/net.py` `Client.from_config()`, `transcribe()`, `list_voices()`, `synthesize()`, `llm_health()`, `llm_chat()`, `gpu_session()` |

Re-read `desktop.json` before every Speak/Listen so a change saved in Chat ☰ **Voice…** is used immediately. `voice_options(..., reload=True)` already does that.

Import those helpers through `src/voice/desktop.py`. Dictation language and the Grammar / Organize / Save recording / Save memo toggles stay in `~/.config/marvinos/voice.json`. The spoken voice stays the Chat/Files voice.

### Keys Voice must honor

From `~/.config/marvinos/desktop.json`:

- `file_api_url` — default `unix:///run/marvinos/file-api.sock`
- `voice_id` — speech-service id such as `piper:en_US-libritts-high` or `espeak:en-us`. Empty means the service default.
- `voice_speed` — 80–450, default 175
- `voice_pitch` — 0–99, default 50 (espeak; Piper ignores it)
- `voice_speaker` — 0-based Piper speaker id, default 0

`whisper_url` and `speech_url` may still be present in `desktop.json`. Do **not** open those URLs from Voice. The desktop `Client` sends Whisper and TTS through File API, which ranks local and fleet workers.

Do not open Ollama, `:11434`, `:9000`, `:8000`, peer gateways, or fleet tokens from this app. Do not import `marvinos_common`. Full route docs live in AIFS `docs/file-api-capability.md`.

AIFS File API auth for these calls: Unix socket + local API token + desktop identity. `Client` already sends the token. Remote browsers use the Web Console PAM session; Voice is a local desktop app and uses the socket.

### GPU session lease

Chat holds this host's Ollama GPU with File API `GET/POST /gpu/session`. Voice uses the same lease. Do not invent a second GPU lock, and do not import `marvinos_common`.

Helper: `src/voice/gpu_session.py`. Call the desktop `Client.gpu_session()`:

1. `acquire` with `owner: "voice"`, a short `reason` such as `listen`, `rewrite`, or `save`, and `ttl_sec: 45`
2. Keep `lease_id` and set `client.gpu_lease` so later File API calls send `X-MarvinOS-Gpu-Lease`
3. `refresh` about every 12 seconds while Voice still needs the GPU
4. `release` when Listen, rewrite, and save are finished, on error, and on window close

Start Listen and show the window immediately. Acquire the lease in the background; do not wait for File API to finish draining indexer queues before recording. Grammar, Organize, and memo naming wait for the lease on their worker threads. Whisper and TTS stay available while the lease is active. Other `/llm/*` work waits or is refused until Voice releases it.

### Coding GPU hold

While the coding agent holds the GPU, the resident text model is unloaded. Listen, transcription, clipboard copy, paste, and Read clipboard stay available. Grammar and Organize stay offline for that session.

Detect the hold with the existing desktop `Client`:

```python
client.gpu_session("status")
# GET /file-api/gpu/session
```

A coding hold is active when the reply has `active=true` and `owner` is `"marvinos-coder"` or `"marvinos-coder-dev"`. The live evaluation session uses owner `"marvinos-coder-dev"` and reason `"coding agent evaluation"`. Ignore a lease owned by `"voice"`. Do not treat every GPU lease as a coding hold: Chat and deep thinking use other owners.

While a coding hold is active:

- Grammar and Organize are off for this session, even if `~/.config/marvinos/voice.json` still has `"grammar": true` or `"organize": true`.
- Gray out the Grammar and Organize buttons: `set_sensitive(False)`, leave them visually unchecked, and set the tooltips to `"Grammar is unavailable while the coding agent is using the GPU."` and `"Organize is unavailable while the coding agent is using the GPU."`
- Do not write that temporary off state back to `voice.json`. The saved Grammar and Organize choices stay as the person left them.
- A finished dictation skips Grammar and Organize and continues with the transcript, clipboard copy, and paste. Do not call `/llm/chat` for Grammar or Organize, and do not show `"Couldn't rewrite the transcript"` for this case.
- `--grammar` and `--organize` must not turn those toggles on or rewrite the current text while the hold is active.
- Turning Grammar or Organize on from the button is impossible while they are grayed out.

Poll `GET /gpu/session` about every 2 seconds while the Voice window is open, and check once before Listen, before a finished transcript would start Grammar or Organize, and when applying CLI options. When the coding hold ends, restore the Grammar and Organize buttons from the saved `voice.json` values and make them sensitive again under the existing idle/recording rule. If a saved value is on, do not automatically rewrite text that was dictated while Grammar or Organize was unavailable.

Save recording and Save memo stay available. Do not gray those buttons out. Save memo may still ask the text model for a filename. If that call fails, keep the existing fallback name.

### Whisper (Listen)

Use `Client.transcribe()` or `POST /whisper/asr` through the desktop `Client`. The `Client` rewrites `/whisper/...` to File API `/whisper/...`.

The Whisper contract is unchanged: multipart field `audio_file`, query `encode=true&task=transcribe&output=txt`, plain-text body. Voice also sends `language` when the user picked one. Readiness is `GET /whisper/health` through the same `Client`. Do not start a second local Whisper model.

While Listen is recording, mute the default speakers and show a live preview in the transcript box: re-transcribe the growing **full** recording as speech arrives, and refresh again after a short pause so the last words appear. On Stop, unmute the speakers, transcribe the **full** recording, and replace the preview with that result before copying to the clipboard. Restore the previous mute state if the speakers were already muted. Unmute on error and window close. Keep using the existing `/asr` contract. Do not add a streaming Whisper endpoint. Do not stitch independently transcribed short fragments for the live preview.

Helper: `src/voice/output_mute.py`.

### TTS (Read clipboard)

1. `Client.list_voices()` (`GET /speech/v1/voices`, rewritten to File API `/tts/v1/voices`)
2. `synthesize_pref()` / `Client.synthesize()` (`POST /speech/v1/audio/speech`, rewritten to File API `/tts/v1/audio/speech`) with the Chat voice prefs
3. Play the returned audio with `mpv`

Opening ☰ **Voice…** uses the same Chat/Files dialog.

### AI rewrite (Grammar / Organize)

Grammar and Organize use the MarvinOS text model through File API. Do not add a second model picker, a local LLM, or File API `/ask` (that path searches files).

Call the desktop `Client`:

1. `client.llm_health("text")` → `GET /file-api/llm/health?role=text`
2. `client.llm_chat(messages, role="text", options={"temperature": 0.1, "num_predict": 4096})` → `POST /file-api/llm/chat`

Direct socket paths, if a helper is unavailable: `GET /llm/health?role=text` and `POST /llm/chat` on `unix:///run/marvinos/file-api.sock` with the local API token.

Chat body:

```json
{
  "role": "text",
  "priority": "interactive",
  "model": "",
  "messages": [
    {"role": "system", "content": "You correct dictated speech."},
    {"role": "user", "content": "i seen the dog"}
  ],
  "stream": false,
  "keep_alive": "15m",
  "options": {"temperature": 0.1, "num_predict": 4096}
}
```

Read the assistant text from `message.content`. Wait up to 240 seconds. `ok` on health must be true before Grammar or Organize. `stream: true` is not available.

`src/voice/rewrite.py` calls those helpers through `src/voice/desktop.py`. Do not open Ollama from Voice.

Grammar and Organize are toggle buttons. They stay pressed until pressed again, and the choice is saved in `~/.config/marvinos/voice.json`. They stay clickable while Listen is recording, except during a coding GPU hold. The state at the end of the recording is what runs. While Grammar is on, each finished dictation is checked for grammar and speech-to-text word substitutions. While Organize is on, each finished dictation is rearranged into paragraphs while keeping the speaker's voice. If both are on, Grammar runs first. Turning a toggle on with text already in the box, while idle, applies that rewrite immediately. Both replace the transcript and copy the result. During a coding GPU hold, skip both rewrites and leave the saved toggle values unchanged.

Save recording and Save memo are the same kind of sticky toggle, and they also stay clickable while recording. The state at the end of the recording decides whether to save. While Save memo is on, each finished dictation is written to `~/Documents/MarvinOS Voice/` as a `.txt` file. While Save recording is on, the WAV is saved beside it. Voice asks the text model for a short filename stem that fits the memo, then sanitizes that name. If the model is unavailable, it falls back to a few words from the transcript plus the date. Turning a save toggle on with a finished memo or recording already present, while idle, saves immediately. Save runs after Grammar and Organize. If either save toggle is on when recording ends, do not paste the dictation back into the previous window. Helper: `src/voice/memo.py`.

Optional later: `client.llm_look(file_id=...)` describes one indexed file the user can read. Voice does not need that for Grammar or Organize.

## Build

```bash
./build.sh
```

The package lands in `dist/marvinos-voice_<version>_amd64.deb` (`dist/` is gitignored).

Depends: `marvinos-desktop (>= 2026.12.26.2053)`, GTK/Adwaita, `gnome-shell`, `wmctrl`, `pipewire-bin`, `mpv`, `alsa-utils`.

## Out of scope

- New LAN ports or bind-address changes
- Changing Chat’s default wake-listen setting
- Teaching Chat or Files to copy dictation to the clipboard
- ISO staging, unless the owner asks
