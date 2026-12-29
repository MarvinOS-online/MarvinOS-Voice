"""Hold this host's Ollama GPU with the same File API lease Chat uses."""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

OWNER = "voice"
TTL_SEC = 45
REFRESH_SEC = 12.0
ACQUIRE_RETRIES = 8
ACQUIRE_WAIT_SEC = 0.4
CODING_HOLD_OWNERS = frozenset({"marvinos-coder", "marvinos-coder-dev"})
GRAMMAR_HOLD_TOOLTIP = "Grammar is unavailable while the coding agent is using the GPU."
GRAMMAR_TOOLTIP = "Keep grammar correction on for each dictation."
ORGANIZE_HOLD_TOOLTIP = "Organize is unavailable while the coding agent is using the GPU."
ORGANIZE_TOOLTIP = "Keep essay organization on for each dictation"


class GpuSession:
    def __init__(self) -> None:
        self.lease_id = ""
        self._reason = ""
        self._wanted = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._acquire_thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def acquire_later(self, reason: str) -> None:
        """Ask for the GPU without blocking the window or the microphone."""
        clean_reason = (reason or "").strip() or "voice"
        with self._lock:
            self._wanted = True
            self._reason = clean_reason
            if self.lease_id:
                return
            thread = self._acquire_thread
            if thread is not None and thread.is_alive():
                return
            thread = threading.Thread(
                target=self._acquire_worker,
                args=(clean_reason,),
                name="marvinos-voice-gpu-acquire",
                daemon=True,
            )
            self._acquire_thread = thread
        thread.start()

    def acquire(self, reason: str, *, retries: int = 1) -> bool:
        """Reserve the GPU. Chat logs and continues if acquire fails; Voice can retry."""
        clean_reason = (reason or "").strip() or "voice"
        with self._lock:
            self._wanted = True
            self._reason = clean_reason
            if self.lease_id:
                return True
        attempts = max(1, int(retries))
        last_error = ""
        for attempt in range(attempts):
            if not self._wanted:
                return False
            try:
                held = _gpu_session_call(
                    "acquire",
                    owner=OWNER,
                    reason=clean_reason,
                    ttl_sec=TTL_SEC,
                    timeout=20,
                )
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                if attempt + 1 < attempts:
                    time.sleep(ACQUIRE_WAIT_SEC)
                    continue
                log.info("gpu session acquire failed: %s", last_error)
                return False
            lease_id = str((held or {}).get("lease_id") or "").strip()
            if not lease_id:
                last_error = "File API returned no lease"
                if attempt + 1 < attempts:
                    time.sleep(ACQUIRE_WAIT_SEC)
                    continue
                log.info("gpu session acquire failed: %s", last_error)
                return False
            with self._lock:
                wanted = self._wanted
                if wanted:
                    self.lease_id = lease_id
                    self._reason = clean_reason
            if not wanted:
                _release_lease(lease_id)
                return False
            self._ensure_refresh()
            return True
        return False

    def ensure(self, reason: str, *, retries: int = ACQUIRE_RETRIES) -> bool:
        if self.lease_id:
            return True
        thread = self._acquire_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=25)
            if self.lease_id:
                return True
        return self.acquire(reason, retries=retries)

    def release(self) -> None:
        with self._lock:
            lease_id = self.lease_id
            self.lease_id = ""
            self._reason = ""
            self._wanted = False
        self._stop.set()
        if not lease_id:
            return
        _release_lease(lease_id)

    def held(self) -> bool:
        return bool(self.lease_id)

    def _acquire_worker(self, reason: str) -> None:
        self.acquire(reason, retries=ACQUIRE_RETRIES)

    def _ensure_refresh(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive() and not self._stop.is_set():
            return
        self._stop.clear()
        thread = threading.Thread(
            target=self._refresh_loop,
            name="marvinos-voice-gpu-session",
            daemon=True,
        )
        self._thread = thread
        thread.start()

    def _refresh_loop(self) -> None:
        next_refresh = time.time() + REFRESH_SEC
        while not self._stop.wait(2.0):
            lease_id = self.lease_id
            if not lease_id or not self._wanted:
                return
            if time.time() < next_refresh:
                continue
            next_refresh = time.time() + REFRESH_SEC
            try:
                _gpu_session_call(
                    "refresh",
                    lease_id=lease_id,
                    ttl_sec=TTL_SEC,
                    timeout=10,
                )
            except Exception as exc:  # noqa: BLE001
                log.info("gpu session refresh failed: %s", exc)
                if self._wanted:
                    self.acquire(self._reason or "voice", retries=ACQUIRE_RETRIES)


def current_lease() -> str:
    session = _SESSION
    return session.lease_id if session is not None else ""


def bind(session: GpuSession | None) -> None:
    global _SESSION
    _SESSION = session


def ensure_held(reason: str) -> bool:
    session = _SESSION
    if session is None:
        return False
    return session.ensure(reason)


def gpu_session_status() -> dict:
    from voice.desktop import desktop_client

    client = desktop_client()
    helper = getattr(client, "gpu_session", None)
    if callable(helper):
        reply = helper("status")
        return reply if isinstance(reply, dict) else {}
    reply = client.request("GET", "/file-api/gpu/session", timeout=10)
    return reply if isinstance(reply, dict) else {}


def coding_hold_active(previous: bool = False) -> bool:
    """True when the coder owns the GPU. Voice, Chat, and other owners are ignored."""
    try:
        status = gpu_session_status()
    except Exception as exc:  # noqa: BLE001
        log.info("gpu session status failed: %s", exc)
        return previous
    if not status.get("active"):
        return False
    owner = str(status.get("owner") or "").strip()
    return owner in CODING_HOLD_OWNERS


_SESSION: GpuSession | None = None


def _gpu_session_call(action: str, **kwargs) -> dict:
    from voice.desktop import desktop_client

    client = desktop_client()
    helper = getattr(client, "gpu_session", None)
    if callable(helper):
        reply = helper(action, **kwargs)
        return reply if isinstance(reply, dict) else {}
    body = {
        "action": action,
        "owner": kwargs.get("owner") or "",
        "reason": kwargs.get("reason") or "",
        "lease_id": kwargs.get("lease_id") or "",
    }
    if kwargs.get("ttl_sec") is not None:
        body["ttl_sec"] = kwargs["ttl_sec"]
    reply = client.request(
        "POST",
        "/file-api/gpu/session",
        json_body=body,
        timeout=kwargs.get("timeout") or 20,
    )
    return reply if isinstance(reply, dict) else {}


def _release_lease(lease_id: str) -> None:
    try:
        _gpu_session_call("release", lease_id=lease_id, timeout=10)
    except Exception as exc:  # noqa: BLE001
        log.info("gpu session release failed: %s", exc)
