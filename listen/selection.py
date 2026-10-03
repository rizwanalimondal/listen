"""Highlight text anywhere, right-click, and a 'Read aloud' button appears beside the menu.

A low-level mouse hook watches for the gestures that select text (a drag, a double or triple click) and for
the right-click that follows. Getting the selected text means pressing Ctrl+C in that app, so the clipboard
is saved first and put back afterwards, and Clips is told to ignore the round trip.
"""
import math
import os
import time

from PySide6.QtCore import QEventLoop, QMimeData, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QPen
from PySide6.QtWidgets import QWidget

from . import win32
from .snip import to_logical
from .theme import G, P, font, icon_font
from .widgets import painter

CLIPS_IGNORE = "Local\\ClipsIgnoreCopy"
FRESH_SECS = 180  # a selection made within this long counts as "still selected"


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def snapshot(mime):
    copy = QMimeData()
    for f in mime.formats():
        copy.setData(f, mime.data(f))
    if mime.hasImage():
        copy.setImageData(mime.imageData())
    return copy


def grab_selected_text(target):
    """The text currently selected in `target`, or None. The clipboard is left exactly as it was."""
    if not win32.force_foreground(target):
        return None
    mutex = win32.hold_named_mutex(CLIPS_IGNORE)  # Clips skips clipboard changes while this exists
    cb = QGuiApplication.clipboard()
    saved = snapshot(cb.mimeData())
    before = win32.clipboard_sequence()
    text = None
    try:
        wait(60)
        if win32.send_copy(target):
            for _ in range(45):  # up to ~0.9 s for slow apps
                wait(20)
                if win32.clipboard_sequence() != before:
                    wait(60)  # apps often write several formats in a row
                    mime = cb.mimeData()
                    text = mime.text() if mime.hasText() else None
                    break
    finally:
        if win32.clipboard_sequence() != before:
            cb.setMimeData(saved)
        QTimer.singleShot(1500, lambda: win32.release_handle(mutex))
    return text.strip() if text and text.strip() else None


class Watcher(QObject):
    """Turns raw mouse events into 'the user right-clicked, probably on a selection'."""
    right_clicked = Signal(int, int, bool, int)  # physical x, y, looks selected, target window

    def __init__(self, chip):
        super().__init__()
        self.chip = chip
        self.down = None              # (x, y, t) of the last left press
        self.last_up = (0, 0, 0.0)
        self.clicks = 0
        self.selected = None          # (t, window) of the last selection gesture
        self.ok = win32.install_mouse_hook(self._event)

    def looks_selected(self, hwnd):
        return bool(self.selected and self.selected[1] == hwnd and time.monotonic() - self.selected[0] < FRESH_SECS)

    def _event(self, msg, x, y):
        now = time.monotonic()
        if msg == win32.WM_LBUTTONDOWN:
            if self.chip.isVisible():
                if self.chip.hit(x, y):
                    QTimer.singleShot(0, self.chip.activate)  # the menu may swallow the click, so act on it here
                    return
                QTimer.singleShot(0, self.chip.hide)
            lx, ly, lt = self.last_up
            double = now - lt < win32.double_click_ms() / 1000 and abs(x - lx) < 5 and abs(y - ly) < 5
            self.clicks = self.clicks + 1 if double else 1
            self.down = (x, y, now)
        elif msg == win32.WM_LBUTTONUP and self.down:
            dx, dy, _ = self.down
            dragged = math.hypot(x - dx, y - dy) > 6
            if dragged or self.clicks >= 2:
                self.selected = (now, win32.root_window_at(x, y))
            elif self.clicks == 1:
                self.selected = None  # a plain click usually clears a selection
            self.last_up = (x, y, now)
        elif msg == win32.WM_RBUTTONDOWN and self.chip.isVisible() and not self.chip.hit(x, y):
            QTimer.singleShot(0, self.chip.hide)
        elif msg == win32.WM_RBUTTONUP:
            hwnd = win32.root_window_at(x, y)
            looks = self.looks_selected(hwnd)
            QTimer.singleShot(0, lambda: self.right_clicked.emit(x, y, looks, hwnd or 0))

    def stop(self):
        win32.remove_mouse_hook()


class Chip(QWidget):
    """The little 'Read aloud' button that appears next to a right-click menu."""
    activated = Signal(int)  # target window

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setCursor(Qt.PointingHandCursor)
        self.target = 0
        f = font(9.5, 600)
        self.setFixedSize(QFontMetrics(f).horizontalAdvance("Read aloud") + 58, 38 + 8)
        self.timer = QTimer(self, singleShot=True, interval=6000)
        self.timer.timeout.connect(self.hide)
        self.phys = QRect()

    def show_near(self, x, y, target):
        """Place it just above-left of the pointer, where right-click menus don't open."""
        self.target = target
        screen = next((s for s in QGuiApplication.screens()
                       if QRect(s.geometry().topLeft(), s.geometry().size() * s.devicePixelRatio()).contains(x, y)),
                      QGuiApplication.primaryScreen())
        pt = to_logical(screen, x, y)
        g = screen.availableGeometry()
        px = pt.x() - self.width() - 6
        if px < g.left():
            px = pt.x() + 6
        py = max(g.top(), pt.y() - self.height() - 2)
        self.move(px, py)
        dpr = screen.devicePixelRatio()
        sg = screen.geometry()
        tl = QPoint(int(sg.x() + (px - sg.x()) * dpr), int(sg.y() + (py - sg.y()) * dpr))
        self.phys = QRect(tl, self.size() * dpr)
        self.show()
        self.raise_()
        self.timer.start()

    def hit(self, x, y):
        return self.isVisible() and self.phys.contains(x, y)

    def activate(self):
        if self.isVisible():
            self.hide()
            self.activated.emit(self.target)

    def mousePressEvent(self, e):
        self.activate()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(4, 3, -4, -5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawRoundedRect(r.translated(0, 2), r.height() / 2, r.height() / 2)
        p.setPen(QPen(P.c("border"), 1))
        p.setBrush(P.c("raised") if self.underMouse() else P.c("surface"))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(P.c("accent"))
        p.setFont(icon_font(14))
        p.drawText(QRectF(r.x() + 12, r.y(), 20, r.height()), Qt.AlignCenter, G.SPEAKER)
        p.setPen(P.c("text"))
        p.setFont(font(9.5, 600))
        p.drawText(r.adjusted(38, 0, -12, 0), Qt.AlignVCenter | Qt.AlignLeft, "Read aloud")
