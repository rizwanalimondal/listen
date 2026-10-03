"""Drag a box over any part of the screen (or click a window) to read what's in it."""
import os

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QImage, QPen
from PySide6.QtWidgets import QMenu, QWidget

from . import win32
from .theme import P, font
from .widgets import painter

HINT = "Drag over what you want to hear  ·  Click a window to read all of it  ·  Esc to cancel"


def to_physical(screen, pt):
    g, dpr = screen.geometry(), screen.devicePixelRatio()
    return QPoint(int(g.x() + (pt.x() - g.x()) * dpr), int(g.y() + (pt.y() - g.y()) * dpr))


def to_logical(screen, x, y):
    g, dpr = screen.geometry(), screen.devicePixelRatio()
    return QPoint(int(g.x() + (x - g.x()) / dpr), int(g.y() + (y - g.y()) / dpr))


class Snip(QObject):
    picked = Signal(QImage, str)  # cropped image, "read" or "copy"
    cancelled = Signal()

    def __init__(self):
        super().__init__()
        self.overlays = []

    @property
    def active(self):
        return bool(self.overlays)

    def start(self):
        if self.overlays:
            return
        for screen in QGuiApplication.screens():  # freeze every screen first, so menus and tooltips stay put
            self.overlays.append(Overlay(self, screen, screen.grabWindow(0)))
        for o in self.overlays:
            o.show()
        under = QGuiApplication.screenAt(QCursor.pos())
        first = next((o for o in self.overlays if o.screen_ is under), self.overlays[0])
        first.raise_()
        win32.force_foreground(int(first.winId()))
        first.activateWindow()

    def finish(self, img=None, action="read"):
        for o in self.overlays:
            o.hide()
            o.deleteLater()
        self.overlays = []
        if img is not None and not img.isNull():
            self.picked.emit(img, action)
        else:
            self.cancelled.emit()


class Overlay(QWidget):
    def __init__(self, snip, screen, shot):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.snip, self.screen_, self.shot = snip, screen, shot
        self.setGeometry(screen.geometry())
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.start = self.end = None
        self.hover_rect = None

    def selection(self):
        if self.start is None or self.end is None:
            return None
        return QRect(self.start, self.end).normalized()

    def _crop(self, rect):
        dpr = self.shot.devicePixelRatio()
        r = QRect(int(rect.x() * dpr), int(rect.y() * dpr), int(rect.width() * dpr), int(rect.height() * dpr))
        return self.shot.copy(r).toImage()

    def _window_rect(self, local_pt):
        """The app window under a point, in this overlay's coordinates."""
        phys = to_physical(self.screen_, self.mapToGlobal(local_pt))
        found = win32.window_rect_at(phys.x(), phys.y(), os.getpid())
        if not found:
            return None
        l, t, r, b = found
        tl, br = to_logical(self.screen_, l, t), to_logical(self.screen_, r, b)
        return QRect(self.mapFromGlobal(tl), self.mapFromGlobal(br)).intersected(self.rect())

    # -- mouse -----------------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.start = self.end = e.position().toPoint()
            self.update()
        elif e.button() == Qt.RightButton:
            self._menu(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self.start is not None and e.buttons() & Qt.LeftButton:
            self.end = e.position().toPoint()
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.start is None:
            return
        self.end = e.position().toPoint()
        sel = self.selection()
        if sel.width() < 6 and sel.height() < 6:  # a click: read the whole window under it
            sel = self._window_rect(self.end)
            if not sel or sel.isEmpty():
                self.start = self.end = None
                self.update()
                return
        self.snip.finish(self._crop(sel), "read")

    def _menu(self, pos):
        sel = self.selection()
        m = QMenu(self)
        if sel and sel.width() >= 6:
            m.addAction("Read aloud").triggered.connect(lambda: self.snip.finish(self._crop(sel), "read"))
            m.addAction("Copy text").triggered.connect(lambda: self.snip.finish(self._crop(sel), "copy"))
            m.addSeparator()
        m.addAction("Cancel").triggered.connect(lambda: self.snip.finish())
        m.exec(pos)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.snip.finish()

    # -- drawing ---------------------------------------------------------
    def paintEvent(self, _e):
        p = painter(self)
        p.drawPixmap(self.rect(), self.shot)
        sel = self.selection()
        shade = QColor(0, 0, 0, 110)
        if sel and (sel.width() > 2 or sel.height() > 2):
            for r in (QRect(0, 0, self.width(), sel.top()), QRect(0, sel.bottom() + 1, self.width(), self.height()),
                      QRect(0, sel.top(), sel.left(), sel.height()), QRect(sel.right() + 1, sel.top(), self.width(), sel.height())):
                p.fillRect(r, shade)
            p.setPen(QPen(P.c("accent"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(sel).adjusted(-1, -1, 1, 1))
        else:
            p.fillRect(self.rect(), shade)
        # the hint pill at the top of the screen the pointer is on
        if self.screen_ is QGuiApplication.screenAt(QCursor.pos()):
            f = font(10, 600)
            w = QFontMetrics(f).horizontalAdvance(HINT) + 40
            pill = QRectF((self.width() - w) / 2, 24, w, 38)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(24, 24, 26, 230))
            p.drawRoundedRect(pill, 19, 19)
            p.setPen(QColor("#f2f2f5"))
            p.setFont(f)
            p.drawText(pill, Qt.AlignCenter, HINT)
