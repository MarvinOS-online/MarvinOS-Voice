"""Application entry point."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, Gtk

from voice import __version__
from voice.dictation import end_dictation
from voice.recorder import Recorder
from voice.settings import Settings
from voice.speaker import Speaker
from voice.transcribe import Transcriber
from voice.window import VoiceWindow

log = logging.getLogger(__name__)


class VoiceApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="com.marvinos.Voice", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.settings = Settings()
        self.recorder = Recorder()
        self.transcriber = Transcriber()
        self.speaker = Speaker()
        self.connect("startup", self._on_startup)
        self.connect("activate", self._on_activate)
        self.connect("shutdown", self._on_shutdown)

    def _on_startup(self, _app) -> None:
        self._load_icons()
        self._load_css()
        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", self._on_about)
        self.add_action(about)

    def _on_activate(self, _app) -> None:
        window = self.props.active_window
        if window is None:
            window = VoiceWindow(self, self.settings, self.recorder, self.transcriber, self.speaker)
        window.present()

    def _on_shutdown(self, _app) -> None:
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
    app = VoiceApplication()
    raise SystemExit(app.run(sys.argv))
