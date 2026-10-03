"""Custom painted widgets (shared look with Pomodoro). Colors come from the live palette at paint time."""
from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QMenu, QWidget

from .theme import ACCENTS, G, P, accent_swatch, font, icon_font


def lerp_color(a, b, t):
    a, b = QColor(a), QColor(b)
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * t, a.greenF() + (b.greenF() - a.greenF()) * t,
                           a.blueF() + (b.blueF() - a.blueF()) * t, a.alphaF() + (b.alphaF() - a.alphaF()) * t)


def painter(widget):
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    return p


class Anim(QVariantAnimation):
    def __init__(self, parent, on_value, ms=250, curve=QEasingCurve.OutCubic):
        super().__init__(parent)
        self.setDuration(ms)
        self.setEasingCurve(curve)
        self.valueChanged.connect(on_value)

    def go(self, start, end):
        self.stop()
        self.setStartValue(start)
        self.setEndValue(end)
        self.start()


class Button(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)


class IconButton(Button):
    def __init__(self, glyph, size=34, px=16, tip="", color="muted", hover="text", shape="circle", parent=None):
        super().__init__(parent)
        self.glyph, self.px, self.shape = glyph, px, shape
        self.color, self.hover_color, self.tint = color, hover, None
        self.setFixedSize(size, size)
        self.setToolTip(tip)

    def set_glyph(self, glyph, tip=None):
        self.glyph = glyph
        if tip is not None:
            self.setToolTip(tip)
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hover = self.underMouse()
        if hover or self.isDown():
            p.setPen(Qt.NoPen)
            p.setBrush(P.overlay(.13 if self.isDown() else .08))
            if self.shape == "circle":
                p.drawEllipse(r)
            else:
                p.drawRoundedRect(r, 8, 8)
        p.setPen(P.c(self.tint or (self.hover_color if hover else self.color)) if self.isEnabled() else P.c("faint"))
        p.setFont(icon_font(self.px))
        p.drawText(self.rect(), Qt.AlignCenter, self.glyph)


class Toggle(Button):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(42, 24)
        self.pos_ = 1.0 if checked else 0.0
        self._anim = Anim(self, self._set_pos, 180)
        self.toggled.connect(lambda on: self._anim.go(self.pos_, 1.0 if on else 0.0))

    def _set_pos(self, v):
        self.pos_ = v
        self.update()

    def set_quietly(self, on):
        self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(False)
        self.pos_ = 1.0 if on else 0.0
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = P.c("accent")
        p.setPen(QPen(lerp_color(P.faint, on, self.pos_), 1))
        p.setBrush(lerp_color(P.surface2, on, self.pos_))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 8
        x = r.x() + 4 + self.pos_ * (r.width() - d - 8)
        p.setPen(Qt.NoPen)
        p.setBrush(lerp_color(P.muted, P.bg if P.dark else "#ffffff", self.pos_))
        p.drawEllipse(QRectF(x, r.y() + 4, d, d))


class Dropdown(Button):
    changed = Signal(str)

    def __init__(self, options, value, width=150, parent=None):
        super().__init__(parent)
        self.options, self.value = list(options), value
        self.setFixedSize(width, 32)
        self.clicked.connect(self._open)

    def set_value(self, v):
        self.value = v
        self.update()

    def _open(self):
        m = QMenu(self)
        for o in self.options:
            a = m.addAction(("✓  " if o == self.value else "     ") + o)
            a.triggered.connect(lambda _=False, o=o: self._pick(o))
        m.exec(self.mapToGlobal(QPoint(0, self.height() + 4)))

    def _pick(self, o):
        if o != self.value:
            self.set_value(o)
            self.changed.emit(o)

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(QPen(P.c("border"), 1))
        p.setBrush(P.c("hover") if self.underMouse() else P.c("surface2"))
        p.drawRoundedRect(r, 8, 8)
        p.setPen(P.c("text"))
        p.setFont(font(10))
        p.drawText(r.adjusted(12, 0, -28, 0), Qt.AlignVCenter | Qt.AlignLeft, self.value)
        p.setPen(P.c("muted"))
        p.setFont(icon_font(10))
        p.drawText(r.adjusted(0, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight, G.DOWN)


class Swatches(QWidget):
    changed = Signal(str)

    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.names, self.value, self.hover = list(ACCENTS), value, -1
        self.setFixedSize(len(self.names) * 30 + 2, 30)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_value(self, v):
        self.value = v
        self.update()

    def _index(self, x):
        i = int(x // 30)
        return i if 0 <= i < len(self.names) else -1

    def paintEvent(self, _e):
        p = painter(self)
        for i, name in enumerate(self.names):
            c = QPointF(16 + i * 30, 15)
            if name == self.value or i == self.hover:
                p.setPen(QPen(P.c("text") if name == self.value else P.c("faint"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, 12.5, 12.5)
            p.setPen(Qt.NoPen)
            p.setBrush(accent_swatch(name))
            p.drawEllipse(c, 9, 9)

    def mouseMoveEvent(self, e):
        i = self._index(e.position().x())
        if i != self.hover:
            self.hover = i
            self.setToolTip(self.names[i] if i >= 0 else "")
            self.update()

    def leaveEvent(self, _e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._index(e.position().x())
        if i >= 0 and self.names[i] != self.value:
            self.set_value(self.names[i])
            self.changed.emit(self.value)


class Chip(Button):
    def __init__(self, text="", glyph=None, parent=None, height=30):
        super().__init__(parent)
        self.text_, self.glyph, self.glyph_color = text, glyph, "muted"
        self.selected = None  # None = plain chip; True/False = segment in a Segmented control
        self.setFixedHeight(height)

    def sizeHint(self):
        w = 30 + QFontMetrics(font(9.5)).horizontalAdvance(self.text_) + (22 if self.glyph else 0)
        return QSize(w, self.height())

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(Qt.NoPen)
        p.setBrush(P.c("surface2") if self.underMouse() or self.selected else P.c("surface"))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        x = r.x() + 12
        if self.glyph:
            p.setPen(P.c(self.glyph_color))
            p.setFont(icon_font(12))
            p.drawText(QRectF(x, r.y(), 16, r.height()), Qt.AlignCenter, self.glyph)
            x += 22
        p.setFont(font(9.5, 600 if self.selected else 400))
        p.setPen(P.c("muted") if self.selected is False else P.c("text"))
        p.drawText(QRectF(x, r.y(), r.right() - x - 10, r.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text_)


class Segmented(QWidget):
    changed = Signal(int)

    def __init__(self, options, height=28):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        self.chips = []
        for i, o in enumerate(options):
            c = Chip(o, height=height)
            c.clicked.connect(lambda _=False, i=i: self.select(i, True))
            h.addWidget(c)
            self.chips.append(c)
        self.select(0)

    def select(self, i, emit=False):
        self.index = i
        for j, c in enumerate(self.chips):
            c.selected = j == i
            c.update()
        if emit:
            self.changed.emit(i)


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")


def label(text, kind=None, wrap=False):
    lab = QLabel(text)
    if kind:
        lab.setObjectName(kind)
    lab.setWordWrap(wrap)
    return lab
