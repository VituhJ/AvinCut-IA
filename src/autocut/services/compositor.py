"""Composição de quadros: enquadramento, zoom, cor, transições e legendas.

É o único lugar que desenha o vídeo editado; `scale` é a única diferença entre prévia e exportação.
"""
import math
import os
import sys

import cv2
import numpy as np

from ..domain.edit_plan import Caption, EditPlan, Segment, Timeline
from ..domain.media import MediaInfo
from . import face_tracking


def ensure_qt():
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        os.environ.setdefault("QT_LOGGING_RULES", "qt.text.font.db=false")
        ensure_qt.app = QGuiApplication(sys.argv[:1])


def font_px(plan_w: int, plan_h: int, size: float) -> float:
    return (plan_w * 1.25 if plan_h > plan_w else plan_h) * size / 100


def _even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


class Compositor:
    def __init__(self, plan: EditPlan, media: MediaInfo, size: tuple[int, int] | None = None):
        self.plan, self.media = plan, media
        self.w, self.h = size or (plan.export.width, plan.export.height)
        self.src_ar = media.width / media.height
        self.out_ar = plan.export.width / plan.export.height
        self.same = abs(self.src_ar - self.out_ar) / self.out_ar < 0.02
        self.captions = CaptionPainter(plan, self.w, self.h) if plan.caption_style.enabled else None
        if plan.color:
            x = np.arange(256) / 255
            curve = x + 0.10 * (x - 0.5) * (1 - np.abs(2 * x - 1)) * 2 * x.clip(0.25, 0.75) * 2
            self.lut = np.clip(curve * 255 + 0.5, 0, 255).astype(np.uint8)
            s = 1.10
            lb, lg, lr = 0.0722 * (1 - s), 0.7152 * (1 - s), 0.2126 * (1 - s)
            self.sat = np.array([[lb + s, lg, lr], [lb, lg + s, lr], [lb, lg, lr + s]], np.float32)

    # ---- geometria ----
    def mode(self, seg: Segment) -> str:
        if self.same:
            return "full"
        if seg.reframe == "blur" or self.out_ar > self.src_ar:
            return "blur"
        return "crop"

    def _fit(self) -> tuple[int, int]:
        if self.src_ar > self.out_ar:
            return self.w, min(self.h, _even(self.w / self.src_ar))
        return min(self.w, _even(self.h * self.src_ar)), self.h

    def decode_size(self, seg: Segment, max_w: int, max_h: int) -> tuple[int, int]:
        """Resolução de leitura: a necessária para a saída, nunca acima da fonte."""
        z = max([1.0, *[z.scale for z in seg.zooms]])
        m = self.mode(seg)
        if m == "crop":
            w, h = self.h * self.src_ar, self.h
        elif m == "blur":
            w, h = self._fit()
        else:
            w, h = self.w, self.h
        k = min(z, max_w / w, max_h / h) if z > 1 else min(1.0, max_w / w, max_h / h)
        return _even(w * k), _even(h * k)

    def _zoom(self, seg: Segment, t: float) -> tuple[float, float, float]:
        for z in seg.zooms:
            if z.start <= t < z.end:
                e = max(1, min(z.ease, (z.end - z.start) // 2))
                u = min(1.0, (t - z.start) / e, (z.end - t) / e)
                u = u * u * (3 - 2 * u)
                return 1 + (z.scale - 1) * u, z.cx, z.cy
        return 1.0, 0.5, 0.5

    def view(self, seg: Segment, t: float) -> tuple[float, float, float, float]:
        """Janela (x0, y0, largura, altura) normalizada da fonte, sempre dentro do quadro."""
        zs, zx, zy = self._zoom(seg, t)
        m = self.mode(seg)
        vw = self.out_ar / self.src_ar if m == "crop" else 1.0
        if m == "crop":
            if seg.reframe == "manual":
                cx = seg.manual_cx
            elif seg.reframe == "center":
                cx = 0.5
            else:
                cx = face_tracking.cx_at(self.plan.crop_path, t)
            cx = min(1 - vw / 2, max(vw / 2, cx))
            zx = min(cx + vw / 2, max(cx - vw / 2, zx))
        else:
            cx = 0.5
        w, h = vw / zs, 1 / zs
        # O ponto de interesse fica parado na tela enquanto o zoom cresce.
        x0 = zx - (zx - (cx - vw / 2)) / zs
        y0 = zy - zy / zs
        return min(1 - w, max(0.0, x0)), min(1 - h, max(0.0, y0)), w, h

    def _warp(self, img, view, w, h):
        ih, iw = img.shape[:2]
        x0, y0, vw, vh = view
        if vw > 0.9999 and vh > 0.9999 and (iw, ih) == (w, h):
            return img.copy()
        sx, sy = vw * iw / w, vh * ih / h
        mtx = np.array([[sx, 0, x0 * iw + (sx - 1) / 2], [0, sy, y0 * ih + (sy - 1) / 2]], np.float64)
        return cv2.warpAffine(img, mtx, (w, h), flags=(cv2.INTER_CUBIC if sx < 0.8 else cv2.INTER_LINEAR) | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_REPLICATE)

    def render(self, seg: Segment, t: float, img: np.ndarray) -> np.ndarray:
        v = self.view(seg, t)
        if self.mode(seg) == "blur":
            out = self._backdrop(img)
            fw, fh = self._fit()
            fg = self._warp(img, v, fw, fh)
            x, y = (self.w - fw) // 2, (self.h - fh) // 2
            out[y:y + fh, x:x + fw] = fg
        else:
            out = self._warp(img, v, self.w, self.h)
        if self.plan.color:
            out = cv2.transform(cv2.LUT(out, self.lut), self.sat)
        return out

    def _backdrop(self, img):
        ih, iw = img.shape[:2]
        ar = self.out_ar
        cw, ch = (int(ih * ar), ih) if iw / ih > ar else (iw, int(iw / ar))
        x, y = (iw - cw) // 2, (ih - ch) // 2
        sw = 96 if ar >= 1 else 54
        sm = cv2.resize(img[y:y + ch, x:x + cw], (sw, max(2, int(sw / ar))), interpolation=cv2.INTER_AREA)
        sm = cv2.GaussianBlur(sm, (0, 0), 3.2)
        sm = cv2.convertScaleAbs(sm, alpha=0.55)
        return cv2.resize(sm, (self.w, self.h), interpolation=cv2.INTER_CUBIC)

    def finish(self, img: np.ndarray, tl_ms: float, total_ms: int) -> np.ndarray:
        f = self.plan.fade_edges_ms
        if f:
            k = min(1.0, tl_ms / f, (total_ms - tl_ms) / f)
            if k < 1:
                img = cv2.convertScaleAbs(img, alpha=max(0.0, k))
        if self.captions:
            self.captions.draw(img, tl_ms)
        return img


def _wrap(ws: list[float], space: float, width: float) -> list[tuple[list[int], float]]:
    lines, cur, cw = [], [], 0.0
    for k, tw in enumerate(ws):
        if cur and cw + space + tw > width:
            lines.append((cur, cw))
            cur, cw = [], 0.0
        cw += tw + (space if cur else 0)
        cur.append(k)
    lines.append((cur, cw))
    return lines


class CaptionPainter:
    ANIM_MS = 120

    def __init__(self, plan: EditPlan, w: int, h: int):
        ensure_qt()
        self.st, self.w, self.h = plan.caption_style, w, h
        self.items: list[Caption] = Timeline(plan).captions()
        self.starts = [c.start for c in self.items]
        self.px = max(6.0, font_px(w, h, self.st.size))
        self._cache: dict = {}
        self._layouts: dict = {}

    def _font(self, px: float):
        from PySide6.QtGui import QFont
        f = QFont()
        f.setFamilies([self.st.font, "Segoe UI", "Arial"])      # reserva segura, com acentos
        f.setPixelSize(max(6, round(px)))
        if self.st.preset in ("destaque", "gaming") and self.st.font not in ("Arial Black", "Impact"):
            f.setWeight(QFont.Weight.Black)
        return f

    def _layout(self, i: int):
        if i in self._layouts:
            return self._layouts[i]
        from PySide6.QtGui import QFontMetricsF
        c = self.items[i]
        toks = c.text.split()
        if self.st.preset in ("destaque", "gaming"):
            toks = [t.upper() for t in toks]
        px = self.px
        limit = self.w * (0.86 if self.h > self.w else 0.80)
        while True:
            fm = QFontMetricsF(self._font(px))
            ws = [fm.horizontalAdvance(t) for t in toks]
            space = fm.horizontalAdvance(" ")
            total = sum(ws) + space * (len(ws) - 1)
            lines = _wrap(ws, space, max(limit, max(ws)))
            goal = max(max(ws), total / len(lines))               # linhas equilibradas, sem palavra órfã
            while goal < limit and len(_wrap(ws, space, goal)) > len(lines):
                goal *= 1.03
            lines = min(lines, _wrap(ws, space, min(goal, max(limit, max(ws)))), key=lambda ls: (len(ls), max(w for _, w in ls)))
            if (max(ws) <= limit and len(lines) <= 3) or px < self.px * 0.45:
                break
            px *= 0.92
        r = (toks, ws, space, lines, px, fm.height(), fm.ascent())
        self._layouts[i] = r
        return r

    def _active(self, c: Caption, t: float) -> int:
        if self.st.highlight == self.st.color or len(c.words) != len(c.text.split()):
            return -1
        k = -1
        for j, w in enumerate(c.words):
            if w.start <= t:
                k = j
        return k

    def draw(self, img: np.ndarray, t: float):
        import bisect
        i = bisect.bisect_right(self.starts, t) - 1
        if i < 0 or t >= self.items[i].end:
            return
        c = self.items[i]
        step = min(4, int((t - c.start) / self.ANIM_MS * 4))
        key = (i, self._active(c, t), step)
        ov = self._cache.get(key)
        if ov is None:
            if len(self._cache) > 40:
                self._cache.clear()
            ov = self._cache[key] = self._paint(*key)
        x, y, rgb, inv = ov
        roi = img[y:y + rgb.shape[0], x:x + rgb.shape[1]]
        roi[:] = cv2.add(cv2.multiply(roi, inv, scale=1 / 255), rgb)

    def _paint(self, i: int, active: int, step: int):
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
        toks, ws, space, lines, px, lh, asc = self._layout(i)
        lh *= 0.98
        st = self.st
        pad = px * 0.9
        bw = max(lw for _, lw in lines) + 2 * pad
        bh = lh * len(lines) + 2 * pad * 0.6
        iw, ih = min(self.w, math.ceil(bw)), min(self.h, math.ceil(bh))
        qi = QImage(iw, ih, QImage.Format.Format_ARGB32_Premultiplied)
        qi.fill(0)
        p = QPainter(qi)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        k = 0.4 + 0.15 * step
        p.setOpacity(min(1.0, k))
        if st.preset in ("destaque", "gaming") and step < 4:
            s = 0.90 + 0.025 * step
            p.translate(iw / 2, ih / 2)
            p.scale(s, s)
            p.translate(-iw / 2, -ih / 2)
        if st.preset == "podcast":
            c = QColor(st.outline)
            c.setAlphaF(0.80)
            p.setBrush(c)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(pad * .35, pad * .25, iw - pad * .7, ih - pad * .5), px * .32, px * .32)
        font = self._font(px)
        y = (ih - lh * len(lines)) / 2 + asc
        stroke = px * st.outline_width
        for idx, lw in lines:
            x = (iw - lw) / 2
            for j in idx:
                path = QPainterPath()
                path.addText(QPointF(0, 0), font, toks[j])
                p.save()
                p.translate(x, y)
                if j == active and st.preset == "gaming":
                    p.translate(ws[j] / 2, -asc * .35)
                    p.scale(1.07, 1.07)
                    p.translate(-ws[j] / 2, asc * .35)
                if stroke > 0:
                    if st.preset == "minimalista":            # sombra curta para fundos claros
                        sh = QColor(st.outline)
                        sh.setAlphaF(0.45)
                        p.save()
                        p.translate(px * .03, px * .06)
                        p.strokePath(path, QPen(sh, stroke * 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                                Qt.PenJoinStyle.RoundJoin))
                        p.restore()
                    p.strokePath(path, QPen(QColor(st.outline), stroke * 2, Qt.PenStyle.SolidLine,
                                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.fillPath(path, QColor(st.highlight if j == active else st.color))
                p.restore()
                x += ws[j] + space
            y += lh
        p.end()
        a = np.frombuffer(qi.constBits(), np.uint8).reshape(ih, qi.bytesPerLine() // 4, 4)[:, :iw]
        x0 = (self.w - iw) // 2
        safe = round(self.h * 0.04)                             # área segura
        y0 = int(min(max(0, self.h - ih - safe), max(min(safe, self.h - ih), st.y * self.h - ih / 2)))
        return x0, y0, a[..., :3].copy(), cv2.merge([255 - a[..., 3]] * 3)
