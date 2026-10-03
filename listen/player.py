"""The floating player: what's being read, and pause / back / forward / speed / copy / close.

It never takes keyboard focus, so you can keep working while it reads.
"""
import math
import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMenu, QWidget

from .speech import SPEEDS
from .theme import G, P, font, icon_font
from .widgets import Button, IconButton, painter

SHADOW = 12
W, H = 560, 72


class SpeedButton(Button):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.speed = 1.0
        self.setFixedSize(52, 30)
        self.setToolTip("Speed  ·  click to change, right-click for the list")

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(Qt.NoPen)
        p.setBrush(P.overlay(.12 if self.underMouse() else .07))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(P.c("text"))
        p.setFont(font(9, 600))
        p.drawText(r, Qt.AlignCenter, f"{self.speed:g}×")


class Player(QWidget):
    def __init__(self, ctl):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.ctl, self.reader = ctl, ctl.reader
        self.status, self.busy, self.drag = "", False, None
        self.setFixedSize(W + 2 * SHADOW, H + 2 * SHADOW)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(SHADOW + 64, SHADOW + 10, SHADOW + 10, SHADOW + 12)
        lay.setSpacing(2)
        lay.addStretch(1)  # the text area is painted
        self.prev = IconButton(G.PREV, 34, 14, "Back a sentence")
        self.prev.clicked.connect(lambda: self.reader.skip(-1))
        self.play = IconButton(G.PAUSE, 38, 17, "Pause / resume", color="text")
        self.play.clicked.connect(self.reader.toggle)
        self.next = IconButton(G.NEXT, 34, 14, "Forward a sentence")
        self.next.clicked.connect(lambda: self.reader.skip(1))
        self.speed = SpeedButton()
        self.speed.clicked.connect(self._cycle_speed)
        self.speed.setContextMenuPolicy(Qt.CustomContextMenu)
        self.speed.customContextMenuRequested.connect(self._speed_menu)
        self.copy = IconButton(G.COPY, 34, 13, "Copy the text")
        self.copy.clicked.connect(self._copy)
        self.close_btn = IconButton(G.CLOSE, 34, 12, "Stop")
        self.close_btn.clicked.connect(ctl.stop)
        for w in (self.prev, self.play, self.next):
            lay.addWidget(w)
        lay.addSpacing(4)
        lay.addWidget(self.speed)
        lay.addSpacing(2)
        lay.addWidget(self.copy)
        lay.addWidget(self.close_btn)
        self.anim = QTimer(self, interval=50)
        self.anim.timeout.connect(self.update)
        self.hide_timer = QTimer(self, singleShot=True)
        self.hide_timer.timeout.connect(self.hide)
        self.reader.changed.connect(self.sync)

    # -- showing ---------------------------------------------------------
    def place(self):
        pos = self.ctl.s.get("player_pos")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if pos and any(sc.availableGeometry().contains(QPoint(pos[0] + 40, pos[1] + 40))
                       for sc in QGuiApplication.screens()):
            self.move(pos[0], pos[1])
        else:
            self.move(screen.center().x() - self.width() // 2, screen.bottom() - self.height() - 8)

    def show_status(self, text, busy=True, hide_after=0):
        """A message instead of a sentence: 'Reading the screen…', 'No text found here', ..."""
        self.status, self.busy = text, busy
        self.hide_timer.stop()
        if not self.isVisible():
            self.place()
            self.show()
        self.anim.start()
        self.sync()
        if hide_after:
            self.hide_timer.start(hide_after)

    def sync(self):
        r = self.reader
        if r.state != "idle":
            self.status = ""
            if not self.isVisible():
                self.place()
                self.show()
            self.hide_timer.stop()
            self.anim.start()
        elif not self.status and self.isVisible():
            self.hide_timer.start(1800)  # finished: fade away shortly
        playing = r.state in ("playing", "preparing")
        self.play.set_glyph(G.PAUSE if playing else G.PLAY, "Pause" if playing else "Resume")
        for b in (self.prev, self.next, self.play):
            b.setEnabled(r.state != "idle")
        self.copy.setEnabled(bool(r.text))
        self.speed.speed = self.ctl.s["speed"]
        self.update()

    def hideEvent(self, e):
        self.anim.stop()
        self.status = ""
        super().hideEvent(e)

    # -- actions ---------------------------------------------------------
    def _cycle_speed(self):
        cur = self.ctl.s["speed"]
        nxt = SPEEDS[(SPEEDS.index(cur) + 1) % len(SPEEDS)] if cur in SPEEDS else 1.0
        self.ctl.set_speed(nxt)

    def _speed_menu(self, pos):
        m = QMenu(self)
        for sp in SPEEDS:
            m.addAction(("✓  " if sp == self.ctl.s["speed"] else "     ") + f"{sp:g}×").triggered.connect(
                lambda _=False, sp=sp: self.ctl.set_speed(sp))
        m.exec(self.speed.mapToGlobal(pos))

    def _copy(self):
        if self.reader.text:
            QApplication.clipboard().setText(self.reader.text)
            self.copy.set_glyph(G.CHECK)
            QTimer.singleShot(1200, lambda: self.copy.set_glyph(G.COPY))

    # -- dragging --------------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, e):
        if self.drag is not None:
            self.drag = None
            self.ctl.s["player_pos"] = [self.x(), self.y()]
            self.ctl.s.save()

    # -- painting --------------------------------------------------------
    def paintEvent(self, _e):
        p = painter(self)
        card = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        p.setPen(Qt.NoPen)
        for i in range(SHADOW, 0, -2):
            p.setBrush(QColor(0, 0, 0, int(30 * (1 - i / SHADOW) ** 2)))
            p.drawRoundedRect(card.adjusted(-i, -i + 3, i, i + 3), 18 + i, 18 + i)
        p.setPen(QPen(P.c("border"), 1))
        p.setBrush(P.c("surface"))
        p.drawRoundedRect(card.adjusted(.5, .5, -.5, -.5), 18, 18)

        r = self.reader
        # the speaking indicator: little bars that move while audio plays
        icon = QRectF(card.x() + 16, card.center().y() - 16, 32, 32)
        p.setPen(Qt.NoPen)
        p.setBrush(P.c("accent", .16))
        p.drawRoundedRect(icon, 10, 10)
        t = time.monotonic()
        active = r.state == "playing"
        waiting = r.state == "preparing" or (self.status and self.busy)
        p.setBrush(P.c("accent"))
        for i in range(4):
            if active:
                h = 6 + 12 * abs(math.sin(t * 5.5 + i * 1.3))
            elif waiting:
                h = 6 + 8 * max(0.0, math.sin(t * 4 - i * .8))
            else:
                h = 6
            x = icon.x() + 8 + i * 5
            p.drawRoundedRect(QRectF(x, icon.center().y() - h / 2, 3, h), 1.5, 1.5)

        # text: a status line, or what's being read right now
        x0 = card.x() + 60
        right = self.prev.x() - 10
        width = max(40.0, right - x0)
        if self.status:
            head, body = "Listen", self.status
        else:
            head = {"preparing": "Getting the voice ready…" if r.index == 0 else "Loading…",
                    "playing": "Reading", "paused": "Paused"}.get(r.state, "Done")
            if r.parts:
                head += f"  ·  {r.index + 1} of {len(r.parts)}"
            if r.offline_now:
                head += "  ·  offline voice"
            body = r.current_text or ""
        p.setFont(font(8, 600))
        p.setPen(P.c("muted"))
        p.drawText(QRectF(x0, card.y() + 12, width, 16), Qt.AlignVCenter | Qt.AlignLeft, head)
        bf = font(10)
        p.setFont(bf)
        p.setPen(P.c("text"))
        p.drawText(QRectF(x0, card.y() + 30, width, 22), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(bf).elidedText(body, Qt.ElideRight, int(width)))
        if r.parts:  # progress through the whole text
            bar = QRectF(card.x() + 18, card.bottom() - 6, card.width() - 36, 2.5)
            p.setBrush(P.overlay(.08))
            p.drawRoundedRect(bar, 1.25, 1.25)
            p.setBrush(P.c("accent"))
            p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * r.progress(), bar.height()), 1.25, 1.25)
