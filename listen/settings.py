"""Settings window."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QKeySequenceEdit, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget

from . import win32
from .speech import SPEEDS, VOICES, offline_voices
from .theme import MODES, P
from .widgets import Card, Dropdown, Swatches, Toggle, label

CHIP_MODES = ["When text is selected", "Every right-click", "Off"]
PREVIEW = "Hi! This is how I sound. Highlight anything, right-click, and I'll read it to you."


class SettingsWindow(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        s = ctl.s
        self.setObjectName("window")
        self.setWindowTitle("Listen settings")
        self.setWindowIcon(ctl.icon)
        self.resize(470, 700)
        self.setMinimumWidth(430)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        body.setObjectName("page")
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(20, 14, 20, 20)
        self.v.setSpacing(8)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.NoFrame)
        area.setWidget(body)
        outer.addWidget(area)
        self.v.addWidget(label("Settings", "h1"))

        c = self._section("Voice")
        names = dict(VOICES)
        labels = [lab for lab, _ in VOICES]
        current = next((lab for lab, v in VOICES if v == s["voice"]), labels[0])
        voice = Dropdown(labels, current, 220)
        voice.changed.connect(lambda v: (ctl.set_setting("voice", names[v]), ctl.preview(PREVIEW)))
        self._row(c, "Natural voice", "Click to choose, it plays a sample", voice)
        offline = offline_voices() or ["Microsoft David"]
        off = Dropdown(offline, s["offline_voice"] if s["offline_voice"] in offline else offline[0], 180)
        off.changed.connect(lambda v: ctl.set_setting("offline_voice", v))
        self._row(c, "Windows voice", "Used offline, or always if the next switch is on", off)
        self._row(c, "Windows voice only", "Fully offline and private, but more robotic", self._toggle("offline_only"))
        speed = Dropdown([f"{x:g}×" for x in SPEEDS], f"{s['speed']:g}×", 100)
        speed.changed.connect(lambda v: ctl.set_speed(float(v.rstrip("×"))))
        self.speed = speed
        self._row(c, "Speed", None, speed)
        vol = QSlider(Qt.Horizontal)
        vol.setRange(10, 100)
        vol.setValue(s["volume"])
        vol.setFixedWidth(160)
        vol.valueChanged.connect(lambda v: ctl.set_setting("volume", v))
        self._row(c, "Volume", None, vol)
        row = QHBoxLayout()
        test = QPushButton("Play a sample")
        test.clicked.connect(lambda: ctl.preview(PREVIEW))
        row.addWidget(test)
        row.addStretch()
        c.layout().addLayout(row)

        c = self._section("Starting a read")
        chip = Dropdown(CHIP_MODES, s["chip"], 190)
        chip.changed.connect(lambda v: ctl.set_setting("chip", v))
        self._row(c, "Read-aloud button on right-click", "Shows next to the menu in any app", chip)
        self.hk_read = self._hotkey("hk_read")
        self._row(c, "Read part of the screen", "Drag a box, or click a window. Reads your selection if "
                  "you just highlighted text.", self.hk_read)
        self.hk_pause = self._hotkey("hk_pause")
        self._row(c, "Pause / resume", None, self.hk_pause)
        self.hk_status = label("", "faint", wrap=True)
        c.layout().addWidget(self.hk_status)
        self._row(c, "Start with Windows", "Runs quietly in the tray", self._toggle("autostart"))

        c = self._section("Appearance")
        theme = Dropdown(MODES, s["theme"], 150)
        theme.changed.connect(lambda v: ctl.set_setting("theme", v))
        self._row(c, "Theme", None, theme)
        sw = Swatches(s["accent"])
        sw.changed.connect(lambda v: ctl.set_setting("accent", v))
        self._row(c, "Accent color", None, sw)

        self.v.addWidget(label("Natural voices send the text being read to Microsoft's online speech service (the "
                               "same one Edge's Read Aloud uses). Windows voices and the screen reading (OCR) work "
                               "entirely on this PC.", "faint", wrap=True))
        self.v.addStretch()
        self.show_status()

    def _section(self, title):
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(label(title.upper(), "h2"))
        card = Card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 10, 12, 12)
        cl.setSpacing(6)
        lay.addWidget(card)
        self.v.addWidget(box)
        return card

    def _row(self, card, title, sub, control):
        row = QHBoxLayout()
        row.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(label(title))
        if sub:
            text.addWidget(label(sub, "faint", wrap=True))
        row.addLayout(text, 1)
        row.addWidget(control, 0, Qt.AlignVCenter | Qt.AlignRight)
        card.layout().addLayout(row)

    def _toggle(self, key):
        t = Toggle(bool(self.ctl.s[key]))
        t.toggled.connect(lambda on: self.ctl.set_setting(key, on))
        return t

    def _hotkey(self, key):
        e = QKeySequenceEdit(QKeySequence(self.ctl.s[key]))
        e.setMaximumSequenceLength(1)
        e.setFixedWidth(150)
        e.editingFinished.connect(lambda: self._set_hotkey(key, e))
        return e

    def _set_hotkey(self, key, edit):
        text = edit.keySequence().toString(QKeySequence.PortableText).split(",")[0].strip()
        if text:
            self.ctl.set_setting(key, text)
        self.show_status()

    def show_status(self):
        bad = [name for key, name in (("hk_read", "Read part of the screen"), ("hk_pause", "Pause / resume"))
               if key in self.ctl.hotkey_errors]
        self.hk_status.setText(("⚠  Couldn't register: " + ", ".join(bad) + ". Another app may be using it, or it "
                                "needs Ctrl, Alt, Shift or Win.") if bad else "✓  Hotkeys work from any app.")

    def sync(self):
        self.speed.set_value(f"{self.ctl.s['speed']:g}×")

    def showEvent(self, e):
        super().showEvent(e)
        self.style_titlebar()

    def style_titlebar(self):
        win32.style_titlebar(int(self.winId()), P.bg, P.muted, P.border, P.dark)
