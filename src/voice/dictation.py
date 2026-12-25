"""Pause Chat/Files while this process is dictating."""

from __future__ import annotations

import json
import os
from pathlib import Path


def flag_path() -> Path:
    return Path.home() / ".config" / "marvinos" / "dictation-active"


def proc_starttime(pid: int | None = None) -> int | None:
    target = int(pid if pid is not None else os.getpid())
    try:
        raw = Path(f"/proc/{target}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    rparen = raw.rfind(")")
    if rparen < 0:
        return None
    fields = raw[rparen + 2 :].split()
    if len(fields) < 20:
        return None
    try:
        return int(fields[19])
    except (TypeError, ValueError):
        return None


def begin_dictation() -> None:
    """Mark this Voice PID as the live dictation owner."""
    path = flag_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"pid": os.getpid()}
    starttime = proc_starttime()
    if starttime is not None:
        payload["starttime"] = starttime
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)
    path.chmod(0o600)


def end_dictation() -> None:
    path = flag_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    owner = data.get("pid") if isinstance(data, dict) else None
    if owner not in (None, os.getpid()):
        return
    try:
        path.unlink()
    except OSError:
        pass
