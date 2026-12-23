"""Identidade visual original do AutoCut: grafite quente, cobre como ação, uma cor por faixa."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

BG, PANEL, CTRL, HOVER, LINE = "#131417", "#1A1C20", "#25282E", "#2F333B", "#2E3138"
TEXT, DIM, FAINT = "#ECE9E4", "#A3A6AD", "#6D717A"
ACCENT, ACCENT_HI, ON_ACCENT = "#E58F58", "#F2A675", "#1D120A"
VIDEO, AUDIO, CAPTION = "#4E6A8F", "#4C9A8E", "#8D7AB8"
OK, WARN, BAD = "#7DBE8A", "#E3B85B", "#E0685F"

_S = 'fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"'
ICONS = {
    "play": '<path d="M8 5.5v13l10.5-6.5z" fill="{c}"/>',
    "pause": '<path d="M8 5.5v13M16 5.5v13" stroke="{c}" stroke-width="3.4" stroke-linecap="round"/>',
    "prev": f'<path d="M6 6v12M18 6.5v11L9.5 12z" {_S}/>',
    "next": f'<path d="M18 6v12M6 6.5v11l8.5-5.5z" {_S}/>',
    "undo": f'<path d="M9 14H5V10M5.3 13.6A8 8 0 1 1 7 18.5" {_S}/>',
    "redo": f'<path d="M15 14h4V10M18.700 13.6A8 8 0 1 0 17 18.5" {_S}/>',
    "save": f'<path d="M5 5h11l3 3v11H5zM8.500 5v4.500h6V5M8 19v-5.500h8V19" {_S}/>',
    "export": f'<path d="M12 15V4M8 7.500 12 4l4 3.500M5 14v5.500h14V14" {_S}/>',
    "split": f'<path d="M12 4v16M4 8h4.500v8H4M20 8h-4.500v8H20" {_S}/>',
    "trash": f'<path d="M5 7h14M10 4h4M7 7l.8 12.500h8.400L17 7M10.500 11v5M13.500 11v5" {_S}/>',
    "join": f'<path d="M4 8h16v8H4zM9 12h6M12.800 9.900 15 12l-2.200 2.100" {_S}/>',
    "home": f'<path d="M4 11.500 12 5l8 6.500M6.500 10v9h11v-9" {_S}/>',
    "gear": f'<circle cx="12" cy="12" r="3" {_S}/><path d="M12 3.500v3M12 17.500v3M3.500 12h3M17.500 12h3M6 6l2.100 2.100M15.900 15.900 18 18M6 18l2.100-2.100M15.900 8.100 18 6" {_S}/>',
    "folder": f'<path d="M3.500 18.500v-12h6l2 2.500h9v9.500z" {_S}/>',
    "plus": f'<path d="M12 5v14M5 12h14" {_S}/>',
    "check": f'<path d="M5 12.500 10 17.500 19 7" {_S}/>',
    "x": f'<path d="M6.500 6.500l11 11M17.500 6.500l-11 11" {_S}/>',
    "volume": f'<path d="M4 10v4h3.500L12 18V6L7.500 10zM15.500 9.500a3.500 3.500 0 0 1 0 5M18 7a7 7 0 0 1 0 10" {_S}/>',
    "mute": f'<path d="M4 10v4h3.500L12 18V6L7.500 10zM16 10l4.500 4.500M20.500 10 16 14.500" {_S}/>',
    "wand": f'<path d="M5 19 15 9M13 7l4 4M18 3.500v3M16.500 5h3M8 4.500v2.400M6.800 5.700h2.400M19 14v2.400M17.800 15.200h2.400" {_S}/>',
    "lock": f'<path d="M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 0 1 7 0v3" {_S}/>',
}


@lru_cache(256)
def pixmap(name: str, color: str = TEXT, size: int = 20, ratio: float = 2.0) -> QPixmap:
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{ICONS[name].format(c=color)}</svg>'
    px = QPixmap(int(size * ratio), int(size * ratio))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, size * ratio, size * ratio))
    p.end()
    px.setDevicePixelRatio(ratio)
    return px


def icon(name: str, color: str = TEXT) -> QIcon:
    i = QIcon(pixmap(name, color))
    i.addPixmap(pixmap(name, FAINT), QIcon.Mode.Disabled)
    return i


def logo(p: QPainter, r: QRectF):
    """Marca: uma faixa de vídeo cortada e deslocada."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    s = r.width() / 24
    p.translate(r.topLeft())
    p.scale(s, s)
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF
    p.setBrush(QColor(ACCENT))
    p.drawPolygon(QPolygonF([QPointF(2, 5), QPointF(13.5, 5), QPointF(8.5, 15.5), QPointF(2, 15.5)]))
    p.setBrush(QColor(TEXT))
    p.drawPolygon(QPolygonF([QPointF(15.5, 8.5), QPointF(22, 8.5), QPointF(22, 19), QPointF(10.5, 19)]))
    p.restore()


def app_icon() -> QIcon:
    ic = QIcon()
    for n in (16, 24, 32, 48, 64, 128, 256):
        px = QPixmap(n, n)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#1F2126"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(0, 0, n, n), n * .2, n * .2)
        logo(p, QRectF(n * .14, n * .14, n * .72, n * .72))
        p.end()
        ic.addPixmap(px)
    return ic


QSS = f"""
* {{ font-family: "Segoe UI"; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog, #root {{ background: {BG}; }}
QToolTip {{ background: {CTRL}; color: {TEXT}; border: 1px solid {LINE}; padding: 5px 7px; }}
#panel {{ background: {PANEL}; }}
#topbar {{ background: {PANEL}; border-bottom: 1px solid {LINE}; }}
#status {{ background: {PANEL}; border-top: 1px solid {LINE}; }}
QLabel {{ background: transparent; }}
QLabel[role="dim"] {{ color: {DIM}; }}
QLabel[role="h1"] {{ font-size: 26px; font-weight: 600; }}
QLabel[role="h2"] {{ font-size: 16px; font-weight: 600; }}
QLabel[role="h3"] {{ font-weight: 600; }}
QLabel[role="warn"] {{ color: {WARN}; }}
QPushButton, QToolButton {{ background: {CTRL}; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; }}
QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus {{ border: 1px solid {ACCENT}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {BG}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {FAINT}; background: {PANEL}; }}
QToolButton {{ padding: 5px; }}
QToolButton[flat="true"] {{ background: transparent; border: 1px solid transparent; }}
QToolButton[flat="true"]:hover {{ background: {HOVER}; }}
QToolButton[flat="true"]:focus {{ border: 1px solid {ACCENT}; }}
QPushButton[primary="true"] {{ background: {ACCENT}; color: {ON_ACCENT}; border: 1px solid {ACCENT}; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: {ACCENT_HI}; }}
QPushButton[primary="true"]:focus {{ border: 2px solid {TEXT}; }}
QPushButton[primary="true"]:disabled {{ background: #4A3A30; color: #9C8878; border-color: #4A3A30; }}
QPushButton[seg="true"] {{ border-radius: 0; padding: 5px 10px; background: {BG}; color: {DIM}; }}
QPushButton[seg="true"]:checked {{ background: {HOVER}; color: {TEXT}; font-weight: 600; }}
QPushButton[seg="true"]:focus {{ border: 1px solid {ACCENT}; }}
QPushButton[preset="true"] {{ background: {BG}; padding: 6px 4px; }}
QPushButton[preset="true"]:hover {{ background: {CTRL}; }}
QPushButton[preset="true"]:checked {{ background: #3A2C22; border: 1px solid {ACCENT}; color: {ACCENT_HI}; font-weight: 600; }}
QPushButton[preset="true"]:focus {{ border: 1px solid {ACCENT_HI}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{ background: {BG}; border: 1px solid {LINE};
  border-radius: 5px; padding: 4px 7px; selection-background-color: {ACCENT}; selection-color: {ON_ACCENT}; }}
QComboBox::drop-down {{ border: 0; width: 20px; }}
QComboBox QAbstractItemView {{ background: {CTRL}; border: 1px solid {LINE}; selection-background-color: {HOVER}; outline: 0; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {FAINT}; }}
#projectName {{ background: transparent; border: 1px solid transparent; font-weight: 600; }}
#projectName:hover {{ border-color: {LINE}; }}
#projectName:focus {{ border-color: {ACCENT}; background: {BG}; }}
QTabWidget::pane {{ border: 0; }}
QTabBar {{ background: {PANEL}; }}
QTabBar::tab {{ background: transparent; color: {DIM}; padding: 9px 12px 7px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:focus {{ color: {ACCENT_HI}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 0; }}
QScrollBar:horizontal {{ background: {PANEL}; height: 11px; margin: 0; }}
QScrollBar::handle {{ background: #40454F; border-radius: 4px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: #555B67; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; width: 0; height: 0; }}
QProgressBar {{ background: {BG}; border: 0; border-radius: 3px; height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {TEXT}; }}
QSlider::handle:horizontal:focus {{ background: {ACCENT_HI}; }}
QSlider::sub-page:horizontal:disabled {{ background: {LINE}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox:focus, QRadioButton:focus {{ color: {ACCENT_HI}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; border: 1px solid #5A606C; background: {BG}; border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("@CHECK@"); }}
QRadioButton::indicator:checked {{ border-color: {ACCENT}; background: qradialgradient(cx:.5, cy:.5, radius:.5, fx:.5, fy:.5,
  stop:0 {ACCENT}, stop:.52 {ACCENT}, stop:.60 {BG}, stop:1 {BG}); }}
QListWidget {{ background: transparent; border: 0; outline: 0; }}
QListWidget::item {{ border-radius: 6px; padding: 0; margin: 0 0 4px 0; }}
QListWidget::item:hover {{ background: {CTRL}; }}
QListWidget::item:selected {{ background: {HOVER}; }}
QMenu {{ background: {CTRL}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {HOVER}; }}
QSplitter::handle {{ background: {LINE}; }}
"""


def apply(app):
    app.setStyle("Fusion")
    pal = QPalette()
    for role, c in ((QPalette.ColorRole.Window, BG), (QPalette.ColorRole.Base, BG), (QPalette.ColorRole.AlternateBase, PANEL),
                    (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.WindowText, TEXT), (QPalette.ColorRole.Button, CTRL),
                    (QPalette.ColorRole.ButtonText, TEXT), (QPalette.ColorRole.Highlight, ACCENT),
                    (QPalette.ColorRole.HighlightedText, ON_ACCENT), (QPalette.ColorRole.PlaceholderText, FAINT),
                    (QPalette.ColorRole.ToolTipBase, CTRL), (QPalette.ColorRole.ToolTipText, TEXT)):
        pal.setColor(role, QColor(c))
    app.setPalette(pal)
    from ...infrastructure.paths import resource_root
    app.setStyleSheet(QSS.replace("@CHECK@", (resource_root() / "assets" / "check.svg").as_posix()))
