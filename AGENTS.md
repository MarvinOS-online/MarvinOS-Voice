# Notes for coding agents (MarvinOS Voice)

MarvinOS Voice is a separate desktop app. It dictates into the clipboard and reads the clipboard aloud. Do **not** fold it into `marvinos-desktop`. Do **not** add a listen port. Do **not** change the MarvinOS Whisper or TTS HTTP contracts.

This tree ships `marvinos-voice`. ISO pins and stages that `.deb`. Do not rebuild the ISO from this repo.

AIFS Chat and Files pause microphone/Whisper use while this app is dictating. That pause is live only while the Voice PID in the flag file is still running, so a dictation may last longer than 10 minutes.

Work on branch **`nextgen`** unless the owner asks otherwise.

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
| HTTP client | `desktop/gnome/net.py` `Client.from_config()`, `transcribe()`, `list_voices()`, `synthesize()` |

Re-read `desktop.json` before every Speak/Listen so a change saved in Chat ☰ **Voice…** is used immediately. `voice_options(..., reload=True)` already does that.

Import those helpers through `src/voice/desktop.py`. Dictation language stays in `~/.config/marvinos/voice.json`. The spoken voice stays the Chat/Files voice.

### Keys Voice must honor

From `~/.config/marvinos/desktop.json`:

- `whisper_url` — default `http://127.0.0.1:9000`
- `speech_url` — default `http://127.0.0.1:8000`
- `voice_id` — speech-service id such as `piper:en_US-libritts-high` or `espeak:en-us`. Empty means the service default.
- `voice_speed` — 80–450, default 175
- `voice_pitch` — 0–99, default 50 (espeak; Piper ignores it)
- `voice_speaker` — 0-based Piper speaker id, default 0

On a thin client these URLs may point at the paired provider. Use the saved URLs; do not assume localhost if `desktop.json` says otherwise.

### Whisper (Listen)

POST `{whisper_url}/asr` with multipart field `audio_file`. Chat uses query `encode=true&task=transcribe&output=txt` and reads plain text. Voice also sends `language` when the user picked one. Keep `/health` as the readiness check. Do not start a second local Whisper model.

### TTS (Read clipboard)

1. `GET {speech_url}/v1/voices`
2. `POST {speech_url}/v1/audio/speech` with the Chat voice prefs
3. Play the returned audio with `mpv`

Opening ☰ **Voice…** uses the same Chat/Files dialog.

## Build

```bash
./build.sh
```

The package lands in `dist/marvinos-voice_<version>_amd64.deb` (`dist/` is gitignored).

Depends: `marvinos-desktop (>= 2026.12.25.0143)`, GTK/Adwaita, `pipewire-bin`, `mpv`, `alsa-utils`.

## Out of scope

- New LAN ports or bind-address changes
- Changing Chat’s default wake-listen setting
- Teaching Chat or Files to copy dictation to the clipboard
- ISO staging, unless the owner asks
