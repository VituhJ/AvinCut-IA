"""Prévia ao vivo: toca o EditPlan com o mesmo FrameStream e AudioMixer da exportação."""
import logging
import threading
import time

import numpy as np
from PySide6.QtCore import QEventLoop, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..domain.edit_plan import SAMPLE_RATE, EditPlan, Timeline
from ..domain.media import MediaInfo
from ..services import media_prepare
from ..services.audio_processing import AudioMixer, db, soft_limit
from ..services.preview_engine import FrameStream
from .theme import theme as T

log = logging.getLogger("autocut.player")


def preview_size(plan: EditPlan) -> tuple[int, int]:
    e = plan.export
    k = min(1.0, (960 * 540 / (e.width * e.height)) ** 0.5)
    return max(16, round(e.width * k / 2) * 2), max(16, round(e.height * k / 2) * 2)


class PlaybackEngine(QThread):
    frame = Signal(QImage, int)            # imagem e posição em ms
    playing_changed = Signal(bool)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cv = threading.Condition()
        self._plan: EditPlan | None = None
        self._media: MediaInfo | None = None
        self._gain = 1.0
        self._gen = 0
        self._seek: int | None = None
        self._play = False
        self._quit = False
        self.volume = 1.0

    # ---- chamados pela interface ----
    def load(self, plan: EditPlan | None, media: MediaInfo | None, gain_db: float, pos_ms: int):
        with self._cv:
            self._plan, self._media = plan.clone() if plan else None, media
            self._gain = db(gain_db)
            self._gen += 1
            self._seek = pos_ms
            self._cv.notify()

    def seek(self, ms: int):
        with self._cv:
            self._seek = max(0, ms)
            self._cv.notify()

    def set_playing(self, on: bool):
        with self._cv:
            self._play = on and self._plan is not None
            self._cv.notify()

    @property
    def playing(self) -> bool:
        return self._play

    def stop(self):
        with self._cv:
            self._quit = True
            self._cv.notify()
        self.wait(4000)

    # ---- thread ----
    def run(self):
        gen, stream, mixer, sink, io = -1, None, None, None, None
        plan = media = tl = None
        proxy, cur, written, base = False, 0, 0, 0
        was = False
        loop = QEventLoop()

        def drop_stream():
            nonlocal stream
            if stream:
                stream.close()
                stream = None

        def stop_audio():
            nonlocal sink, io
            if sink:
                sink.reset()
                sink = io = None
        while True:
            with self._cv:
                if not (self._quit or self._play or self._seek is not None or self._gen != gen):
                    self._cv.wait()
                if self._quit:
                    break
                seek, self._seek = self._seek, None
                changed = self._gen != gen
                if changed:
                    gen, plan, media, gain = self._gen, self._plan, self._media, self._gain
                play = self._play
            try:
                if changed:
                    drop_stream()
                    stop_audio()
                    mixer = None
                    if plan is None or not plan.segments:
                        continue
                    tl = Timeline(plan)
                    f = media_prepare.files(media)
                    proxy = f["proxy"].exists()
                    if media_prepare.ready(media):
                        p2 = plan
                        if plan.audio.denoise and not f["a48"].with_name("audio48_nr.wav").exists():
                            p2 = plan.clone()
                            p2.audio.denoise = False
                        mixer = AudioMixer(p2, media)
                if plan is None or not plan.segments:
                    with self._cv:
                        self._play = False
                    continue
                if seek is not None:
                    cur = min(max(0, tl.frame(seek)), max(0, tl.frames - 1))
                    drop_stream()
                    stop_audio()
                if play and not was and cur >= tl.frames - 2:
                    cur = 0
                    drop_stream()
                if play != was:
                    was = play
                    self.playing_changed.emit(play)
                    if not play:
                        stop_audio()
                        drop_stream()
                if stream is None:
                    stream = FrameStream(plan, media, preview_size(plan), cur, proxy, lenient=True, ahead=play)
                    img = stream.next()
                    if img is not None:
                        self._show(img, tl.ms(cur))
                    if not play:
                        continue
                if not play:
                    continue
                if sink is None:
                    sink, io = self._open_sink()
                    base, written, t0 = cur, 0, time.perf_counter()
                    a0 = round(base * SAMPLE_RATE / tl.fps)
                # áudio adiantado o suficiente para não falhar; o relógio é o próprio dispositivo
                if io is not None:
                    n = min(sink.bytesFree() // 4, SAMPLE_RATE // 5)
                    if n > 480:
                        x = mixer.read(a0 + written, n) if mixer else np.zeros((n, 2), np.float32)
                        if len(x) < n:
                            x = np.vstack([x, np.zeros((n - len(x), 2), np.float32)])
                        x = soft_limit(x * gain) * self.volume
                        io.write((x * 32767).astype(np.int16).tobytes())
                        written += n
                    clock = max(0, written - (sink.bufferSize() - sink.bytesFree()) // 4) / SAMPLE_RATE
                else:
                    clock = time.perf_counter() - t0
                loop.processEvents()
                want = base + int(clock * float(tl.fps))
                if want >= tl.frames:
                    cur = tl.frames - 1
                    with self._cv:
                        self._play = False
                    continue
                if want > cur:
                    while stream.f < want:
                        stream.skip()
                    img = stream.next()
                    cur = want
                    if img is not None:
                        self._show(img, tl.ms(cur))
                else:
                    time.sleep(0.003)
            except Exception as e:  # noqa: BLE001 - a prévia nunca derruba o aplicativo
                log.exception("prévia")
                drop_stream()
                stop_audio()
                with self._cv:
                    self._play = False
                was = False
                self.playing_changed.emit(False)
                self.failed.emit(getattr(e, "message", "A prévia não pôde ser exibida neste ponto."))
        drop_stream()
        stop_audio()

    def _open_sink(self):
        dev = QMediaDevices.defaultAudioOutput()
        if dev.isNull():
            return None, None
        fmt = QAudioFormat()
        fmt.setSampleRate(SAMPLE_RATE)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        sink = QAudioSink(dev, fmt)
        sink.setBufferSize(SAMPLE_RATE * 4 // 5)
        io = sink.start()
        if io is None or sink.error().value != 0:
            log.warning("áudio indisponível: %s", sink.error())
            return None, None
        return sink, io

    def _show(self, img: np.ndarray, ms: int):
        h, w = img.shape[:2]
        self.frame.emit(QImage(img.data, w, h, w * 3, QImage.Format.Format_BGR888).copy(), ms)


class PlayerView(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.img: QImage | None = None
        self.message = ""
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Prévia do vídeo")

    def sizeHint(self):
        return QSize(800, 450)

    def set_frame(self, img: QImage | None):
        self.img = img
        self.update()

    def set_message(self, m: str):
        self.message = m
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0C0D0F"))
        if self.img:
            k = min(self.width() / self.img.width(), self.height() / self.img.height())
            w, h = self.img.width() * k, self.img.height() * k
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), self.img)
        if self.message:
            r = QRectF(self.rect()).adjusted(24, 24, -24, -24)
            p.setPen(QPen(QColor(T.DIM)))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
