"""Speech-to-text through the MarvinOS Whisper service."""

from __future__ import annotations

import logging
import threading
import uuid
import wave
from pathlib import Path

from gi.repository import GLib

from voice.desktop import desktop_client, whisper_ready

log = logging.getLogger(__name__)

# Pure rail noise (Surface ALC298 with Mic Boost merged into volume) makes
# Whisper chew CPU forever and look hung. Fail fast instead.
_CLIP_FRACTION = 0.25
_CLIP_AMPLITUDE = 0.98


class Transcriber:
    def transcribe(self, path: str, language: str, on_done) -> None:
        """Transcribe ``path`` on a worker thread.

        ``on_done(text, detected, error)`` runs on the GTK main thread.
        ``language`` is a Whisper language code, or an empty string to auto-detect.
        """

        def work() -> None:
            try:
                text, detected = self._run(path, language or None)
                _deliver(on_done, text, detected, None)
            except Exception as exc:
                log.exception("transcription failed")
                _deliver(on_done, "", None, str(exc))

        threading.Thread(target=work, name="voice-transcribe", daemon=True).start()

    def preview(self, wav_bytes: bytes, language: str, on_done) -> None:
        """Transcribe a live snapshot. Errors stay quiet so Listen can continue."""

        def work() -> None:
            try:
                text = self._preview(wav_bytes, language or None)
                _deliver_preview(on_done, text, None)
            except Exception as exc:
                log.info("live preview failed: %s", exc)
                _deliver_preview(on_done, "", str(exc))

        threading.Thread(target=work, name="voice-preview", daemon=True).start()

    def _run(self, path: str, language: str | None) -> tuple[str, str | None]:
        ready, detail = whisper_ready()
        if not ready:
            raise RuntimeError(detail)
        audio = _load_wav(path)
        _reject_clipped(audio)
        payload = Path(path).read_bytes()
        client = desktop_client()
        text = _transcribe_bytes(client, payload, language)
        return text, language

    def _preview(self, wav_bytes: bytes, language: str | None) -> str:
        if not wav_bytes:
            return ""
        client = desktop_client()
        return _transcribe_bytes(client, wav_bytes, language)


def _transcribe_bytes(client, audio: bytes, language: str | None) -> str:
    boundary = "marvinos" + uuid.uuid4().hex
    preamble = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="audio_file"; filename="marvinos-dictate.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    ).encode()
    body = preamble + audio + f"\r\n--{boundary}--\r\n".encode()
    query = {"encode": "true", "task": "transcribe", "output": "txt"}
    if language:
        query["language"] = language
    raw, _ctype = client.raw(
        "POST",
        "/whisper/asr",
        body,
        f"multipart/form-data; boundary={boundary}",
        query=query,
        timeout=180,
        accept="text/plain",
    )
    return raw.decode("utf-8", "replace").strip()


def _load_wav(path: str):
    import numpy as np

    with wave.open(path, "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    if width != 2:
        raise RuntimeError(f"expected 16-bit audio, got {width * 8}-bit")
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        raise RuntimeError(f"expected 16 kHz audio, got {rate} Hz")
    return samples


def _reject_clipped(audio) -> None:
    if audio.size == 0:
        raise RuntimeError("The recording was empty.")
    clipped = float((abs(audio) >= _CLIP_AMPLITUDE).mean())
    if clipped >= _CLIP_FRACTION:
        raise RuntimeError(
            "The microphone signal is clipped (too much gain). "
            "On this Surface, set Internal Mic Boost to 0 in alsamixer "
            "(F4 Capture) and try again."
        )


def _deliver(on_done, text: str, detected: str | None, error: str | None) -> None:
    def finish() -> bool:
        on_done(text, detected, error)
        return False

    GLib.idle_add(finish)


def _deliver_preview(on_done, text: str, error: str | None) -> None:
    def finish() -> bool:
        on_done(text, error)
        return False

    GLib.idle_add(finish)
