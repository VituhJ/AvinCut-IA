"""Fluxo de quadros do plano. A prévia lê o proxy; a exportação lê o original. O resto é idêntico."""
import logging
import queue
import subprocess
import threading
from fractions import Fraction

import cv2
import numpy as np

from ..domain.edit_plan import EditPlan, Segment, Timeline
from ..domain.media import MediaInfo
from ..errors import AutocutError
from ..infrastructure.process_runner import CancelToken, StderrTail, kill, popen
from . import media_prepare
from .compositor import Compositor
from .ffmpeg_service import BASE, ffmpeg

log = logging.getLogger("autocut.frames")


class SegmentReader:
    """Decodifica exatamente `count` quadros na taxa do projeto, em um processo próprio."""

    def __init__(self, media: MediaInfo, path: str, start_ms: Fraction, count: int, fps: Fraction,
                 size: tuple[int, int], proxy: bool, depth: int, cancel: CancelToken | None):
        self.w, self.h = size
        self.ended = False
        self.cancel = cancel
        self.last: np.ndarray | None = None
        # Sem "accurate seek": o FFmpeg entrega também os quadros anteriores ao ponto (tempo negativo) e o
        # filtro fps escolhe o que estava visível em 0. É exato também em VFR, com quadros longos retidos.
        color = "" if proxy else media_prepare.color_filter(media)
        matrix = "bt709" if proxy or media.hdr or (media.color_space in ("", "unknown") and media.height >= 720) else "auto"
        vf = (f"fps={fps.numerator}/{fps.denominator}:start_time=0" +
              f",{color}scale={self.w}:{self.h}:flags=bicubic:in_color_matrix={matrix},setsar=1")
        self.p = popen([ffmpeg(), *BASE, "-noaccurate_seek", "-ss", f"{float(start_ms) / 1000:.6f}", "-i", path, "-map", "0:V:0", "-an", "-sn", "-vf", vf,
                        "-frames:v", str(count), "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=1 << 20)
        if cancel:
            cancel.attach(self.p)
        self.err = StderrTail(self.p.stderr)
        self.q: queue.Queue = queue.Queue(depth)
        self.stop = False
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _put(self, x):
        while not self.stop:
            try:
                self.q.put(x, timeout=0.2)
                return
            except queue.Full:
                pass

    def _run(self):
        try:
            while not self.stop:
                f = np.empty((self.h, self.w, 3), np.uint8)
                if self.p.stdout.readinto(memoryview(f).cast("B")) != f.nbytes:
                    break
                self._put(f)
        except (OSError, ValueError):
            pass
        self._put(None)

    def next(self) -> np.ndarray:
        """Próximo quadro. Se a fonte terminar alguns quadros antes, repete o último."""
        f = None if self.ended else self.q.get()
        if f is None:
            self.ended = True
            if self.cancel:
                self.cancel.check()
            if self.last is None:
                raise AutocutError("Um trecho do vídeo original não pôde ser lido.", self.err.text())
            return self.last
        self.last = f
        return f

    def close(self):
        self.stop = True
        kill(self.p)
        self.t.join(2)
        try:
            self.p.stdout.close()
        except OSError:
            pass
        self.p.wait()
        if self.cancel:
            self.cancel.detach(self.p)


class FrameStream:
    def __init__(self, plan: EditPlan, media: MediaInfo, size: tuple[int, int] | None = None, start_frame: int = 0,
                 proxy: bool = False, cancel: CancelToken | None = None, lenient: bool = False,
                 ahead: bool = True):
        self.ahead = ahead
        self.plan, self.media, self.tl = plan, media, Timeline(plan)
        self.comp = Compositor(plan, media, size)
        self.proxy, self.cancel, self.lenient = proxy, cancel, lenient
        self.path = str(media_prepare.files(media)["proxy"]) if proxy else media.path
        self.max = media_prepare.proxy_size(media) if proxy else (media.width, media.height)
        self.f = max(0, start_frame)
        self.total = self.tl.frames
        self.readers: dict[int, SegmentReader] = {}
        self.ranges = [self.tl.seg_frames(i) for i in range(len(plan.segments))]
        self.cur = 0
        while self.cur < len(self.ranges) - 1 and self.ranges[self.cur][1] <= self.f:
            self.cur += 1
        self._prefetch()

    def _open(self, i: int):
        a, b = self.ranges[i]
        s: Segment = self.plan.segments[i]
        skip = max(0, self.f - a)
        n = b - a - skip
        if n > 0:
            self.readers[i] = SegmentReader(
                self.media, self.path, s.src_in + Fraction(skip * 1000) / self.tl.fps, n, self.tl.fps,
                self.comp.decode_size(s, *self.max), self.proxy, 24 if self.proxy else 12, self.cancel)

    def _prefetch(self):
        horizon = self.f + round(self.tl.fps * 2)
        for i in range(self.cur, min(self.cur + (4 if self.ahead else 2), len(self.ranges))):
            if not self.ahead and i > self.cur and self.ranges[i][0] > self.f:
                break                        # busca com a prévia parada: só o necessário
            if i not in self.readers and (i <= self.cur + 1 or self.ranges[i][0] < horizon):
                self._open(i)

    def _layer(self, i: int) -> np.ndarray:
        s = self.plan.segments[i]
        try:
            raw = self.readers[i].next()
        except AutocutError:
            if not self.lenient:
                raise
            raw = np.zeros((8, 8, 3), np.uint8)
        k = self.f - self.ranges[i][0]
        return self.comp.render(s, s.src_in + float(k * 1000 / self.tl.fps), raw)

    def next(self) -> np.ndarray | None:
        if self.f >= self.total:
            return None
        while self.cur < len(self.ranges) - 1 and self.ranges[self.cur][1] <= self.f:
            r = self.readers.pop(self.cur, None)
            if r:
                r.close()
            self.cur += 1
        self._prefetch()
        i = self.cur
        a, b = self.ranges[i]
        if i + 1 < len(self.ranges) and self.f >= self.ranges[i + 1][0]:
            n0 = self.ranges[i + 1][0]
            u = (self.f - n0 + 1) / (b - n0 + 1)
            old, new = self._layer(i), self._layer(i + 1)
            if self.plan.segments[i + 1].transition == "dip":
                img = cv2.convertScaleAbs(old, alpha=1 - 2 * u) if u < 0.5 else cv2.convertScaleAbs(new, alpha=2 * u - 1)
            else:
                img = cv2.addWeighted(old, 1 - u, new, u, 0)
        else:
            img = self._layer(i)
        img = self.comp.finish(img, float(self.f * 1000 / self.tl.fps), self.tl.duration)
        self.f += 1
        return img

    def skip(self):
        """Descarta um quadro sem compor (prévia atrasada)."""
        if self.f >= self.total:
            return
        for i in (self.cur, self.cur + 1):
            if i < len(self.ranges) and self.ranges[i][0] <= self.f < self.ranges[i][1] and i in self.readers:
                try:
                    self.readers[i].next()
                except AutocutError:
                    pass
        self.f += 1

    def close(self):
        for r in self.readers.values():
            r.stop = True
            kill(r.p)
        for r in self.readers.values():
            r.close()
        self.readers.clear()


def identity_plan(media: MediaInfo) -> EditPlan:
    """Plano neutro para tocar o original no mesmo player."""
    from ..domain.edit_plan import AudioSettings, CaptionStyle, Export
    w, h = max(16, media.width // 2 * 2), max(16, media.height // 2 * 2)
    k = min(1.0, 4096 / max(w, h))
    return EditPlan(media.identity, "Original", segments=[Segment(0, media.duration_ms)],
                    caption_style=CaptionStyle(enabled=False), audio=AudioSettings(normalize=False),
                    export=Export(int(w * k) // 2 * 2, int(h * k) // 2 * 2, media.fps_num, media.fps_den))
