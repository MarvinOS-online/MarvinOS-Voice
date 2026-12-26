"""Dictation language and sticky toggles stored next to the other MarvinOS desktop settings."""

from __future__ import annotations

import json
import os
from pathlib import Path

LANGUAGES: tuple[tuple[str, str], ...] = (
    ("en", "English"),
    ("es", "Spanish"),
    ("fr", "French"),
    ("de", "German"),
    ("pt", "Portuguese"),
    ("it", "Italian"),
    ("nl", "Dutch"),
    ("pl", "Polish"),
    ("ru", "Russian"),
    ("zh", "Chinese"),
    ("ja", "Japanese"),
    ("ko", "Korean"),
    ("", "Auto-detect"),
)


class Settings:
    def __init__(self) -> None:
        config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        self.path = config_home / "marvinos" / "voice.json"
        self.language = "en"
        self.grammar = False
        self.organize = False
        self.save_recording = False
        self.save_memo = False
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        language = raw.get("language", "en")
        self.language = language if language in {code for code, _ in LANGUAGES} else "en"
        self.grammar = bool(raw.get("grammar", False))
        self.organize = bool(raw.get("organize", False))
        self.save_recording = bool(raw.get("save_recording", False))
        self.save_memo = bool(raw.get("save_memo", False))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "language": self.language,
            "grammar": self.grammar,
            "organize": self.organize,
            "save_recording": self.save_recording,
            "save_memo": self.save_memo,
        }
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)
