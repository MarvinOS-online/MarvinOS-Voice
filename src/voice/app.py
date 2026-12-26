"""Application entry point."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, Gtk

from voice import __version__
from voice.cli import CliError, format_help, parse_cli
from voice.dictation import end_dictation
from voice.paste import capture_paste_target
from voice.recorder import Recorder
from voice.rewrite import Rewriter
from voice.settings import Settings
from voice.speaker import Speaker
from voice.transcribe import Transcriber
from voice.window import VoiceWindow

log = logging.getLogger(__name__)


class VoiceApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="com.marvinos.Voice",
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.settings = Settings()
        self.recorder = Recorder()
        self.transcriber = Transcriber()
        self.rewriter = Rewriter()
        self.speaker = Speaker()
        self.connect("startup", self._on_startup)
        self.connect("activate", self._on_activate)
        self.connect("command-line", self._on_command_line)
        self.connect("shutdown", self._on_shutdown)

    def _on_startup(self, _app) -> None:
        self._load_icons()
        self._load_css()
        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", self._on_about)
        self.add_action(about)

    def _on_activate(self, _app) -> None:
        window = self._ensure_window()
        window.present()

    def _ensure_window(self) -> VoiceWindow:
        window = self.props.active_window
        if window is None:
            window = VoiceWindow(
                self,
                self.settings,
                self.recorder,
                self.transcriber,
                self.speaker,
                self.rewriter,
            )
        return window

    def _on_command_line(self, _app, command_line) -> int:
        argv = list(command_line.get_arguments())[1:]
        try:
            options = parse_cli(argv)
        except CliError as exc:
            command_line.printerr_literal(f"{exc}\n")
            command_line.set_exit_status(exc.status)
            return exc.status
        if options.help:
            command_line.print_literal(format_help())
            return 0
        if options.version:
            command_line.print_literal(f"{__version__}\n")
            return 0
        paste_target = None
        if options.listen or options.toggle:
            paste_target = capture_paste_target()
        window = self._ensure_window()
        window.remember_paste_target_if_starting(options, paste_target)
        window.present()
        window.apply_cli(options)
        return 0

    def _on_shutdown(self, _app) -> None:
        window = self.props.active_window
        if window is not None and hasattr(window, "restore_output"):
            window.restore_output()
        self.speaker.close()
        self.recorder.close()
        end_dictation()

    def _on_about(self, _action, _parameter) -> None:
        window = self.props.active_window
        dialog = Adw.AboutDialog(
            application_name="MarvinOS Voice",
            application_icon="audio-input-microphone",
            version=__version__,
            comments=(
                "Press Listen, speak, then Stop. MarvinOS Voice transcribes the recording "
                "with the local Whisper service and copies the words to the clipboard. "
                "Listen mutes the speakers until Stop. Grammar and Organize can stay on "
                "and rewrite each dictation with the MarvinOS AI model. "
                "Save recording and Save memo can stay on and write files to Documents. "
                "Read clipboard speaks whatever text is copied, using the Chat and Files voice."
            ),
        )
        dialog.present(window)

    def _load_icons(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        theme = Gtk.IconTheme.get_for_display(display)
        theme.add_search_path(str(Path(__file__).resolve().parent / "icons"))

    def _load_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).with_name("style.css")))
        display = Gdk.Display.get_default()
        if display is None:
            return
        Gtk.StyleContext.add_provider_for_display(
            display,
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        options = parse_cli(sys.argv[1:])
    except CliError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(exc.status) from exc
    if options.help:
        print(format_help(), end="")
        raise SystemExit(0)
    if options.version:
        print(__version__)
        raise SystemExit(0)
    app = VoiceApplication()
    raise SystemExit(app.run(sys.argv))
