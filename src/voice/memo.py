"""Name and save dictation memos and recordings."""

from __future__ import annotations

import logging
import os
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path

from gi.repository import GLib

from voice.rewrite import _clean_model_text, model_ready
from voice.desktop import llm_chat

log = logging.getLogger(__name__)

NAME_SYSTEM = (
    "You name a memo file. Return only a short filename stem: three to six "
    "lowercase words joined by hyphens. No extension, folder, quotes, or extra "
    "text. Use the memo topic."
)
NAME_USER = "Name this memo. Return only the filename stem.\n\n"

_UNSAFE = re.compile(r"[^a-z0-9]+")
_WORD = re.compile(r"[A-Za-z0-9]+")


def documents_dir() -> Path:
    raw = os.environ.get("XDG_DOCUMENTS_DIR", "").strip()
    if raw:
        return Path(raw.replace("$HOME", str(Path.home()))).expanduser()
    return Path.home() / "Documents"


def memos_dir() -> Path:
    path = documents_dir() / "MarvinOS Voice"
    path.mkdir(parents=True, exist_ok=True)
    return path


def fallback_stem(text: str) -> str:
    words = [word.lower() for word in _WORD.findall(text or "")][:5]
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    if words:
        return safe_stem("-".join(words) + "-" + stamp)
    return f"memo-{stamp}"


def safe_stem(name: str) -> str:
    cleaned = (name or "").strip().strip("\"'`")
    cleaned = cleaned.splitlines()[0] if cleaned else ""
    if ":" in cleaned and len(cleaned.split(":", 1)[0]) < 20:
        cleaned = cleaned.split(":", 1)[1]
    cleaned = Path(cleaned).name
    cleaned = re.sub(r"\.(txt|md|wav|text)$", "", cleaned, flags=re.IGNORECASE)
    cleaned = _UNSAFE.sub("-", cleaned.lower()).strip("-")
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    return cleaned[:60].strip("-")


def unique_stem(directory: Path, stem: str, suffixes: tuple[str, ...]) -> str:
    base = safe_stem(stem) or fallback_stem("")
    candidate = base
    index = 2
    while any((directory / f"{candidate}{suffix}").exists() for suffix in suffixes):
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def suggest_stem(text: str) -> str:
    source = (text or "").strip()
    fallback = fallback_stem(source)
    if not source:
        return fallback
    ready, _detail = model_ready()
    if not ready:
        return fallback
    from voice.gpu_session import ensure_held

    ensure_held("save")
    try:
        data = llm_chat(
            [
                {"role": "system", "content": NAME_SYSTEM},
                {"role": "user", "content": f"{NAME_USER}{source}"},
            ],
            options={"temperature": 0.1, "num_predict": 64},
            timeout=240,
        )
    except Exception:
        log.exception("memo filename suggestion failed")
        return fallback
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    suggested = safe_stem(_clean_model_text(str(message.get("content") or data.get("response") or "")))
    return suggested or fallback


def save_outputs(
    *,
    text: str,
    recording_path: str | None,
    save_memo: bool,
    save_recording: bool,
) -> dict[str, str]:
    if not save_memo and not save_recording:
        return {}
    directory = memos_dir()
    suffixes: list[str] = []
    if save_memo:
        suffixes.append(".txt")
    if save_recording:
        suffixes.append(".wav")
    stem = unique_stem(directory, suggest_stem(text), tuple(suffixes))
    saved: dict[str, str] = {"stem": stem, "directory": str(directory)}
    if save_memo:
        memo_text = (text or "").strip()
        if not memo_text:
            raise RuntimeError("There's no memo text to save.")
        memo_path = directory / f"{stem}.txt"
        memo_path.write_text(memo_text + "\n", encoding="utf-8")
        saved["memo"] = str(memo_path)
    if save_recording:
        if not recording_path or not Path(recording_path).is_file():
            raise RuntimeError("There's no recording to save.")
        wav_path = directory / f"{stem}.wav"
        shutil.copy2(recording_path, wav_path)
        saved["recording"] = str(wav_path)
    return saved


def save_outputs_async(
    *,
    text: str,
    recording_path: str | None,
    save_memo: bool,
    save_recording: bool,
    on_done,
) -> None:
    def work() -> None:
        try:
            result = save_outputs(
                text=text,
                recording_path=recording_path,
                save_memo=save_memo,
                save_recording=save_recording,
            )
            _deliver(on_done, result, None)
        except Exception as exc:
            log.exception("saving memo outputs failed")
            _deliver(on_done, {}, str(exc))

    threading.Thread(target=work, name="voice-save", daemon=True).start()


def _deliver(on_done, result: dict[str, str], error: str | None) -> None:
    def finish() -> bool:
        on_done(result, error)
        return False

    GLib.idle_add(finish)
