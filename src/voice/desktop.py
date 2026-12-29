"""Load MarvinOS desktop helpers and current Chat/Files prefs."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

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
        "2026.12.26.2053 or newer, then run marvinos-setup."
    )


def load_desktop_config() -> dict[str, Any]:
    ensure_desktop_helpers()
    from config import load as load_config

    return load_config()


def desktop_client():
    ensure_desktop_helpers()
    from net import Client

    client = Client.from_config(load_desktop_config())
    from voice.gpu_session import current_lease

    lease_id = current_lease()
    if lease_id and hasattr(client, "gpu_lease"):
        client.gpu_lease = lease_id
    return client


def llm_health(role: str = "text") -> dict[str, Any]:
    client = desktop_client()
    if hasattr(client, "llm_health"):
        health = client.llm_health(role)
        return health if isinstance(health, dict) else {}
    health = client.request("GET", "/file-api/llm/health", query={"role": role}, timeout=20)
    return health if isinstance(health, dict) else {}


def llm_chat(
    messages: list[dict[str, Any]],
    *,
    role: str = "text",
    model: str = "",
    options: dict[str, Any] | None = None,
    keep_alive: str = "15m",
    timeout: float = 240,
) -> dict[str, Any]:
    client = desktop_client()
    body = {
        "role": role,
        "priority": "interactive",
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": keep_alive,
        "options": options or {},
    }
    helper = getattr(client, "llm_chat", None)
    if callable(helper):
        try:
            reply = helper(
                messages,
                role=role,
                model=model,
                options=options,
                keep_alive=keep_alive,
                timeout=timeout,
            )
            return reply if isinstance(reply, dict) else {}
        except TypeError:
            log.info("desktop Client.llm_chat() rejected the request body; posting /llm/chat directly")
    reply = client.request("POST", "/file-api/llm/chat", json_body=body, timeout=timeout)
    return reply if isinstance(reply, dict) else {}


def whisper_ready() -> tuple[bool, str]:
    try:
        client = desktop_client()
        health = client.request("GET", "/whisper/health", timeout=20) or {}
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
