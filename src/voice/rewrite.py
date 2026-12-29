"""Rewrite dictation with the MarvinOS text model through File API."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from gi.repository import GLib

from voice.desktop import llm_chat, llm_health
from voice.gpu_session import coding_hold_active, ensure_held

log = logging.getLogger(__name__)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

GRAMMAR_SYSTEM = (
    "You correct dictated speech. Fix grammar, spelling, punctuation, and clear "
    "speech-to-text word substitutions, including homophones and misheard words, "
    "when the intended word is obvious from context. Keep the speaker's meaning, "
    "wording, and tone. Do not add new ideas, headings, or commentary. "
    "Return only the corrected text."
)

ORGANIZE_SYSTEM = (
    "You organize dictated speech into a clear essay. Group related ideas and "
    "rearrange them into logical paragraphs when needed. If the same topic is "
    "mentioned in more than one place, gather those sentences together. When "
    "the speaker jumps between topics, put each topic in its own paragraph. Keep the original "
    "speaker's voice: stay in the same person and tense, keep their vocabulary, "
    "and do not make the writing more formal than they were. Fix only the "
    "grammar needed to read it as prose. Do not invent facts, examples, or "
    "opinions. Do not add essay-style transitions such as First, Additionally, "
    "Moreover, or In conclusion unless the speaker used them. Do not add a "
    "title unless the speaker already gave one. Return only the organized essay."
)

GRAMMAR_USER = (
    "Correct this dictation. Fix grammar and clear word substitutions. "
    "Return only the corrected text.\n\n"
)
ORGANIZE_USER = (
    "Organize this dictation into paragraphs. Keep the speaker's words and voice. "
    "If they talked about more than one topic, give each topic its own paragraph. "
    "If the same topic comes up more than once, put those parts together. "
    "Do not add First, Additionally, Moreover, or Moving on unless they said them. "
    "Return only the organized essay.\n\n"
)


class Rewriter:
    def grammar(self, text: str, on_done) -> None:
        self._run(
            "grammar",
            text,
            GRAMMAR_SYSTEM,
            GRAMMAR_USER,
            {"temperature": 0.1, "num_predict": 4096},
            on_done,
        )

    def organize(self, text: str, on_done) -> None:
        self._run(
            "organize",
            text,
            ORGANIZE_SYSTEM,
            ORGANIZE_USER,
            {"temperature": 0.2, "num_predict": 4096},
            on_done,
        )

    def _run(
        self,
        kind: str,
        text: str,
        system: str,
        user_prefix: str,
        options: dict[str, Any],
        on_done,
    ) -> None:
        source = (text or "").strip()

        def work() -> None:
            try:
                result = rewrite_text(source, system=system, user_prefix=user_prefix, options=options)
                _deliver(on_done, result, None)
            except Exception as exc:
                log.exception("%s rewrite failed", kind)
                _deliver(on_done, "", str(exc))

        threading.Thread(target=work, name=f"voice-{kind}", daemon=True).start()


def rewrite_text(
    text: str,
    *,
    system: str,
    user_prefix: str = "",
    options: dict[str, Any] | None = None,
) -> str:
    source = (text or "").strip()
    if not source:
        raise RuntimeError("There's nothing to rewrite.")
    if coding_hold_active():
        raise RuntimeError("Grammar and Organize are unavailable while the coding agent is using the GPU.")
    ensure_held("rewrite")
    ready, detail = model_ready()
    if not ready:
        raise RuntimeError(detail)
    data = llm_chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": f"{user_prefix}{source}"},
        ],
        options=options or {"temperature": 0.2, "num_predict": 4096},
        timeout=240,
    )
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    result = _clean_model_text(str(message.get("content") or data.get("response") or ""))
    if not result:
        raise RuntimeError("The AI model returned no text.")
    return result


def model_ready() -> tuple[bool, str]:
    try:
        health = llm_health("text")
    except Exception as extra:  # noqa: BLE001
        return False, (
            "MarvinOS AI is not ready. Finish MarvinOS Setup, then try again. "
            f"({extra})"
        )
    if not isinstance(health, dict) or not health.get("ok"):
        detail = ""
        if isinstance(health, dict):
            detail = str(health.get("detail") or health.get("error") or "").strip()
        suffix = f" ({detail})" if detail else ""
        return False, f"MarvinOS AI is not ready. Finish MarvinOS Setup, then try again.{suffix}"
    return True, ""


def _clean_model_text(text: str) -> str:
    cleaned = _THINK_RE.sub("", text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _deliver(on_done, text: str, error: str | None) -> None:
    def finish() -> bool:
        on_done(text, error)
        return False

    GLib.idle_add(finish)
