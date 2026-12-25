"""Load MarvinOS desktop speech helpers and current Chat/Files prefs."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_HELPER_NAMES = ("config.py", "net.py", "voice_tts.py", "voice_prefs.py")


def desktop_lib_dirs() -> list[Path]:
    here = Path(__file__).resolve()
    return [
        Path("/usr/lib/marvinos-desktop"),
        here.parents[3] / "MarvinOS-AIFS" / "desktop" / "gnome",
    ]


def ensure_desktop_helpers() -> Path:
    for directory in desktop_lib_dirs():
        if all((directory / name).is_file() for name in _HELPER_NAMES):
            path = str(directory)
            if path not in sys.path:
                sys.path.insert(0, path)
            return directory
    raise RuntimeError(
        "MarvinOS desktop helpers are missing. Install marvinos-desktop "
        "2026.12.25.0143 or newer, then run marvinos-setup."
    )


def load_desktop_config() -> dict[str, Any]:
    ensure_desktop_helpers()
    from config import load as load_config

    return load_config()


def desktop_client():
    ensure_desktop_helpers()
    from net import Client

    return Client.from_config(load_desktop_config())


def whisper_ready() -> tuple[bool, str]:
    try:
        client = desktop_client()
        health = client.request("GET", "/whisper/health", timeout=5) or {}
    except Exception as exc:  # noqa: BLE001
        return False, (
            "MarvinOS Whisper is not ready. Finish MarvinOS Setup, then try again. "
            f"({exc})"
        )
    if str(health.get("status") or "") != "ok":
        return False, "MarvinOS Whisper is not ready. Finish MarvinOS Setup, then try again."
    return True, ""


def speech_ready() -> tuple[bool, str]:
    try:
        client = desktop_client()
        voices = client.list_voices() or {}
    except Exception as exc:  # noqa: BLE001
        return False, (
            "MarvinOS speech is not ready. Finish MarvinOS Setup, then try again. "
            f"({exc})"
        )
    if not isinstance(voices, dict):
        return False, "MarvinOS speech is not ready. Finish MarvinOS Setup, then try again."
    return True, ""
