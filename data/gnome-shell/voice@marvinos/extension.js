// MarvinOS Voice top bar button. Clicking it presses Listen.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';

const VOICE_BIN = '/usr/bin/marvinos-voice';
const VOICE_ARGS = ['--toggle', '--dismiss-when-done'];

const VoiceButton = GObject.registerClass(
class VoiceButton extends PanelMenu.Button {
    constructor() {
        super(0.0, 'MarvinOS Voice', true);
        this.accessible_name = 'MarvinOS Voice Listen';

        this.add_child(new St.Icon({
            icon_name: 'audio-input-microphone-symbolic',
            style_class: 'system-status-icon',
        }));
    }

    vfunc_event(event) {
        const type = event.type();
        if (type === Clutter.EventType.BUTTON_PRESS ||
            type === Clutter.EventType.TOUCH_BEGIN) {
            if (type === Clutter.EventType.TOUCH_BEGIN || event.get_button() === 1)
                this._launchListen();
            return Clutter.EVENT_STOP;
        }
        if (type === Clutter.EventType.KEY_PRESS) {
            const symbol = event.get_key_symbol();
            if (symbol === Clutter.KEY_Return ||
                symbol === Clutter.KEY_KP_Enter ||
                symbol === Clutter.KEY_space) {
                this._launchListen();
                return Clutter.EVENT_STOP;
            }
        }
        return super.vfunc_event(event);
    }

    _launchListen() {
        try {
            Gio.Subprocess.new(
                [VOICE_BIN, ...VOICE_ARGS],
                Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE,
            );
        } catch (error) {
            logError(error, 'MarvinOS Voice failed to toggle listening');
            try {
                GLib.spawn_command_line_async(`${VOICE_BIN} --toggle --dismiss-when-done`);
            } catch (spawnError) {
                logError(spawnError, 'MarvinOS Voice spawn failed');
            }
        }
    }
});

export default class MarvinOSVoiceExtension extends Extension {
    enable() {
        this._indicator = new VoiceButton();
        Main.panel.addToStatusArea(this.uuid, this._indicator, 0, 'right');
    }

    disable() {
        this._indicator?.destroy();
        this._indicator = null;
    }
}
