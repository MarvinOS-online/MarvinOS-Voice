"""Command-line options for launching MarvinOS Voice."""

from __future__ import annotations

import argparse
import contextlib
from dataclasses import dataclass
from io import StringIO

from voice.settings import LANGUAGES

_LANGUAGE_CODES = {code for code, _label in LANGUAGES}
_LANGUAGE_NAMES = {label.lower(): code for code, label in LANGUAGES}
_LANGUAGE_NAMES["auto"] = ""
_LANGUAGE_NAMES["auto-detect"] = ""
_LANGUAGE_NAMES["autodetect"] = ""


class CliError(Exception):
    def __init__(self, message: str, status: int = 2) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class CliOptions:
    help: bool = False
    version: bool = False
    grammar: bool | None = None
    organize: bool | None = None
    save_recording: bool | None = None
    save_memo: bool | None = None
    language: str | None = None
    listen: bool = False
    stop: bool = False
    toggle: bool = False
    dismiss_when_done: bool = False
    read: bool = False
    preferences: bool = False
    voice: bool = False


def language_help() -> str:
    codes = []
    for code, label in LANGUAGES:
        codes.append("auto" if code == "" else code)
        codes.append(label.lower())
    return ", ".join(dict.fromkeys(codes))


def parse_language(value: str) -> str:
    raw = value.strip()
    lowered = raw.lower()
    if lowered in _LANGUAGE_NAMES:
        return _LANGUAGE_NAMES[lowered]
    if raw in _LANGUAGE_CODES:
        return raw
    if lowered in _LANGUAGE_CODES:
        return lowered
    raise CliError(f"Unknown language {value!r}. Use one of: {language_help()}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marvinos-voice",
        description=(
            "Open MarvinOS Voice. If it is already running, bring that window "
            "forward and apply these options."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  marvinos-voice\n"
            "  marvinos-voice --grammar --organize\n"
            "  marvinos-voice --save-recording --save-memo\n"
            "  marvinos-voice --grammar --language es --listen\n"
            "  marvinos-voice --toggle --dismiss-when-done\n"
            "  marvinos-voice --read\n"
            "  marvinos-voice --no-grammar --no-organize\n"
        ),
        add_help=True,
    )
    parser.add_argument("--version", action="store_true", help="Show the version and exit")
    parser.add_argument(
        "--grammar",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Turn Grammar on or off",
    )
    parser.add_argument(
        "--organize",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Turn Organize on or off",
    )
    parser.add_argument(
        "--save-recording",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Turn Save recording on or off",
    )
    parser.add_argument(
        "--save-memo",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Turn Save memo on or off",
    )
    parser.add_argument(
        "--language",
        metavar="LANG",
        help=f"Dictation language ({language_help()})",
    )
    parser.add_argument(
        "-l",
        "--listen",
        action="store_true",
        help="Press Listen: start recording, or stop if already recording",
    )
    parser.add_argument(
        "--stop",
        action="store_true",
        help="Stop the current dictation and transcribe it",
    )
    parser.add_argument(
        "--toggle",
        action="store_true",
        help="Press Listen: start recording, or stop if already recording",
    )
    parser.add_argument(
        "--dismiss-when-done",
        action="store_true",
        help="Minimize the window after the finished dictation is copied",
    )
    parser.add_argument(
        "-r",
        "--read",
        action="store_true",
        help="Read the clipboard aloud",
    )
    parser.add_argument(
        "--preferences",
        action="store_true",
        help="Open dictation language preferences",
    )
    parser.add_argument(
        "--voice",
        action="store_true",
        help="Open the Chat and Files voice dialog",
    )
    return parser


def parse_cli(argv: list[str]) -> CliOptions:
    if any(arg in ("-h", "--help") for arg in argv):
        return CliOptions(help=True)
    parser = build_parser()
    stderr = StringIO()
    try:
        with contextlib.redirect_stderr(stderr):
            parsed = parser.parse_args(argv)
    except SystemExit as exc:
        status = int(exc.code) if isinstance(exc.code, int) else 2
        message = stderr.getvalue().strip() or parser.format_usage().strip()
        raise CliError(message, status) from exc

    if parsed.listen and parsed.stop:
        raise CliError("Use either --listen or --stop.")
    if parsed.listen and parsed.toggle:
        raise CliError("Use either --listen or --toggle.")
    if parsed.stop and parsed.toggle:
        raise CliError("Use either --stop or --toggle.")
    if parsed.listen and parsed.read:
        raise CliError("Use either --listen or --read.")
    if parsed.stop and parsed.read:
        raise CliError("Use either --stop or --read.")
    if parsed.toggle and parsed.read:
        raise CliError("Use either --toggle or --read.")

    language = parse_language(parsed.language) if parsed.language is not None else None
    return CliOptions(
        version=parsed.version,
        grammar=parsed.grammar,
        organize=parsed.organize,
        save_recording=parsed.save_recording,
        save_memo=parsed.save_memo,
        language=language,
        listen=parsed.listen,
        stop=parsed.stop,
        toggle=parsed.toggle,
        dismiss_when_done=parsed.dismiss_when_done,
        read=parsed.read,
        preferences=parsed.preferences,
        voice=parsed.voice,
    )


def format_help() -> str:
    return build_parser().format_help()
