"""Main window."""

from __future__ import annotations

import logging
import threading
import time

from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

from voice.desktop import desktop_client, ensure_desktop_helpers, load_desktop_config, speech_ready, whisper_ready
from voice.dictation import begin_dictation, end_dictation
from voice.gpu_session import (
    GRAMMAR_HOLD_TOOLTIP,
    GRAMMAR_TOOLTIP,
    ORGANIZE_HOLD_TOOLTIP,
    ORGANIZE_TOOLTIP,
    GpuSession,
    bind as bind_gpu_session,
    coding_hold_active,
)
from voice.memo import save_outputs_async
from voice.output_mute import OutputMute
from voice.paste import PasteTarget, paste_into_target
from voice.recorder import SAMPLE_RATE, SAMPLE_WIDTH, Recorder, pcm_tail_rms, pcm_to_wav, remove_recording
from voice.rewrite import Rewriter
from voice.settings import LANGUAGES, Settings
from voice.speaker import MAX_CHARS, Speaker
from voice.transcribe import Transcriber

log = logging.getLogger(__name__)

MIN_RECORDING_SECONDS = 0.3
LIVE_TICK_MS = 350
LIVE_PREVIEW_SECONDS = 0.9
LIVE_REFRESH_SECONDS = 0.5
LIVE_CATCHUP_SILENCE = 0.45
LIVE_SPEECH_RATIO = 2.5
LIVE_SPEECH_ABS_MIN = 80.0
_PREVIEW_SKIP = {"you", "thankyou", "thanksforwatching", "bye", "okay"}


def _usable_preview(text: str | None) -> str:
    cleaned = (text or "").strip()
    letters = [c for c in cleaned if c.isalpha()]
    if not cleaned or not letters:
        return ""
    compact = "".join(c.lower() for c in cleaned if c.isalnum())
    if compact in _PREVIEW_SKIP:
        return ""
    return cleaned


class VoiceWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        application,
        settings: Settings,
        recorder: Recorder,
        transcriber: Transcriber,
        speaker: Speaker,
        rewriter: Rewriter,
    ) -> None:
        super().__init__(application=application, title="MarvinOS Voice", default_width=440, default_height=800)
        self.settings = settings
        self.recorder = recorder
        self.transcriber = transcriber
        self.speaker = speaker
        self.rewriter = rewriter
        self.output_mute = OutputMute()
        self.gpu_session = GpuSession()
        bind_gpu_session(self.gpu_session)
        self._state = "idle"
        self._rewrite_kind = "grammar"
        self._rewrite_queue: list[str] = []
        self._updating_toggles = False
        self._closed = False
        self._dismiss_when_done = False
        self._started_at = 0.0
        self._timer_id = 0
        self._live_id = 0
        self._live_generation = 0
        self._live_busy = False
        self._preview_text = ""
        self._live_request_bytes = 0
        self._quiet_since = 0.0
        self._rms_hist: list[float] = []
        self._recording_path: str | None = None
        self._kept_recording: str | None = None
        self._pending_detected: str | None = None
        self._paste_target: PasteTarget | None = None
        self._coding_hold = False
        self._coding_hold_id = 0
        self._coding_hold_busy = False

        self._build_ui()
        self._add_actions()
        self._set_state("idle")
        self.connect("close-request", self._on_close)
        self._refresh_banner()
        self._refresh_coding_hold()
        self._coding_hold_id = GLib.timeout_add_seconds(2, self._on_coding_hold_tick)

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

        self.grammar_button = Gtk.ToggleButton()
        self.grammar_button.add_css_class("pill")
        self.grammar_button.add_css_class("voice-action")
        self.grammar_button.add_css_class("toggle-action")
        self.grammar_button.set_hexpand(True)
        self.grammar_button.connect("toggled", self._on_grammar_toggled)
        self._set_button(self.grammar_button, "Grammar", "tools-check-spelling-symbolic", None)
        self.grammar_button.set_tooltip_text(GRAMMAR_TOOLTIP)

        self.organize_button = Gtk.ToggleButton()
        self.organize_button.add_css_class("pill")
        self.organize_button.add_css_class("voice-action")
        self.organize_button.add_css_class("toggle-action")
        self.organize_button.set_hexpand(True)
        self.organize_button.connect("toggled", self._on_organize_toggled)
        self._set_button(self.organize_button, "Organize", "format-justify-fill-symbolic", None)
        self.organize_button.set_tooltip_text(ORGANIZE_TOOLTIP)

        rewrite_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        rewrite_row.append(self.grammar_button)
        rewrite_row.append(self.organize_button)

        self.save_recording_button = Gtk.ToggleButton()
        self.save_recording_button.add_css_class("pill")
        self.save_recording_button.add_css_class("voice-action")
        self.save_recording_button.add_css_class("toggle-action")
        self.save_recording_button.set_hexpand(True)
        self.save_recording_button.connect("toggled", self._on_save_recording_toggled)
        self._set_button(self.save_recording_button, "Save recording", "document-save-symbolic", None)
        self.save_recording_button.set_tooltip_text("Keep saving each finished recording")

        self.save_memo_button = Gtk.ToggleButton()
        self.save_memo_button.add_css_class("pill")
        self.save_memo_button.add_css_class("voice-action")
        self.save_memo_button.add_css_class("toggle-action")
        self.save_memo_button.set_hexpand(True)
        self.save_memo_button.connect("toggled", self._on_save_memo_toggled)
        self._set_button(self.save_memo_button, "Save memo", "text-x-generic-symbolic", None)
        self.save_memo_button.set_tooltip_text("Keep saving each finished memo with a suggested file name")
        self._sync_rewrite_toggles()

        save_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        save_row.append(self.save_recording_button)
        save_row.append(self.save_memo_button)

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
        self.transcript_view = Gtk.TextView(
            buffer=self.buffer,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
            editable=True,
            top_margin=12,
            bottom_margin=12,
            left_margin=12,
            right_margin=12,
        )
        self.transcript_view.add_css_class("transcript")
        scrolled = Gtk.ScrolledWindow(vexpand=True, min_content_height=160, child=self.transcript_view)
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
        content.append(rewrite_row)
        content.append(save_row)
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
        self.spinner.set_visible(state in ("transcribing", "rewriting", "saving"))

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
        elif state == "rewriting":
            self.hero.set_from_icon_name("audio-input-microphone-symbolic")
            if self._rewrite_kind == "organize":
                self.status.set_text("Organizing…")
            elif self._rewrite_kind == "saving":
                self.status.set_text("Saving…")
            else:
                self.status.set_text("Checking grammar…")
            self._set_button(self.listen_button, "Listen", "audio-input-microphone-symbolic", "suggested-action")
            self._set_button(self.read_button, "Read clipboard", "audio-speakers-symbolic", None)
        elif state == "saving":
            self.hero.set_from_icon_name("audio-input-microphone-symbolic")
            self.status.set_text("Saving…")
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
        self.transcript_view.set_editable(state == "idle")
        self.transcript_view.set_cursor_visible(state == "idle")
        self._refresh_text_actions()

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
        self._refresh_coding_hold()
        ready, detail = whisper_ready()
        if not ready:
            self.banner.set_title(detail)
            self.banner.set_revealed(True)
            self._dismiss_when_done = False
            self._alert("MarvinOS Whisper is not ready", detail)
            return
        begin_dictation()
        self.output_mute.mute_for_listen()
        try:
            self.recorder.start(self._on_level, self._on_recorder_error)
        except Exception as exc:
            log.exception("microphone failed to start")
            self.output_mute.restore()
            end_dictation()
            self._release_gpu()
            self._dismiss_when_done = False
            self._alert("Couldn't open the microphone", str(exc))
            self._set_state("idle")
            return
        self._started_at = time.monotonic()
        self.level.set_value(0)
        self._reset_live_preview()
        self._drop_kept_recording()
        self.buffer.set_text("")
        self.settings.load()
        self._sync_rewrite_toggles()
        self._set_state("recording")
        if not self._timer_id:
            self._timer_id = GLib.timeout_add(200, self._on_tick)
        if not self._live_id:
            self._live_id = GLib.timeout_add(LIVE_TICK_MS, self._on_live_tick)
        self.gpu_session.acquire_later("listen")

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
            self._stop_live_preview()
            self.recorder.close()
            self.output_mute.restore()
            end_dictation()
            self._release_gpu()
            self._set_state("idle")
            self._dismiss_when_done = False
            self._alert("Microphone stopped", message)
            return False

        GLib.idle_add(show)

    def _reset_live_preview(self) -> None:
        self._live_generation += 1
        self._live_busy = False
        self._preview_text = ""
        self._live_request_bytes = 0
        self._quiet_since = 0.0
        self._rms_hist = []

    def _stop_live_preview(self) -> None:
        self._live_generation += 1
        self._live_busy = False
        if self._live_id:
            GLib.source_remove(self._live_id)
            self._live_id = 0

    def _show_live_text(self) -> None:
        self.buffer.set_text(self._preview_text)
        end = self.buffer.get_end_iter()
        self.transcript_view.scroll_to_iter(end, 0.0, False, 0.0, 1.0)

    def _on_live_tick(self) -> bool:
        if self._state != "recording":
            self._live_id = 0
            return False
        pcm = self.recorder.snapshot_pcm()
        if not pcm:
            return True
        talking = self._speech_active(pcm_tail_rms(pcm))
        now = time.monotonic()
        if talking:
            self._quiet_since = 0.0
        elif self._quiet_since <= 0.0:
            self._quiet_since = now
        recorded_seconds = len(pcm) / float(SAMPLE_RATE * SAMPLE_WIDTH)
        new_bytes = max(0, len(pcm) - self._live_request_bytes)
        quiet_for = (now - self._quiet_since) if self._quiet_since else 0.0
        if self._live_busy:
            return True
        if recorded_seconds < LIVE_PREVIEW_SECONDS:
            return True
        refresh_bytes = int(LIVE_REFRESH_SECONDS * SAMPLE_RATE * SAMPLE_WIDTH)
        if talking and new_bytes >= refresh_bytes:
            self._start_live_request()
        elif (not talking) and quiet_for >= LIVE_CATCHUP_SILENCE and new_bytes > 0:
            self._start_live_request()
        return True

    def _start_live_request(self) -> None:
        pcm = self.recorder.snapshot_pcm()
        seconds = len(pcm) / float(SAMPLE_RATE * SAMPLE_WIDTH) if pcm else 0.0
        if seconds < LIVE_PREVIEW_SECONDS or not pcm:
            return
        wav = pcm_to_wav(pcm)
        self._live_busy = True
        self._live_request_bytes = len(pcm)
        generation = self._live_generation
        self.transcriber.preview(
            wav,
            self.settings.language,
            lambda text, error, gen=generation: self._on_live_preview(gen, text, error),
        )

    def _on_live_preview(
        self,
        generation: int,
        text: str,
        error: str | None,
    ) -> None:
        if generation != self._live_generation:
            return
        self._live_busy = False
        if self._closed or self._state != "recording":
            return
        if error:
            return
        cleaned = _usable_preview(text)
        if cleaned:
            self._preview_text = cleaned
            self._show_live_text()

    def _speech_active(self, rms: float) -> bool:
        self._rms_hist.append(rms)
        self._rms_hist = self._rms_hist[-12:]
        ordered = sorted(self._rms_hist)
        floor = ordered[max(0, len(ordered) // 4)]
        return rms >= max(floor * LIVE_SPEECH_RATIO, LIVE_SPEECH_ABS_MIN)

    def _finish_recording(self) -> None:
        self._stop_live_preview()
        path, seconds = self.recorder.stop()
        self.output_mute.restore()
        self._recording_path = path
        if path is None or seconds < MIN_RECORDING_SECONDS:
            remove_recording(path)
            self._recording_path = None
            end_dictation()
            self._release_gpu()
            self._set_state("idle")
            self._dismiss_when_done = False
            self._toast("That recording was too short.")
            return
        self._set_state("transcribing")
        self._refresh_coding_hold()
        self._capture_toggle_state()
        self.transcriber.transcribe(
            path,
            self.settings.language,
            self._on_transcribed,
        )

    def _on_transcribed(self, text: str, detected: str | None, error: str | None) -> None:
        recording_path = self._recording_path
        self._recording_path = None
        end_dictation()
        if self._closed or self._state != "transcribing":
            remove_recording(recording_path)
            self._release_gpu()
            return
        self._keep_recording(recording_path)
        self._set_state("idle")
        if error:
            self._dismiss_when_done = False
            self._alert("Couldn't transcribe", error)
            if self.settings.save_recording:
                self._begin_save(recording_only=True)
            else:
                self._drop_kept_recording()
                self._release_gpu()
            return
        if not text:
            self._dismiss_when_done = False
            self._toast("Didn't catch any speech.")
            if self.settings.save_recording:
                self._begin_save(recording_only=True)
            else:
                self._drop_kept_recording()
                self._release_gpu()
            return
        self.buffer.set_text(text)
        self._copy_to_clipboard(text)
        self._pending_detected = detected
        self._refresh_coding_hold()
        if self._grammar_enabled() or self._organize_enabled():
            self._run_enabled_rewrites()
            if self._state == "rewriting":
                return
        self._after_text_ready()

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

    def _sync_rewrite_toggles(self) -> None:
        self._updating_toggles = True
        self.grammar_button.set_active(self._grammar_enabled())
        self.organize_button.set_active(self._organize_enabled())
        self.save_recording_button.set_active(self.settings.save_recording)
        self.save_memo_button.set_active(self.settings.save_memo)
        self._updating_toggles = False
        self._apply_rewrite_hold_ui()

    def _on_grammar_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._updating_toggles:
            return
        if self._coding_hold:
            self._sync_rewrite_toggles()
            return
        self.settings.grammar = button.get_active()
        self.settings.save()
        if button.get_active():
            self._apply_toggle_now()

    def _on_organize_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._updating_toggles:
            return
        if self._coding_hold:
            self._sync_rewrite_toggles()
            return
        self.settings.organize = button.get_active()
        self.settings.save()
        if button.get_active():
            self._apply_toggle_now()

    def _on_save_recording_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._updating_toggles:
            return
        self.settings.save_recording = button.get_active()
        self.settings.save()
        if button.get_active():
            self._apply_save_now(recording_only=not self.settings.save_memo)

    def _on_save_memo_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._updating_toggles:
            return
        self.settings.save_memo = button.get_active()
        self.settings.save()
        if button.get_active():
            self._apply_save_now()

    def _apply_save_now(self, recording_only: bool = False) -> None:
        if self._state != "idle":
            return
        if recording_only:
            if not self._kept_recording:
                self._toast("There's no recording to save yet.")
                self._release_gpu()
                return
            self._begin_save(recording_only=True)
            return
        if not self._transcript_text() and not (self.settings.save_recording and self._kept_recording):
            self._release_gpu()
            return
        self._begin_save()

    def _apply_toggle_now(self) -> None:
        if self._state != "idle" or not self._transcript_text():
            return
        self._run_enabled_rewrites()

    def _run_enabled_rewrites(self) -> None:
        self._refresh_coding_hold()
        queue: list[str] = []
        if self._grammar_enabled():
            queue.append("grammar")
        if self._organize_enabled():
            queue.append("organize")
        if not queue:
            return
        self._start_rewrite_queue(queue)

    def _start_rewrite_queue(self, queue: list[str]) -> None:
        self._rewrite_queue = list(queue)
        self._run_next_rewrite()

    def _run_next_rewrite(self) -> None:
        self._refresh_coding_hold()
        while self._rewrite_queue:
            if self._state not in ("idle", "rewriting"):
                self._rewrite_queue = []
                self._release_gpu()
                return
            text = self._transcript_text()
            if not text:
                self._rewrite_queue = []
                self._release_gpu()
                return
            kind = self._rewrite_queue.pop(0)
            if kind == "grammar" and not self._grammar_enabled():
                continue
            if kind == "organize" and not self._organize_enabled():
                continue
            self._rewrite_kind = kind
            self._set_state("rewriting")
            if kind == "organize":
                self.rewriter.organize(text, self._on_rewritten)
            else:
                self.rewriter.grammar(text, self._on_rewritten)
            return
        if self._state == "rewriting":
            self._set_state("idle")
            self._after_text_ready()

    def _on_rewritten(self, text: str, error: str | None) -> None:
        if self._closed or self._state != "rewriting":
            return
        kind = self._rewrite_kind
        if error:
            self._rewrite_queue = []
            self._set_state("idle")
            self._refresh_coding_hold()
            if self._coding_hold:
                self._after_text_ready()
                return
            self._dismiss_when_done = False
            self._alert("Couldn't rewrite the transcript", error)
            self._release_gpu()
            return
        self.buffer.set_text(text)
        self._copy_to_clipboard(text)
        if self._rewrite_queue:
            self._run_next_rewrite()
            return
        self._set_state("idle")
        if kind == "organize":
            self._toast("Organized into an essay · copied")
        else:
            self._toast("Grammar corrected · copied")
        self._after_text_ready()

    def _after_text_ready(self) -> None:
        if self.settings.save_memo or self.settings.save_recording:
            self._begin_save()
            return
        detected = self._pending_detected
        self._pending_detected = None
        if detected:
            self._toast(f"Copied to clipboard · {detected}")
        else:
            self._toast("Copied to clipboard")
        self._drop_kept_recording()
        self._dismiss_after_copy()
        self._release_gpu()

    def _begin_save(self, recording_only: bool = False) -> None:
        save_memo = self.settings.save_memo and not recording_only
        save_recording = self.settings.save_recording
        if not save_memo and not save_recording:
            self._drop_kept_recording()
            self._dismiss_after_copy()
            self._release_gpu()
            return
        text = "" if recording_only else self._transcript_text()
        if save_memo and not text:
            self._toast("There's no memo text to save.")
            if not save_recording:
                self._release_gpu()
                return
            save_memo = False
        if save_recording and not self._kept_recording:
            if save_memo:
                self._toast("There's no recording to save.")
            else:
                self._toast("There's no recording to save yet.")
                self._release_gpu()
                return
            save_recording = False
            if not save_memo:
                self._release_gpu()
                return
        self._set_state("saving")
        save_outputs_async(
            text=text,
            recording_path=self._kept_recording,
            save_memo=save_memo,
            save_recording=save_recording,
            on_done=self._on_saved,
        )

    def _on_saved(self, saved: dict[str, str], error: str | None) -> None:
        if self._closed:
            return
        self._set_state("idle")
        if error:
            self._dismiss_when_done = False
            self._alert("Couldn't save", error)
            self._release_gpu()
            return
        parts = []
        if saved.get("memo"):
            parts.append(Path(saved["memo"]).name)
        if saved.get("recording"):
            parts.append(Path(saved["recording"]).name)
        folder = saved.get("directory") or ""
        label = " and ".join(parts) if parts else "files"
        self._toast(f"Saved {label}")
        if folder:
            log.info("saved voice outputs in %s", folder)
        self._pending_detected = None
        self._drop_kept_recording()
        self._dismiss_after_copy()
        self._release_gpu()

    def _keep_recording(self, path: str | None) -> None:
        self._drop_kept_recording()
        if path and Path(path).is_file():
            self._kept_recording = path
            return
        remove_recording(path)

    def _drop_kept_recording(self) -> None:
        remove_recording(self._kept_recording)
        self._kept_recording = None

    def _on_buffer_changed(self, buffer: Gtk.TextBuffer) -> None:
        self._refresh_text_actions()

    def _refresh_text_actions(self) -> None:
        has_text = bool(self._transcript_text())
        self.copy_button.set_sensitive(has_text)
        toggle_ok = self._state in ("idle", "recording")
        rewrite_ok = toggle_ok and not self._coding_hold
        self.grammar_button.set_sensitive(rewrite_ok)
        self.organize_button.set_sensitive(rewrite_ok)
        self.save_recording_button.set_sensitive(toggle_ok)
        self.save_memo_button.set_sensitive(toggle_ok)
        self._apply_rewrite_hold_ui()

    def _capture_toggle_state(self) -> None:
        self.settings.load()
        if not self._coding_hold:
            self.settings.grammar = self.grammar_button.get_active()
            self.settings.organize = self.organize_button.get_active()
        self.settings.save_recording = self.save_recording_button.get_active()
        self.settings.save_memo = self.save_memo_button.get_active()
        self.settings.save()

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

    def remember_paste_target_if_starting(self, options, target: PasteTarget | None) -> None:
        starting = (options.listen or options.toggle) and self._state != "recording"
        if not starting:
            return
        self._paste_target = target
        if self._paste_target:
            log.info(
                "will paste into window 0x%x (%s)",
                self._paste_target.xid,
                self._paste_target.wm_class,
            )
        else:
            log.info("no previous window to paste into")

    def apply_cli(self, options) -> None:
        self._refresh_coding_hold()
        previous_grammar = self._grammar_enabled()
        previous_organize = self._organize_enabled()
        previous_save_recording = self.save_recording_button.get_active()
        previous_save_memo = self.save_memo_button.get_active()
        changed = False
        if options.grammar is not None and not (self._coding_hold and options.grammar):
            if options.grammar != self.settings.grammar:
                self.settings.grammar = options.grammar
                changed = True
        if options.organize is not None and not (self._coding_hold and options.organize):
            if options.organize != self.settings.organize:
                self.settings.organize = options.organize
                changed = True
        if options.save_recording is not None and options.save_recording != self.settings.save_recording:
            self.settings.save_recording = options.save_recording
            changed = True
        if options.save_memo is not None and options.save_memo != self.settings.save_memo:
            self.settings.save_memo = options.save_memo
            changed = True
        if options.language is not None and options.language != self.settings.language:
            self.settings.language = options.language
            changed = True
        if changed:
            self.settings.save()
        self._sync_rewrite_toggles()
        turned_on = (self._grammar_enabled() and not previous_grammar) or (
            self._organize_enabled() and not previous_organize
        )
        if turned_on:
            self._apply_toggle_now()
        save_turned_on = (self.settings.save_recording and not previous_save_recording) or (
            self.settings.save_memo and not previous_save_memo
        )
        if save_turned_on:
            self._apply_save_now(recording_only=self.settings.save_recording and not self.settings.save_memo)
        if options.preferences:
            self._open_preferences()
        if options.voice:
            self._open_voice_prefs()
        if options.dismiss_when_done or options.listen:
            self._dismiss_when_done = True
        if options.stop and self._state == "recording":
            self._finish_recording()
        elif options.toggle:
            self._on_listen_clicked()
        elif options.listen:
            self._on_listen_clicked()
        elif options.read and self._state == "idle":
            self._on_read_clicked()

    def _dismiss_after_copy(self) -> None:
        target = self._paste_target
        self._paste_target = None
        saving = self.settings.save_recording or self.settings.save_memo
        if target is not None and self._transcript_text() and not saving:
            paste_into_target(target)
        if not self._dismiss_when_done or self._closed:
            return
        self._dismiss_when_done = False
        self.minimize()

    def restore_output(self) -> None:
        self.output_mute.restore()
        self._release_gpu()

    def _release_gpu(self) -> None:
        self.gpu_session.release()

    def _grammar_enabled(self) -> bool:
        return bool(self.settings.grammar) and not self._coding_hold

    def _organize_enabled(self) -> bool:
        return bool(self.settings.organize) and not self._coding_hold

    def _apply_rewrite_hold_ui(self) -> None:
        if self._coding_hold:
            self.grammar_button.set_tooltip_text(GRAMMAR_HOLD_TOOLTIP)
            self.organize_button.set_tooltip_text(ORGANIZE_HOLD_TOOLTIP)
            self._updating_toggles = True
            if self.grammar_button.get_active():
                self.grammar_button.set_active(False)
            if self.organize_button.get_active():
                self.organize_button.set_active(False)
            self._updating_toggles = False
        else:
            self.grammar_button.set_tooltip_text(GRAMMAR_TOOLTIP)
            self.organize_button.set_tooltip_text(ORGANIZE_TOOLTIP)

    def _refresh_coding_hold(self) -> None:
        self._set_coding_hold(coding_hold_active(self._coding_hold))

    def _on_coding_hold_tick(self) -> bool:
        if self._closed:
            self._coding_hold_id = 0
            return False
        if self._coding_hold_busy:
            return True
        self._coding_hold_busy = True

        def work() -> None:
            held = coding_hold_active(self._coding_hold)

            def apply() -> bool:
                self._coding_hold_busy = False
                if not self._closed:
                    self._set_coding_hold(held)
                return False

            GLib.idle_add(apply)

        threading.Thread(target=work, name="voice-coding-hold", daemon=True).start()
        return True

    def _set_coding_hold(self, held: bool) -> None:
        previous = self._coding_hold
        self._coding_hold = bool(held)
        if previous and not self._coding_hold:
            self.settings.load()
        self._sync_rewrite_toggles()
        self._refresh_text_actions()

    def _on_close(self, _window) -> bool:
        self._closed = True
        self._stop_live_preview()
        self.speaker.stop()
        self.recorder.close()
        self.output_mute.restore()
        remove_recording(self._recording_path)
        self._recording_path = None
        self._drop_kept_recording()
        end_dictation()
        self._release_gpu()
        bind_gpu_session(None)
        if self._coding_hold_id:
            GLib.source_remove(self._coding_hold_id)
            self._coding_hold_id = 0
        return False
