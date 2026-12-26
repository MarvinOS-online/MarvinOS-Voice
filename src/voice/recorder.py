"""Record the default microphone to a 16 kHz mono WAV file with pw-record."""

from __future__ import annotations

import array
import io
import logging
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

from gi.repository import GLib

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
_EC_SOURCE = "marvinos_ec_source"


class Recorder:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._path: str | None = None
        self._stderr_thread: threading.Thread | None = None
        self._level_thread: threading.Thread | None = None
        self._stop_level = threading.Event()
        self._on_level = None
        self._on_error = None
        self._stderr = ""

    def start(self, on_level, on_error) -> None:
        self.close()
        self._on_level = on_level
        self._on_error = on_error
        self._stderr = ""
        _cap_internal_mic_boost()

        pw_record = shutil.which("pw-record")
        if not pw_record:
            raise RuntimeError("pw-record is missing. Install pipewire-bin.")

        handle = tempfile.NamedTemporaryFile(
            prefix="marvinos-dictate-",
            suffix=".wav",
            delete=False,
        )
        path = handle.name
        handle.close()
        self._path = path

        cmd = [
            pw_record,
            "--rate",
            str(SAMPLE_RATE),
            "--channels",
            "1",
            "--format",
            "s16",
        ]
        target = _echo_cancel_source()
        if target:
            cmd.extend(["--target", target])
        cmd.append(path)

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            remove_recording(path)
            self._path = None
            raise RuntimeError(f"Couldn't open the microphone: {exc}") from exc

        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stderr_thread.start()
        time.sleep(0.15)
        if self._proc.poll() is not None:
            detail = self._stderr.strip() or "Couldn't open the microphone."
            self.close()
            raise RuntimeError(detail)

        self._stop_level.clear()
        self._level_thread = threading.Thread(target=self._watch_level, daemon=True)
        self._level_thread.start()

    def snapshot_pcm(self) -> bytes:
        """Return PCM captured so far. The WAV header is stale until Stop."""
        path = self._path
        if not path:
            return b""
        return _read_growing_pcm(path)

    def snapshot_wav(self, start: int = 0) -> tuple[bytes, float]:
        """Wrap captured PCM from byte offset ``start`` as a 16 kHz mono WAV."""
        pcm = self.snapshot_pcm()
        start = max(0, min(int(start), len(pcm)))
        start -= start % SAMPLE_WIDTH
        chunk = pcm[start:]
        seconds = len(chunk) / float(SAMPLE_RATE * SAMPLE_WIDTH) if chunk else 0.0
        if not chunk:
            return b"", 0.0
        return pcm_to_wav(chunk), seconds

    def stop(self) -> tuple[str | None, float]:
        """Stop recording and return ``(wav_path, seconds)``."""
        path = self._path
        self._path = None
        self._stop_recorder()
        if not path or not Path(path).is_file():
            return None, 0.0
        try:
            with wave.open(path, "rb") as wav:
                frames = wav.getnframes()
                rate = wav.getframerate() or SAMPLE_RATE
                width = wav.getsampwidth() or SAMPLE_WIDTH
                channels = wav.getnchannels() or 1
        except (wave.Error, OSError):
            return path, 0.0
        seconds = frames / float(rate) if rate else 0.0
        if frames <= 0 or width <= 0 or channels <= 0:
            return path, 0.0
        return path, seconds

    def close(self) -> None:
        path = self._path
        self._path = None
        self._stop_recorder()
        remove_recording(path)

    def _stop_recorder(self) -> None:
        self._stop_level.set()
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGINT)
            except OSError:
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    proc.kill()
                proc.wait(timeout=2)
        if self._level_thread is not None and self._level_thread.is_alive():
            self._level_thread.join(timeout=1.0)
        self._level_thread = None

    def _read_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            self._stderr = proc.stderr.read().decode("utf-8", "replace")
        except Exception:
            log.debug("couldn't read pw-record stderr", exc_info=True)

    def _watch_level(self) -> None:
        last = 0.0
        while not self._stop_level.is_set():
            proc = self._proc
            path = self._path
            if proc is None:
                return
            if proc.poll() is not None:
                if self._on_error is not None and not self._stop_level.is_set():
                    message = self._stderr.strip() or "The microphone stopped."
                    callback = self._on_error

                    def fail(text=message, notify=callback) -> bool:
                        notify(text)
                        return False

                    GLib.idle_add(fail)
                return
            now = time.monotonic()
            if path and now - last >= 0.08:
                last = now
                level = _wav_tail_level(path)
                callback = self._on_level
                if callback is not None:
                    def publish(value=level, notify=callback) -> bool:
                        notify(value)
                        return False

                    GLib.idle_add(publish)
            time.sleep(0.05)


def remove_recording(path: str | None) -> None:
    if not path:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        log.debug("couldn't delete %s", path, exc_info=True)


def _echo_cancel_source() -> str | None:
    pactl = shutil.which("pactl")
    if not pactl:
        return None
    try:
        out = subprocess.run(
            [pactl, "list", "short", "sources"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) > 1 and parts[1] == _EC_SOURCE:
            return _EC_SOURCE
    return None


def pcm_to_wav(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    handle = io.BytesIO()
    with wave.open(handle, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return handle.getvalue()


def _read_growing_pcm(path: str) -> bytes:
    # pw-record updates the WAV payload while the header sizes stay stale until
    # close, so read raw PCM after the canonical 44-byte header.
    try:
        payload = Path(path).read_bytes()
    except OSError:
        return b""
    if len(payload) <= 44:
        return b""
    pcm = payload[44:]
    return pcm[: len(pcm) - (len(pcm) % SAMPLE_WIDTH)]


def pcm_tail_rms(pcm: bytes, seconds: float = 0.4) -> float:
    take = int(SAMPLE_RATE * seconds) * SAMPLE_WIDTH
    tail = pcm[-take:] if take else pcm
    if len(tail) < 2:
        return 0.0
    samples = array.array("h")
    samples.frombytes(tail[: len(tail) - (len(tail) % 2)])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0.0
    mean_square = sum(sample * sample for sample in samples) / len(samples)
    return math.sqrt(mean_square)


def _wav_tail_level(path: str) -> float:
    pcm = _read_growing_pcm(path)
    usable = pcm
    take = SAMPLE_RATE // 4 * SAMPLE_WIDTH
    usable = usable[-take:]
    if len(usable) < 2:
        return 0.0
    samples = array.array("h")
    samples.frombytes(usable)
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return 0.0
    mean_square = sum(sample * sample for sample in samples) / len(samples)
    return min(1.0, math.sqrt(mean_square) / 6000.0)


def _cap_internal_mic_boost() -> None:
    """Keep ALC298 Internal Mic Boost at 0.

    On Surface (and similar) laptops, PipeWire merges Internal Mic Boost into
    the capture volume. A 100% mic slider then rails the ADC, so Whisper sits
    on clipped noise and the UI looks hung. Forcing boost off is harmless when
    the control is absent.
    """
    amixer = shutil.which("amixer")
    if not amixer:
        return
    for control in ("Internal Mic Boost", "Int Mic Boost", "Mic Boost"):
        result = subprocess.run(
            [amixer, "-c", "0", "sset", control, "0"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            log.info("set %s to 0", control)
            return
