# MarvinOS Voice

Dictate into the clipboard and read the clipboard aloud. This repository builds the
`marvinos-voice` Debian package. Speech and Grammar/Organize go through the
MarvinOS File API from `marvinos-desktop`.

## What it does

- **Listen** mutes the speakers, shows the words as you speak, then transcribes the full recording with MarvinOS Whisper and copies them to the clipboard. Stop unmutes the speakers.
- **Grammar** stays on until you press it again. While it is on, each dictation is checked for grammar, spelling, and word substitutions
- **Organize** stays on until you press it again. While it is on, each dictation is turned into an essay, rearranging ideas into paragraphs while keeping the speaker's voice
- **Save recording** stays on until you press it again. While it is on, each finished recording is saved in `~/Documents/MarvinOS Voice/`
- **Save memo** stays on until you press it again. While it is on, each finished dictation is saved as a text memo with a suggested file name
- **Read clipboard** speaks the copied text with the Chat and Files voice
- Chat, Files, and the Web Console pause while dictation is running

MarvinOS is a home or lab system. File API ranks the local speech and text-model workers, including fleet GPUs.

## Build

```bash
./build.sh
```

The package is written to `dist/`.

## Use

```bash
marvinos-voice
marvinos-voice --help
```

Desktop: **MarvinOS Voice**. Ctrl+Shift+L listens and copies. Ctrl+Shift+R reads the clipboard.

The GNOME top bar shows a microphone button for MarvinOS Voice. Click it to open Voice and start Listen. Click it again while recording to stop, the same as the Listen button. Grammar, Organize, Save recording, and Save memo stay clickable while recording; whatever they are set to when recording ends is what runs. After the words are copied to the clipboard, Voice switches back to the window you were using and pastes the dictation, unless Save recording or Save memo is on. If an input field was highlighted there, the text lands in that field. Voice then minimizes.

Other applications can open Voice from the command line. If it is already running, the same window comes forward and the options are applied:

```bash
marvinos-voice --grammar --organize
marvinos-voice --save-recording --save-memo
marvinos-voice --grammar --language es --listen
marvinos-voice --read
marvinos-voice --no-grammar --no-organize
```

`--grammar` / `--no-grammar`, `--organize` / `--no-organize`, `--save-recording` / `--no-save-recording`, and `--save-memo` / `--no-save-memo` set the toggle buttons. `--language` sets the dictation language. `--listen` presses Listen and minimizes after the copy, `--stop` finishes recording, `--toggle` presses Listen, `--dismiss-when-done` minimizes after the copy, and `--read` speaks the clipboard. `--preferences` opens the language dialog. `--voice` opens the Chat and Files voice dialog.

The spoken voice is the same setting as Chat ☰ **Voice…**.

## Other MarvinOS repos

- Product map: [MarvinOS-online/MarvinOS](https://github.com/MarvinOS-online/MarvinOS)
- Apps and setup: [MarvinOS-online/MarvinOS-AIFS](https://github.com/MarvinOS-online/MarvinOS-AIFS)
- Installer ISO: [MarvinOS-online/MarvinOS-ISO](https://github.com/MarvinOS-online/MarvinOS-ISO)
- Host firewall: [MarvinOS-online/MarvinOS-Firewall](https://github.com/MarvinOS-online/MarvinOS-Firewall)
