# MarvinOS Voice

Dictate into the clipboard and read the clipboard aloud. This repository builds the
`marvinos-voice` Debian package. Speech stays on the MarvinOS Whisper and TTS
services from `marvinos-desktop`.

## What it does

- **Listen** records the microphone, transcribes with MarvinOS Whisper, and copies the words to the clipboard
- **Read clipboard** speaks the copied text with the Chat and Files voice
- Chat, Files, and the Web Console pause while dictation is running

MarvinOS is a home or lab system. Dictation uses the local speech stack, or the paired provider on a thin client.

## Build

```bash
./build.sh
```

The package is written to `dist/`.

## Use

```bash
marvinos-voice
```

Desktop: **MarvinOS Voice**. Ctrl+Shift+L listens and copies. Ctrl+Shift+R reads the clipboard.

The spoken voice is the same setting as Chat ☰ **Voice…**.

## Other MarvinOS repos

- Product map: [MarvinOS-online/MarvinOS](https://github.com/MarvinOS-online/MarvinOS)
- Apps and setup: [MarvinOS-online/MarvinOS-AIFS](https://github.com/MarvinOS-online/MarvinOS-AIFS)
- Installer ISO: [MarvinOS-online/MarvinOS-ISO](https://github.com/MarvinOS-online/MarvinOS-ISO)
- Host firewall: [MarvinOS-online/MarvinOS-Firewall](https://github.com/MarvinOS-online/MarvinOS-Firewall)
