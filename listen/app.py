"""App shell: tray, hotkeys, the right-click button, and wiring between selecting, OCR and reading."""
import datetime as dt
import getpass
import json
import os
import sys
import traceback
from ctypes import wintypes as wt

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from . import theme, win32
from .ocr import Ocr
from .player import Player
from .selection import Chip, Watcher, grab_selected_text
from .settings import SettingsWindow
from .snip import Snip
from .speech import ENGINE, Reader
from .theme import app_icon

APPDIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Listen")
DEFAULTS = {
    "voice": "en-US-AvaMultilingualNeural", "offline_voice": "", "offline_only": False, "speed": 1.0, "volume": 100,
    "chip": "When text is selected", "hk_read": "Alt+Shift+L", "hk_pause": "Alt+Shift+P", "autostart": False,
    "theme": "Match Windows", "accent": "Ocean", "player_pos": None, "welcomed": False,
}
HOTKEYS = {1: "hk_read", 2: "hk_pause"}


class Settings(dict):
    def __init__(self, folder):
        super().__init__(DEFAULTS)
        self.path = os.path.join(folder, "settings.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
        except Exception:
            pass

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dict(self), f, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            pass


class HotkeyHost(QWidget):
    pressed = Signal(int)

    def nativeEvent(self, event_type, message):
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wt.MSG.from_address(int(message))
            if msg.message == 0x0312:  # WM_HOTKEY
                self.pressed.emit(int(msg.wParam))
                return True, 0
        return super().nativeEvent(event_type, message)


class Controller(QObject):
    def __init__(self, start_hidden=False):
        super().__init__()
        self.s = Settings(APPDIR)
        self.icon = app_icon()
        self.settings_win = None
        self.hotkey_errors = []
        self._ocr_action = "read"
        self.apply_theme()

        self.reader = Reader(self.s)
        ENGINE.warm_up(self.s["voice"])
        self.player = Player(self)
        self.ocr = Ocr()
        self.ocr.done.connect(self._ocr_done)
        self.snip = Snip()
        self.snip.picked.connect(self._snipped)
        self.chip = Chip()
        self.chip.activated.connect(self.read_selection)
        self.watcher = Watcher(self.chip)
        self.watcher.right_clicked.connect(self._right_click)
        self.host = HotkeyHost()
        self.host.pressed.connect(self._hotkey)
        self.register_hotkeys()

        self.tray = QSystemTrayIcon(self.icon, self)
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._fill_menu)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(lambda r: self.snip.start() if r == QSystemTrayIcon.Trigger else None)
        self.tray.setToolTip(f"Listen  ·  highlight + right-click, or {self.s['hk_read']}")
        self.tray.show()
        self.reader.changed.connect(self._reading_changed)

        self._system_dark = win32.apps_dark()
        self.theme_watch = QTimer(self, interval=3000)
        self.theme_watch.timeout.connect(self._check_system_theme)
        self.theme_watch.start()
        if not self.s["welcomed"]:
            self.s["welcomed"] = True
            self.s.save()
            QTimer.singleShot(800, lambda: self.tray.showMessage(
                "Listen is ready",
                f"Highlight text anywhere and right-click → Read aloud. For anything else, press {self.s['hk_read']} "
                "and drag over it.", self.icon, 10000))

    # -- ways to start reading ---------------------------------------------
    def _right_click(self, x, y, looks, hwnd):
        mode = self.s["chip"]
        if mode == "Off" or not hwnd or win32.window_pid(hwnd) == os.getpid():
            return
        if mode == "When text is selected" and not looks:
            return
        self.chip.show_near(x, y, hwnd)

    def read_selection(self, target):
        self.player.show_status("Getting the highlighted text…")
        text = grab_selected_text(target)
        if text:
            self.read(text)
        else:
            self.player.show_status(f"Couldn't get highlighted text there. Try {self.s['hk_read']} and drag over it.",
                                    busy=False, hide_after=4500)

    def _hotkey(self, i):
        if HOTKEYS.get(i) == "hk_pause":
            self.reader.toggle()
            return
        if self.snip.active:
            self.snip.finish()
            return
        fg = win32.foreground()
        if fg and win32.window_pid(fg) != os.getpid() and self.watcher.looks_selected(fg):
            text = grab_selected_text(fg)  # just highlighted something: read that, no box needed
            if text:
                self.read(text)
                return
        self.snip.start()

    def _snipped(self, img, action):
        self._ocr_action = action
        self.player.show_status("Reading the screen…")
        self.ocr.run(img)

    def _ocr_done(self, text):
        if not text.strip():
            self.player.show_status("Couldn't find any text there.", busy=False, hide_after=3500)
        elif self._ocr_action == "copy":
            QGuiApplication.clipboard().setText(text)
            self.player.show_status("Copied the text.", busy=False, hide_after=2500)
        else:
            self.read(text)

    def read_clipboard(self):
        mime = QGuiApplication.clipboard().mimeData()
        if mime.hasText() and mime.text().strip():
            self.read(mime.text())
        else:
            self.player.show_status("There's no text on the clipboard.", busy=False, hide_after=3000)

    def read(self, text):
        if not self.reader.read(text):
            self.player.show_status("Nothing to read.", busy=False, hide_after=2500)

    def preview(self, text):
        self.read(text)

    # -- reading controls --------------------------------------------------
    def stop(self):
        self.reader.stop()
        self.player.hide()

    def set_speed(self, speed):
        self.s["speed"] = speed
        self.s.save()
        self.reader.set_speed(speed)
        self.player.sync()
        if self.settings_win:
            self.settings_win.sync()

    def _reading_changed(self):
        self.tray.setIcon(app_icon(self.reader.state in ("playing", "preparing")))

    # -- tray, settings, theme ---------------------------------------------
    def _fill_menu(self):
        m = self.menu
        m.clear()
        m.addAction(f"Read part of the screen\t{self.s['hk_read']}").triggered.connect(self.snip.start)
        m.addAction("Read the clipboard").triggered.connect(self.read_clipboard)
        if self.reader.state != "idle":
            m.addSeparator()
            m.addAction(f"{'Resume' if self.reader.state == 'paused' else 'Pause'}\t{self.s['hk_pause']}").triggered.connect(
                self.reader.toggle)
            m.addAction("Stop").triggered.connect(self.stop)
        m.addSeparator()
        m.addAction("Settings…").triggered.connect(self.open_settings)
        m.addAction("Quit Listen").triggered.connect(self.quit)

    def open_settings(self):
        if self.settings_win is None:
            self.settings_win = SettingsWindow(self)
        self.settings_win.sync()
        self.settings_win.show()
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    def set_setting(self, key, value):
        self.s[key] = value
        self.s.save()
        if key in ("theme", "accent"):
            self.apply_theme()
        elif key in HOTKEYS.values():
            self.register_hotkeys()
        elif key in ("voice", "offline_voice", "offline_only") and self.reader.state != "idle":
            self.reader.set_speed(self.s["speed"])  # restarts the current sentence with the new voice
        elif key == "autostart":
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            try:
                win32.set_autostart(value, f'"{pyw}" "{os.path.abspath(sys.argv[0])}" --tray')
            except OSError:
                pass

    def register_hotkeys(self):
        hwnd = int(self.host.winId())
        for i in HOTKEYS:
            win32.unregister_hotkey(hwnd, i)
        self.hotkey_errors = [k for i, k in HOTKEYS.items() if not win32.register_hotkey(hwnd, i, self.s[k])]
        if self.settings_win:
            self.settings_win.show_status()

    def apply_theme(self):
        self._system_dark = win32.apps_dark()
        theme.apply(self.s["theme"], self.s["accent"], self._system_dark)
        app = QApplication.instance()
        app.setPalette(theme.qpalette())
        app.setStyleSheet(theme.stylesheet())
        if self.settings_win:
            self.settings_win.style_titlebar()
        for w in QApplication.allWidgets():
            w.update()

    def _check_system_theme(self):
        if self.s["theme"] == "Match Windows" and win32.apps_dark() != self._system_dark:
            self.apply_theme()

    def quit(self):
        self.watcher.stop()
        self.reader.stop(quiet=True)
        hwnd = int(self.host.winId())
        for i in HOTKEYS:
            win32.unregister_hotkey(hwnd, i)
        self.tray.hide()
        QApplication.quit()


def _log_errors():
    path = os.path.join(APPDIR, "error.log")

    def hook(kind, value, tb):
        try:
            os.makedirs(APPDIR, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n--- {dt.datetime.now():%Y-%m-%d %H:%M:%S}\n")
                f.write("".join(traceback.format_exception(kind, value, tb)))
        except Exception:
            pass
        sys.__excepthook__(kind, value, tb)

    sys.excepthook = hook


def main():
    _log_errors()
    win32.set_app_id("Listen.ReadAloud")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Listen")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setWindowIcon(app_icon())

    name = f"listen-readaloud-{getpass.getuser()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):  # already running: open its settings instead
        sock.write(b"show")
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return 0
    server = QLocalServer()
    QLocalServer.removeServer(name)
    server.listen(name)

    ctl = Controller(start_hidden="--tray" in sys.argv)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), ctl.open_settings()))
    return app.exec()
