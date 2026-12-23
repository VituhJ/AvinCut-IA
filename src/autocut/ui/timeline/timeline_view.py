"""Timeline editável: régua, vídeo, áudio e legendas. Emite pedidos; quem altera o plano é a janela."""
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractScrollArea

from ...domain.edit_plan import EditPlan, Timeline
from ..theme import theme as T

RULER, VIDEO, AUDIO, CAPS, GAP = 24, 56, 40, 30, 4
HEAD = 64
EDGE = 6


def fmt(ms: int, frac: bool = True) -> str:
    s, x = divmod(max(0, int(ms)), 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return (f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}") + (f",{x // 100}" if frac else "")


class TimelineView(QAbstractScrollArea):
    seek = Signal(int)
    segment_selected = Signal(str)
    caption_selected = Signal(str)
    trim = Signal(str, int, int)              # id, nova entrada e saída na FONTE
    caption_moved = Signal(str, int, int)     # id, início e fim na TIMELINE
    zoom_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.plan: EditPlan | None = None
        self.tl: Timeline | None = None
        self.caps: list = []
        self.thumbs: QPixmap | None = None
        self.thumb_info = (0, 0, 0, 0)        # intervalo ms, largura, altura, total
        self.peaks = np.zeros(0, np.float32)
        self.scale = 0.05                     # px por ms
        self.pos = 0
        self.sel_seg = self.sel_cap = ""
        self.drag = None
        self.readonly = False
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)
        self.setFixedHeight(RULER + VIDEO + AUDIO + CAPS + 4 * GAP + 13)
        self.setAccessibleName("Linha do tempo")
        self.horizontalScrollBar().valueChanged.connect(self.viewport().update)

    # ---- dados ----
    def set_plan(self, plan: EditPlan | None, fit: bool = False, readonly: bool = False):
        self.plan, self.readonly = plan, readonly
        self.tl = Timeline(plan) if plan else None
        self.caps = self.tl.captions() if plan and plan.caption_style.enabled else []
        if fit:
            self.fit()
        self._ranges()
        self.viewport().update()

    def set_media(self, thumbs: QPixmap | None, info, peaks):
        self.thumbs, self.thumb_info, self.peaks = thumbs, info, peaks
        self.viewport().update()

    def select(self, seg: str = "", cap: str = ""):
        self.sel_seg, self.sel_cap = seg, cap
        self.viewport().update()

    def set_pos(self, ms: int, follow: bool = False):
        self.pos = ms
        if follow and not self.drag:
            x = self.x(ms)
            if x > self.viewport().width() - 60 or x < HEAD:
                self.horizontalScrollBar().setValue(int(ms * self.scale - 80))
        self.viewport().update()

    # ---- escala ----
    def _content(self) -> int:
        return self.viewport().width() - HEAD

    def _ranges(self):
        w = int((self.tl.duration if self.tl else 0) * self.scale) + 60
        b = self.horizontalScrollBar()
        b.setPageStep(max(1, self._content()))
        b.setRange(0, max(0, w - self._content()))

    def min_scale(self) -> float:
        return max(1e-5, (self._content() - 24) / max(1, self.tl.duration if self.tl else 1))

    def fit(self):
        self.scale = self.min_scale()
        self._ranges()
        self.horizontalScrollBar().setValue(0)
        self.zoom_changed.emit(0.0)

    def set_zoom(self, t: float, anchor_x: float | None = None):
        """t em 0..1, exponencial entre 'ver tudo' e quadro a quadro."""
        lo = self.min_scale()
        hi = max(lo * 1.5, 0.4)
        ax = anchor_x if anchor_x is not None else self.x(self.pos)
        ms = self.ms(ax)
        self.scale = lo * (hi / lo) ** min(1.0, max(0.0, t))
        self._ranges()
        self.horizontalScrollBar().setValue(int(ms * self.scale - (ax - HEAD)))
        self.viewport().update()

    def zoom(self) -> float:
        lo = self.min_scale()
        hi = max(lo * 1.5, 0.4)
        return min(1.0, max(0.0, np.log(self.scale / lo) / np.log(hi / lo)))

    def x(self, ms: float) -> float:
        return HEAD + ms * self.scale - self.horizontalScrollBar().value()

    def ms(self, x: float) -> int:
        return int((x - HEAD + self.horizontalScrollBar().value()) / self.scale)

    def resizeEvent(self, e):
        if self.plan and e.oldSize().width() > 0 and self.scale <= (e.oldSize().width() - HEAD - 24) / max(1, self.tl.duration) * 1.01:
            self.fit()
        self._ranges()

    # ---- pintura ----
    def _rows(self):
        y = RULER + GAP
        v = y, VIDEO
        a = y + VIDEO + GAP, AUDIO
        c = a[0] + AUDIO + GAP, CAPS
        return v, a, c

    def paintEvent(self, _):
        p = QPainter(self.viewport())
        W, H = self.viewport().width(), self.viewport().height()
        p.fillRect(0, 0, W, H, QColor(T.PANEL))
        (vy, vh), (ay, ah), (cy, ch) = self._rows()
        for y, h in ((vy, vh), (ay, ah), (cy, ch)):
            p.fillRect(QRectF(HEAD, y, W - HEAD, h), QColor(T.BG))
        if self.plan:
            p.setClipRect(QRectF(HEAD, 0, W - HEAD, H))
            self._ruler(p, W)
            for i, s in enumerate(self.plan.segments):
                x0, x1 = self.x(self.tl.start[i]), self.x(self.tl.seg_end(i))
                if x1 < HEAD or x0 > W:
                    continue
                sel = s.id == self.sel_seg
                r = QRectF(x0, vy, max(2, x1 - x0 - 1), vh)
                self._thumbs(p, r, s)
                p.setPen(QPen(QColor(T.ACCENT if sel else T.VIDEO), 2 if sel else 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r.adjusted(1, 1, -1, -1))
                for z in s.zooms:
                    a, b = x0 + (z.start - s.src_in) * self.scale, x0 + (z.end - s.src_in) * self.scale
                    p.fillRect(QRectF(a, vy + vh - 6, max(3, b - a), 4), QColor(T.ACCENT))
                if self.tl.overlap[i]:
                    w = self.tl.overlap[i] * self.scale
                    p.setBrush(QColor(255, 255, 255, 70))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawPolygon(QPolygonF([QPointF(x0, vy + vh), QPointF(x0 + w, vy), QPointF(x0 + w, vy + vh)]))
                self._wave(p, QRectF(x0, ay, max(2, x1 - x0 - 1), ah), s, W)
            fm = p.fontMetrics()
            for c in self.caps:
                x0, x1 = self.x(c.start), self.x(c.end)
                if x1 < HEAD or x0 > W:
                    continue
                r = QRectF(x0, cy + 3, max(3, x1 - x0 - 1), ch - 6)
                sel = c.id == self.sel_cap
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(T.ACCENT if sel else T.CAPTION))
                p.drawRoundedRect(r, 3, 3)
                if r.width() > 26:
                    p.setPen(QColor(T.ON_ACCENT if sel else "#FFFFFF"))
                    p.drawText(r.adjusted(5, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter,
                               fm.elidedText(c.text, Qt.TextElideMode.ElideRight, int(r.width() - 9)))
            self._ghost(p, vy, vh, cy, ch)
            x = self.x(self.pos)
            p.setPen(QPen(QColor(T.TEXT), 1.5))
            p.drawLine(QPointF(x, 12), QPointF(x, cy + ch))
            p.setBrush(QColor(T.TEXT))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(QPolygonF([QPointF(x - 6, 4), QPointF(x + 6, 4), QPointF(x + 6, 11), QPointF(x, 18), QPointF(x - 6, 11)]))
            p.setClipping(False)
        p.fillRect(QRectF(0, 0, HEAD, H), QColor(T.PANEL))
        p.setPen(QColor(T.DIM))
        for (y, h), name in zip(self._rows(), ("Vídeo", "Áudio", "Legenda")):
            p.drawText(QRectF(10, y, HEAD - 12, h), Qt.AlignmentFlag.AlignVCenter, name)

    def _ruler(self, p, W):
        step = next((s for s in (100, 200, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000, 120000, 300000, 600000, 1800000)
                     if s * self.scale >= 74), 3600000)
        t = max(0, self.ms(HEAD) // step * step)
        while (x := self.x(t)) < W:
            p.setPen(QColor(T.LINE))
            p.drawLine(QPointF(x, 16), QPointF(x, RULER))
            for k in range(1, 5):
                xx = self.x(t + step * k / 5)
                p.drawLine(QPointF(xx, 20), QPointF(xx, RULER))
            p.setPen(QColor(T.DIM))
            p.drawText(QPointF(x + 4, 14), fmt(t, step < 1000))
            t += step

    def _thumbs(self, p, r: QRectF, s):
        p.fillRect(r, QColor(T.VIDEO).darker(180))
        every, tw, th, n = self.thumb_info
        if not self.thumbs or not every:
            return
        k = r.height() / th
        w = tw * k
        x = r.left()
        left, right = HEAD - w, self.viewport().width()
        if x < left:
            x += (left - x) // w * w
        while x < min(r.right(), right):
            src = s.src_in + (x - r.left()) / self.scale
            i = min(n - 1, max(0, int(src / every)))
            vis = min(w, r.right() - x)
            p.drawPixmap(QRectF(x, r.top(), vis, r.height()), self.thumbs, QRectF(i % 20 * tw, i // 20 * th, vis / k, th))
            x += w

    def _wave(self, p, r: QRectF, s, W):
        p.fillRect(r, QColor(T.AUDIO).darker(260))
        if self.peaks.size == 0:
            return
        x0, x1 = int(max(HEAD, r.left())), int(min(W, r.right()))
        if x1 <= x0:
            return
        xs = np.arange(x0, x1, 2)
        a = ((s.src_in + (xs - r.left()) / self.scale) / 25).astype(int)
        b = np.maximum(a + 1, ((s.src_in + (xs + 2 - r.left()) / self.scale) / 25).astype(int))
        m = r.center().y()
        p.setPen(QPen(QColor(T.AUDIO).lighter(125), 1.4))
        n = self.peaks.size
        for x, i, j in zip(xs, a, b):
            if i < n:
                v = float(self.peaks[i:j].max()) ** 0.6 * r.height() * 0.46
                p.drawLine(QPointF(x, m - max(.5, v)), QPointF(x, m + max(.5, v)))

    def _ghost(self, p, vy, vh, cy, ch):
        if not self.drag or self.drag["kind"] not in ("in", "out", "cap", "cap_in", "cap_out"):
            return
        d = self.drag
        p.setPen(QPen(QColor(T.ACCENT_HI), 2))
        if d["kind"] in ("in", "out"):
            x = d["x"]
            p.drawLine(QPointF(x, vy - 2), QPointF(x, vy + vh + AUDIO + GAP))
            p.drawText(QPointF(x + 6, vy + 14), f"{(d['x'] - d['x0']) / self.scale / 1000:+.2f} s")
        elif "a" in d:
            p.setBrush(QColor(255, 255, 255, 50))
            p.drawRoundedRect(QRectF(self.x(d["a"]), cy + 2, (d["b"] - d["a"]) * self.scale, ch - 4), 3, 3)

    # ---- mouse e teclado ----
    def _hit(self, pos):
        (vy, vh), (ay, ah), (cy, ch) = self._rows()
        x, y = pos.x(), pos.y()
        if not self.plan or x < HEAD:
            return None, None
        if y < vy:
            return "ruler", None
        if cy <= y <= cy + ch:
            for c in self.caps:
                a, b = self.x(c.start), self.x(c.end)
                if a - 3 <= x <= b + 3:
                    e = min(EDGE, (b - a) / 4)
                    return ("cap_in" if x < a + e else "cap_out" if x > b - e else "cap"), c
            return "empty", None
        if vy <= y <= ay + ah:
            hits = [(i, s) for i, s in enumerate(self.plan.segments) if self.x(self.tl.start[i]) - EDGE <= x <= self.x(self.tl.seg_end(i)) + EDGE]
            hits.sort(key=lambda h: h[1].id != self.sel_seg)      # nas emendas, a seleção tem prioridade
            for i, s in hits:
                a, b = self.x(self.tl.start[i]), self.x(self.tl.seg_end(i))
                if s.id == self.sel_seg or len(hits) == 1:
                    if abs(x - a) <= EDGE:
                        return "in", s
                    if abs(x - b) <= EDGE:
                        return "out", s
                if a <= x <= b:
                    return "seg", s
        return "empty", None

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        kind, obj = self._hit(e.position())
        x = e.position().x()
        if kind is None:
            return
        if kind in ("ruler", "empty", "seg") or self.readonly:
            self.seek.emit(max(0, min(self.tl.duration, self.ms(x))))
            self.drag = {"kind": "seek"}
            if kind == "seg":
                self.segment_selected.emit(obj.id)
            elif kind == "empty":
                self.segment_selected.emit("")
        elif kind in ("in", "out"):
            self.segment_selected.emit(obj.id)
            self.drag = {"kind": kind, "obj": obj, "x0": x, "x": x}
        else:
            self.caption_selected.emit(obj.id)
            self.drag = {"kind": kind, "obj": obj, "x0": x, "x": x}

    def mouseMoveEvent(self, e):
        x = e.position().x()
        d = self.drag
        if not d:
            kind, _ = self._hit(e.position())
            edge = kind in ("in", "out", "cap_in", "cap_out") and not self.readonly
            self.viewport().setCursor(Qt.CursorShape.SizeHorCursor if edge else Qt.CursorShape.ArrowCursor)
            return
        if d["kind"] == "seek":
            self.seek.emit(max(0, min(self.tl.duration, self.ms(x))))
            return
        d["x"] = x
        if d["kind"].startswith("cap") and abs(x - d["x0"]) > 2:
            c, dt = d["obj"], int((x - d["x0"]) / self.scale)
            a, b = c.start, c.end
            if d["kind"] == "cap":
                dt = max(-a, min(self.tl.duration - b, dt))
                a, b = a + dt, b + dt
            elif d["kind"] == "cap_in":
                a = max(0, min(b - 150, a + dt))
            else:
                b = min(self.tl.duration, max(a + 150, b + dt))
            d["a"], d["b"] = a, b
        self.viewport().update()

    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        if d and d["kind"] in ("in", "out") and abs(d["x"] - d["x0"]) > 2:
            dt, s = int((d["x"] - d["x0"]) / self.scale), d["obj"]
            self.trim.emit(s.id, s.src_in + (dt if d["kind"] == "in" else 0), s.src_out + (dt if d["kind"] == "out" else 0))
        elif d and "a" in d:
            self.caption_moved.emit(d["obj"].id, d["a"], d["b"])
        self.viewport().update()

    def wheelEvent(self, e):
        dy = e.angleDelta().y() or e.angleDelta().x()
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_zoom(self.zoom() + dy / 1200, e.position().x())
            self.zoom_changed.emit(self.zoom())
        else:
            b = self.horizontalScrollBar()
            b.setValue(b.value() - dy)
