"""Mute the default speakers while Listen is recording."""

from __future__ import annotations

import logging
import shutil
import subprocess

log = logging.getLogger(__name__)


class OutputMute:
    def __init__(self) -> None:
        self._owned = False

    def mute_for_listen(self) -> None:
        muted = _sink_muted()
        if muted:
            self._owned = False
            return
        if muted is None:
            log.info("couldn't read speaker mute state; muting anyway")
        if _set_sink_muted(True):
            self._owned = True
        else:
            log.info("couldn't mute speakers for dictation")

    def restore(self) -> None:
        if not self._owned:
            return
        if _set_sink_muted(False):
            self._owned = False
            return
        log.info("couldn't unmute speakers after dictation")


def _sink_muted() -> bool | None:
    if shutil.which("wpctl"):
        result = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        if result is not None:
            return "[MUTED]" in result
    if shutil.which("pactl"):
        result = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
        if result is not None:
            return "yes" in result.lower()
    return None


def _set_sink_muted(muted: bool) -> bool:
    flag = "1" if muted else "0"
    if shutil.which("wpctl") and _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", flag]) is not None:
        return True
    pactl_flag = "1" if muted else "0"
    if shutil.which("pactl") and _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", pactl_flag]) is not None:
        return True
    return False


def _run(command: list[str]) -> str | None:
    try:
        proc = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.info("%s failed: %s", command[0], exc)
        return None
    if proc.returncode != 0:
        log.info("%s failed: %s", command[0], (proc.stderr or proc.stdout).strip())
        return None
    return (proc.stdout or "").strip()
