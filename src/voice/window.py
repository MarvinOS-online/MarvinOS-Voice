"""Main window."""

from __future__ import annotations

import logging
import threading
import time

from gi.repository import Adw, Gio, GLib, Gtk

from voice.desktop import desktop_client, ensure_desktop_helpers, load_desktop_config, speech_ready, whisper_ready
from voice.dictation import begin_dictation, end_dictation
from voice.recorder import Recorder, remove_recording
from voice.settings import LANGUAGES, Settings
from voice.speaker import MAX_CHARS, Speaker
from voice.transcribe import Transcriber

log = logging.getLogger(__name__)

MIN_RECORDING_SECONDS = 0.3


class VoiceWindow(Adw.ApplicationWindow):
    def __init__(self, application, settings: Settings, recorder: Recorder, transcriber: Transcriber, speaker: Speaker) -> None:
        super().__init__(application=application, title="MarvinOS Voice", default_width=440, default_height=640)
        self.settings = settings
        self.recorder = recorder
        self.transcriber = transcriber
        self.speaker = speaker
        self._state = "idle"
        self._closed = False
        self._started_at = 0.0
        self._timer_id = 0
        self._recording_path: str | None = None

        self._build_ui()
        self._add_actions()
        self._set_state("idle")
        self.connect("close-request", self._on_close)
        self._refresh_banner()

    def _build_ui(self) -> None:
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle.new("MarvinOS Voice", "Dictate and listen"))

        menu = Gio.Menu()
        menu.append("Preferences", "win.preferences")
        menu.append("Voice…", "win.voice")
        menu.append("About MarvinOS Voice", "app.about")
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        menu_button.set_tooltip_text("Menu")
        header.pack_end(menu_button)

        self.hero = Gtk.Image(icon_name="audio-input-microphone-symbolic", pixel_size=72)
        self.hero.set_halign(Gtk.Align.CENTER)
        self.hero.add_css_class("dim-label")

        self.status = Gtk.Label(label="Ready")
        self.status.set_halign(Gtk.Align.CENTER)
        self.status.add_css_class("title-2")
        self.status.set_wrap(True)

        self.hint = Gtk.Label(label="Ctrl+Shift+L listens and copies. Ctrl+Shift+R reads the clipboard.")
        self.hint.add_css_class("dim-label")
        self.hint.set_halign(Gtk.Align.CENTER)
        self.hint.set_wrap(True)
        self.hint.set_justify(Gtk.Justification.CENTER)

        self.level = Gtk.LevelBar(min_value=0, max_value=1)
        self.level.set_value(0)
        self.level.add_css_class("voice-level")
        self.level.set_visible(False)

        self.spinner = Adw.Spinner()
        self.spinner.set_visible(False)
        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_row.set_halign(Gtk.Align.CENTER)
        status_row.append(self.spinner)
        status_row.append(self.status)

        self.listen_button = Gtk.Button()
        self.listen_button.add_css_class("pill")
        self.listen_button.add_css_class("voice-action")
        self.listen_button.set_hexpand(True)
        self.listen_button.connect("clicked", self._on_listen_clicked)

        self.read_button = Gtk.Button()
        self.read_button.add_css_class("pill")
        self.read_button.add_css_class("voice-action")
        self.read_button.set_hexpand(True)
        self.read_button.connect("clicked", self._on_read_clicked)

        self.banner = Adw.Banner(title="Finish MarvinOS Setup so dictation can use the local speech service.")
        self.banner.set_revealed(False)

        transcript_label = Gtk.Label(label="Transcript", xalign=0)
        transcript_label.add_css_class("heading")
        self.copy_button = Gtk.Button(label="Copy")
        self.copy_button.add_css_class("flat")
        self.copy_button.set_tooltip_text("Copy the transcript")
        self.copy_button.connect("clicked", self._on_copy_clicked)
        transcript_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        transcript_header.append(transcript_label)
        transcript_header.append(self.copy_button)
        transcript_label.set_hexpand(True)

        self.buffer = Gtk.TextBuffer()
        self.buffer.connect("changed", self._on_buffer_changed)
        view = Gtk.TextView(
            buffer=self.buffer,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            editable=True,
            top_margin=12,
            bottom_margin=12,
            left_margin=12,
            right_margin=12,
        )
        view.add_css_class("transcript")
        scrolled = Gtk.ScrolledWindow(vexpand=True, min_content_height=160, child=view)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.add_css_class("card")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content.set_margin_top(18)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.append(self.hero)
        content.append(status_row)
        content.append(self.hint)
        content.append(self.level)
        content.append(self.listen_button)
        content.append(self.read_button)
        content.append(transcript_header)
        content.append(scrolled)

        clamp = Adw.Clamp(maximum_size=460, child=content)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.append(self.banner)
        body.append(clamp)
        toolbar = Adw.ToolbarView(content=body)
        toolbar.add_top_bar(header)

        self.toasts = Adw.ToastOverlay(child=toolbar)
        self.set_content(self.toasts)
        self._on_buffer_changed(self.buffer)

    def _add_actions(self) -> None:
        listen = Gio.SimpleAction.new("listen", None)
        listen.connect("activate", lambda *_args: self._on_listen_clicked())
        read = Gio.SimpleAction.new("read", None)
        read.connect("activate", lambda *_args: self._on_read_clicked())
        preferences = Gio.SimpleAction.new("preferences", None)
        preferences.connect("activate", lambda *_args: self._open_preferences())
        voice = Gio.SimpleAction.new("voice", None)
        voice.connect("activate", lambda *_args: self._open_voice_prefs())
        self.add_action(listen)
        self.add_action(read)
        self.add_action(preferences)
        self.add_action(voice)
        self.get_application().set_accels_for_action("win.listen", ["<Primary><Shift>l", "F8"])
        self.get_application().set_accels_for_action("win.read", ["<Primary><Shift>r", "F9"])

    def _set_state(self, state: str) -> None:
        self._state = state
        self.status.remove_css_class("recording-status")
        self.level.set_visible(state == "recording")
        self.spinner.set_visible(state == "transcribing")

        if state == "idle":
            self.hero.set_from_icon_name("audio-input-microphone-symbolic")
            self.status.set_text("Ready")
            self._set_button(self.listen_button, "Listen", "audio-input-microphone-symbolic", "suggested-action")
            self._set_button(self.read_button, "Read clipboard", "audio-speakers-symbolic", None)
            self.listen_button.set_tooltip_text("Record, then copy the words to the clipboard (Ctrl+Shift+L)")
            self.read_button.set_tooltip_text("Speak the text on the clipboard (Ctrl+Shift+R)")
        elif state == "recording":
            self.hero.set_from_icon_name("audio-input-microphone-symbolic")
            self.status.add_css_class("recording-status")
            self.status.set_text("Listening  0:00")
            self._set_button(self.listen_button, "Stop", "media-playback-stop-symbolic", "destructive-action")
            self._set_button(self.read_button, "Read clipboard", "audio-speakers-symbolic", None)
            self.listen_button.set_tooltip_text("Stop recording and copy the words (Ctrl+Shift+L)")
        elif state == "transcribing":
            self.hero.set_from_icon_name("audio-input-microphone-symbolic")
            self.status.set_text("Transcribing…")
            self._set_button(self.listen_button, "Listen", "audio-input-microphone-symbolic", "suggested-action")
            self._set_button(self.read_button, "Read clipboard", "audio-speakers-symbolic", None)
        elif state == "speaking":
            self.hero.set_from_icon_name("audio-volume-high-symbolic")
            self.status.set_text("Reading…")
            self._set_button(self.listen_button, "Listen", "audio-input-microphone-symbolic", "suggested-action")
            self._set_button(self.read_button, "Stop reading", "media-playback-stop-symbolic", "destructive-action")
            self.read_button.set_tooltip_text("Stop reading (Ctrl+Shift+R)")

        self.listen_button.set_sensitive(state in ("idle", "recording"))
        self.read_button.set_sensitive(state in ("idle", "speaking"))

    def _set_button(self, button: Gtk.Button, label: str, icon: str, style: str | None) -> None:
        button.set_child(Adw.ButtonContent(label=label, icon_name=icon))
        for name in ("suggested-action", "destructive-action"):
            button.remove_css_class(name)
        if style:
            button.add_css_class(style)

    def _on_listen_clicked(self, *_args) -> None:
        if self._state == "recording":
            self._finish_recording()
        elif self._state == "idle":
            self._start_recording()

    def _start_recording(self) -> None:
        ready, detail = whisper_ready()
        if not ready:
            self.banner.set_title(detail)
            self.banner.set_revealed(True)
            self._alert("MarvinOS Whisper is not ready", detail)
            return
        begin_dictation()
        try:
            self.recorder.start(self._on_level, self._on_recorder_error)
        except Exception as exc:
            log.exception("microphone failed to start")
            end_dictation()
            self._alert("Couldn't open the microphone", str(exc))
            self._set_state("idle")
            return
        self._started_at = time.monotonic()
        self.level.set_value(0)
        self._set_state("recording")
        if not self._timer_id:
            self._timer_id = GLib.timeout_add(200, self._on_tick)

    def _on_tick(self) -> bool:
        if self._state != "recording":
            self._timer_id = 0
            return False
        elapsed = int(time.monotonic() - self._started_at)
        self.status.set_text(f"Listening  {elapsed // 60}:{elapsed % 60:02d}")
        return True

    def _on_level(self, value: float) -> None:
        if self._state == "recording":
            self.level.set_value(value)

    def _on_recorder_error(self, message: str) -> None:
        def show() -> bool:
            if self._closed or self._state != "recording":
                return False
            self.recorder.close()
            end_dictation()
            self._set_state("idle")
            self._alert("Microphone stopped", message)
            return False

        GLib.idle_add(show)

    def _finish_recording(self) -> None:
        path, seconds = self.recorder.stop()
        self._recording_path = path
        if path is None or seconds < MIN_RECORDING_SECONDS:
            remove_recording(path)
            self._recording_path = None
            end_dictation()
            self._set_state("idle")
            self._toast("That recording was too short.")
            return
        self._set_state("transcribing")
        self.settings.load()
        self.transcriber.transcribe(
            path,
            self.settings.language,
            self._on_transcribed,
        )

    def _on_transcribed(self, text: str, detected: str | None, error: str | None) -> None:
        remove_recording(self._recording_path)
        self._recording_path = None
        end_dictation()
        if self._closed or self._state != "transcribing":
            return
        self._set_state("idle")
        if error:
            self._alert("Couldn't transcribe", error)
            return
        if not text:
            self._toast("Didn't catch any speech.")
            return
        self.buffer.set_text(text)
        self._copy_to_clipboard(text)
        if detected:
            self._toast(f"Copied to clipboard · {detected}")
        else:
            self._toast("Copied to clipboard")

    def _on_read_clicked(self, *_args) -> None:
        if self._state == "speaking":
            self.speaker.stop()
            self._set_state("idle")
            return
        if self._state != "idle":
            return
        ready, detail = speech_ready()
        if not ready:
            self.banner.set_title(detail)
            self.banner.set_revealed(True)
            self._alert("MarvinOS speech is not ready", detail)
            return
        self.get_clipboard().read_text_async(None, self._on_clipboard_text)

    def _on_clipboard_text(self, clipboard, result) -> None:
        try:
            text = clipboard.read_text_finish(result) or ""
        except GLib.Error as exc:
            log.info("clipboard has no text: %s", exc)
            text = ""
        text = text.strip()
        if not text:
            self._toast("The clipboard has no text.")
            return
        if self._state != "idle":
            return
        try:
            spoken = self.speaker.speak(text, self._on_speech_done)
        except Exception as exc:
            log.exception("speech service failed")
            self.speaker.close()
            self._alert("Couldn't read the clipboard", str(exc))
            return
        self._set_state("speaking")
        if len(text) > MAX_CHARS:
            self._toast("Reading the first part of a long clipboard.")
        elif spoken != text:
            self._toast("Reading the clipboard.")

    def _on_speech_done(self, error: str | None = None) -> None:
        if self._closed:
            return
        if self._state == "speaking":
            self._set_state("idle")
        if error:
            self._alert("Couldn't read the clipboard", error)

    def _on_copy_clicked(self, *_args) -> None:
        text = self._transcript_text()
        if not text:
            self._toast("There's nothing to copy.")
            return
        self._copy_to_clipboard(text)
        self._toast("Copied to clipboard")

    def _on_buffer_changed(self, buffer: Gtk.TextBuffer) -> None:
        self.copy_button.set_sensitive(bool(self._transcript_text()))

    def _transcript_text(self) -> str:
        start, end = self.buffer.get_bounds()
        return self.buffer.get_text(start, end, False).strip()

    def _copy_to_clipboard(self, text: str) -> None:
        clipboard = self.get_clipboard()
        if hasattr(clipboard, "set_text"):
            clipboard.set_text(text)
            return
        from gi.repository import Gdk, GObject

        value = GObject.Value(str, text)
        clipboard.set_content(Gdk.ContentProvider.new_for_value(value))

    def _open_preferences(self) -> None:
        dialog = Adw.PreferencesDialog()
        page = Adw.PreferencesPage(title="Dictation", icon_name="audio-input-microphone-symbolic")
        group = Adw.PreferencesGroup(
            title="Language",
            description="MarvinOS Whisper transcribes on this computer or on the paired provider. The spoken voice is the Chat and Files voice.",
        )
        language_row = Adw.ComboRow(title="Language")
        language_list = Gtk.StringList()
        for _code, label in LANGUAGES:
            language_list.append(label)
        language_row.set_model(language_list)
        language_row.set_selected(next(i for i, (code, _) in enumerate(LANGUAGES) if code == self.settings.language))
        language_row.connect("notify::selected", self._on_language_selected)
        group.add(language_row)
        page.add(group)
        dialog.add(page)
        dialog.present(self)

    def _open_voice_prefs(self) -> None:
        try:
            ensure_desktop_helpers()
            from voice_prefs import show_voice_prefs
        except Exception as exc:  # noqa: BLE001
            self._alert("Couldn't open Voice preferences", str(exc))
            return
        show_voice_prefs(
            self,
            cfg=load_desktop_config(),
            client=desktop_client(),
            run_bg=self._run_bg,
            notify=self._toast,
            play_audio=self.speaker.play_audio,
        )

    def _on_language_selected(self, row, _pspec) -> None:
        index = row.get_selected()
        if index >= len(LANGUAGES):
            return
        code = LANGUAGES[index][0]
        if code == self.settings.language:
            return
        self.settings.language = code
        self.settings.save()

    def _refresh_banner(self) -> None:
        ready, detail = whisper_ready()
        if ready:
            speech_ok, speech_detail = speech_ready()
            if speech_ok:
                self.banner.set_revealed(False)
                return
            detail = speech_detail
        self.banner.set_title(detail)
        self.banner.set_revealed(True)

    def _run_bg(self, work, done) -> None:
        def thread() -> None:
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001
                GLib.idle_add(lambda: done(None, exc) or False)
                return
            GLib.idle_add(lambda: done(result, None) or False)

        threading.Thread(target=thread, daemon=True).start()

    def _toast(self, message: str) -> None:
        self.toasts.add_toast(Adw.Toast.new(message))

    def _alert(self, heading: str, body: str) -> None:
        dialog = Adw.AlertDialog.new(heading, body or "Something went wrong.")
        dialog.add_response("ok", "_OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present(self)

    def _on_close(self, _window) -> bool:
        self._closed = True
        self.speaker.stop()
        self.recorder.close()
        remove_recording(self._recording_path)
        self._recording_path = None
        end_dictation()
        return False
