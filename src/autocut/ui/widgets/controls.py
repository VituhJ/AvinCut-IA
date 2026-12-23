from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QColorDialog, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget)

from ..theme import theme as T


def label(text: str, role: str = "", wrap: bool = False) -> QLabel:
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def tool(icon: str, tip: str, slot=None, flat: bool = True, checkable: bool = False) -> QToolButton:
    b = QToolButton()
    b.setIcon(T.icon(icon))
    b.setIconSize(QSize(20, 20))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setProperty("flat", flat)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)      # clicar não rouba a barra de espaço do player
    b.setCheckable(checkable)
    if slot:
        b.clicked.connect(slot)
    return b


def button(text: str, slot=None, primary: bool = False, icon: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setProperty("primary", primary)
    if icon:
        b.setIcon(T.icon(icon, T.ON_ACCENT if primary else T.TEXT))
        b.setIconSize(QSize(18, 18))
    if slot:
        b.clicked.connect(lambda: slot())
    return b


def line() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background: {T.LINE};")
    return f


def scroll(w: QWidget) -> QScrollArea:
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    s.setWidget(w)
    return s


class Switch(QAbstractButton):
    """Liga/desliga desenhado, com foco de teclado visível."""

    def __init__(self, name: str = ""):
        super().__init__()
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(38, 22)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        p.setPen(QColor(T.TEXT if self.hasFocus() else T.ACCENT if on else "#4A4F59"))
        p.setBrush(QColor(T.ACCENT if on else T.BG))
        p.setOpacity(1 if self.isEnabled() else 0.4)
        p.drawRoundedRect(QRectF(1, 1, 36, 20), 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.ON_ACCENT if on else T.DIM))
        p.drawEllipse(QRectF(19 if on else 5, 4, 14, 14))


class Segmented(QWidget):
    changed = Signal(object)

    def __init__(self, options: list[tuple], value=None):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.values = [v for v, _ in options]
        for i, (_, text) in enumerate(options):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setProperty("seg", True)
            self.group.addButton(b, i)
            lay.addWidget(b, 1)
        self.set(value if value is not None else self.values[0])
        self.group.idClicked.connect(lambda i: self.changed.emit(self.values[i]))

    def set(self, v):
        if v in self.values:
            self.group.button(self.values.index(v)).setChecked(True)

    def value(self):
        return self.values[self.group.checkedId()]


class Combo(QComboBox):
    """Combo por valor; a roda do mouse não altera nada sem foco."""
    picked = Signal(object)

    def __init__(self, options: list[tuple], value=None):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumContentsLength(6)
        self.setMinimumWidth(138)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for v, t in options:
            self.addItem(t, v)
        self.set(value)
        self.activated.connect(lambda _: self.picked.emit(self.currentData()))

    def set(self, v):
        for i in range(self.count()):
            if self.itemData(i) == v:
                self.setCurrentIndex(i)
                return

    def value(self):
        return self.currentData()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(T.DIM if self.isEnabled() else T.FAINT), 1.6))
        x, y = self.width() - 13, self.height() / 2
        p.drawPolyline([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])

    def wheelEvent(self, e):
        e.ignore()


class ValueSlider(QWidget):
    changed = Signal(float)          # só ao soltar ou por teclado

    def __init__(self, lo: float, hi: float, step: float, fmt, value: float = 0, name: str = ""):
        super().__init__()
        self.lo, self.step, self.fmt = lo, step, fmt
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.s = QSlider(Qt.Orientation.Horizontal)
        self.s.setAccessibleName(name)
        self.s.setRange(0, round((hi - lo) / step))
        self.s.wheelEvent = lambda e: e.ignore()
        self.l = label("", "dim")
        self.l.setMinimumWidth(52)
        self.l.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.s, 1)
        lay.addWidget(self.l)
        self.set(value)
        self.s.valueChanged.connect(self._moved)
        self.s.sliderReleased.connect(lambda: self.changed.emit(self.value()))

    def _moved(self, _):
        self.l.setText(self.fmt(self.value()))
        if not self.s.isSliderDown():
            self.changed.emit(self.value())

    def value(self) -> float:
        return round(self.lo + self.s.value() * self.step, 4)

    def set(self, v: float):
        self.s.blockSignals(True)
        self.s.setValue(round((v - self.lo) / self.step))
        self.s.blockSignals(False)
        self.l.setText(self.fmt(self.value()))


class ColorButton(QPushButton):
    changed = Signal(str)

    def __init__(self, name: str):
        super().__init__()
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.color = "#FFFFFF"
        self.clicked.connect(self._pick)

    def set(self, c: str):
        self.color = c
        q = QColor(c)
        self.setText(c.upper())
        fg = "#111111" if q.lightnessF() > 0.55 else "#FFFFFF"
        self.setStyleSheet(f"background:{c}; color:{fg}; border:1px solid {T.LINE}; border-radius:5px; padding:4px;")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color), self.window(), self.toolTip())
        if c.isValid():
            self.set(c.name())
            self.changed.emit(c.name())


def row(text: str, w: QWidget, tip: str = "", stretch: bool = False) -> QWidget:
    """Rótulo à esquerda e controle à direita."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 2, 0, 2)
    l = label(text)
    if tip:
        l.setToolTip(tip)
        w.setToolTip(tip)
    if not w.accessibleName():
        w.setAccessibleName(text)
    lay.addWidget(l, 0 if stretch else 1)
    lay.addWidget(w, 1 if stretch else 0)
    return box


def stacked(text: str, w: QWidget, tip: str = "") -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 2, 0, 4)
    lay.setSpacing(4)
    l = label(text, "dim")
    if tip:
        l.setToolTip(tip)
        w.setToolTip(tip)
    if not w.accessibleName():
        w.setAccessibleName(text)
    lay.addWidget(l)
    lay.addWidget(w)
    return box
