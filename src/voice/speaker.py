"""Read text aloud through the MarvinOS speech service and mpv."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

from gi.repository import GLib

from voice.desktop import desktop_client, ensure_desktop_helpers, load_desktop_config, speech_ready

log = logging.getLogger(__name__)

MAX_CHARS = 5000


class Speaker:
    def __init__(self) -> None:
        self._generation = 0
        self._proc: subprocess.Popen | None = None
        self._path: str | None = None
        self._lock = threading.Lock()

    def speak(self, text: str, on_done) -> str:
        """Queue ``text`` for speech and return the text that will be spoken.

        ``on_done`` runs on the GTK thread when this utterance finishes.
        """
        spoken = text.strip()
        if len(spoken) > MAX_CHARS:
            spoken = spoken[:MAX_CHARS].rsplit(" ", 1)[0] or spoken[:MAX_CHARS]

        self.stop()
        self._generation += 1
        generation = self._generation

        def work() -> None:
            error = None
            try:
                audio = self.synthesize(spoken)
                if generation != self._generation:
                    return
                self.play_audio(audio, wait=True)
            except Exception as exc:  # noqa: BLE001
                log.exception("speech playback failed")
                error = exc
            if generation != self._generation:
                return

            def finish() -> bool:
                if generation == self._generation:
                    if error is not None:
                        on_done(str(error))
                    else:
                        on_done(None)
                return False

            GLib.idle_add(finish)

        threading.Thread(target=work, name="voice-speak", daemon=True).start()
        return spoken

    def synthesize(self, text: str) -> bytes:
        ready, detail = speech_ready()
        if not ready:
            raise RuntimeError(detail)
        ensure_desktop_helpers()
        from voice_tts import synthesize_pref

        return synthesize_pref(desktop_client(), text, load_desktop_config())

    def play_audio(self, audio: bytes, *, wait: bool = False) -> None:
        mpv = shutil.which("mpv")
        if not mpv:
            raise RuntimeError("mpv is missing.")
        suffix = ".mp3" if audio[:3] == b"ID3" or audio[:2] == b"\xff\xfb" else ".wav"
        path = os.path.join(tempfile.gettempdir(), f"marvinos-dictate-tts-{uuid.uuid4().hex}{suffix}")
        Path(path).write_bytes(audio)
        proc = subprocess.Popen(
            [
                mpv,
                "--no-video",
                "--really-quiet",
                "--volume=100",
                path,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with self._lock:
            self._cleanup_playback_locked()
            self._proc = proc
            self._path = path
        if wait:
            proc.wait()
            with self._lock:
                if self._proc is proc:
                    self._cleanup_playback_locked()

    def stop(self) -> None:
        self._generation += 1
        with self._lock:
            proc = self._proc
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self._cleanup_playback_locked()

    def close(self) -> None:
        self.stop()

    def _cleanup_playback_locked(self) -> None:
        path = self._path
        self._proc = None
        self._path = None
        if path:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                log.debug("couldn't delete %s", path, exc_info=True)
