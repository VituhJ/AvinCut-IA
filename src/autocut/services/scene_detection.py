"""Análise visual em fluxo sobre o proxy: cortes de cena, movimento, rostos e miniaturas."""
import subprocess
from pathlib import Path

import cv2
import numpy as np

from ..domain.media import MediaInfo
from ..infrastructure import paths
from ..infrastructure.process_runner import CancelToken, StderrTail, kill, popen
from .ffmpeg_service import BASE, ffmpeg

HOP_MS = 100

SAMPLE = {"economico": 2, "equilibrado": 4, "rapido": 4}


class FaceDetector:
    def __init__(self, w: int, h: int):
        model = np.fromfile(paths.face_model_path(), np.uint8)   # bytes: independe de acentos no caminho
        self.det = cv2.FaceDetectorYN.create("onnx", model, np.zeros(0, np.uint8), (w, h), 0.72, 0.3, 50)
        self.w, self.h = w, h

    def __call__(self, bgr) -> list[list[float]]:
        _, f = self.det.detect(bgr)
        if f is None:
            return []
        return [[round(float((r[0] + r[2] / 2) / self.w), 4), round(float((r[1] + r[3] / 2) / self.h), 4),
                 round(float(r[2] / self.w), 4), round(float(r[3] / self.h), 4), round(float(r[14]), 2)]
                for r in f if r[2] > 0]


def analyze(m: MediaInfo, proxy: Path, thumbs: Path, performance: str, cancel: CancelToken | None = None,
            progress=None) -> dict:
    s = min(1.0, 480 / max(m.width, m.height))
    w, h = max(2, round(m.width * s / 2) * 2), max(2, round(m.height * s / 2) * 2)
    notes: list[str] = []
    try:
        faces_of = FaceDetector(w, h)
    except Exception as e:  # noqa: BLE001
        faces_of = None
        notes.append("Detecção de rostos indisponível; o enquadramento usou o modo alternativo.")
        import logging
        logging.getLogger("autocut").warning("yunet: %r", e)
    fps = float(m.fps)
    face_step = max(1, round(fps / SAMPLE.get(performance, 4)))
    total = max(1, round(m.duration_ms * fps / 1000))
    thumb_every = max(1.0, m.duration_ms / 1000 / 400)
    tw, th = max(2, round(54 * m.width / m.height)), 54
    p = popen([ffmpeg(), *BASE, "-i", str(proxy), "-vf", f"scale={w}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt",
               "bgr24", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=w * h * 3 * 4)
    if cancel:
        cancel.attach(p)
    tail = StderrTail(p.stderr)
    buf = np.empty((h, w, 3), np.uint8)
    diffs, motion, faces, strip = [], [], [], []
    prev_hsv = prev_gray = None
    small = (max(16, w // 4), max(16, h // 4))
    n = 0
    try:
        while p.stdout.readinto(memoryview(buf).cast("B")) == buf.nbytes:
            sm = cv2.resize(buf, small, interpolation=cv2.INTER_AREA)
            hsv = cv2.cvtColor(sm, cv2.COLOR_BGR2HSV).astype(np.int16)
            gray = cv2.GaussianBlur(cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY), (3, 3), 0)
            if prev_hsv is None:
                diffs.append(0.0)
                motion.append(0.0)
            else:
                d = np.abs(hsv - prev_hsv)
                d[..., 0] = np.minimum(d[..., 0], 180 - d[..., 0])
                diffs.append(float(d.mean()))
                motion.append(float(np.minimum(cv2.absdiff(gray, prev_gray), 60).mean()))
            prev_hsv, prev_gray = hsv, gray
            if n % face_step == 0 and faces_of:
                faces.append([round(n * 1000 / fps), faces_of(buf)])
            if n / fps >= len(strip) * thumb_every:
                strip.append(cv2.resize(buf, (tw, th), interpolation=cv2.INTER_AREA))
            n += 1
            if n % 60 == 0:
                if cancel:
                    cancel.check()
                if progress:
                    progress(min(1.0, n / total))
        p.wait()
    finally:
        kill(p)
        p.stdout.close()
        if cancel:
            cancel.detach(p)
    if cancel:
        cancel.check()
    if n == 0:
        raise RuntimeError("proxy sem quadros: " + tail.text())
    if strip:
        cols = 20
        while len(strip) % cols:
            strip.append(np.zeros_like(strip[0]))
        sheet = np.vstack([np.hstack(strip[i:i + cols]) for i in range(0, len(strip), cols)])
        cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tofile(thumbs)
    return {"scenes": find_cuts(np.array(diffs), fps), "motion": _bucket(motion, fps), "faces": faces,
            "thumb_every_ms": round(thumb_every * 1000), "thumb_size": [tw, th], "thumb_count": n and int(n / fps / thumb_every) + 1,
            "notes": notes}


def find_cuts(d: np.ndarray, fps: float, min_scene_ms: int = 500) -> list[int]:
    """Corte = diferença alta E muito acima da vizinhança (movimento contínuo não conta)."""
    out: list[int] = []
    r = 6
    for i in np.nonzero(d > 9.0)[0]:
        lo, hi = max(1, i - r), min(len(d), i + r + 1)
        if d[i] < d[lo:hi].max():
            continue
        around = np.concatenate([d[lo:i], d[i + 1:hi]])
        if around.size and d[i] < 3.0 * around.mean() + 4:
            continue
        t = round(int(i) * 1000 / fps)
        if not out or t - out[-1] >= min_scene_ms:
            out.append(t)
    return out


def _bucket(v: list[float], fps: float) -> list[float]:
    """Movimento médio a cada 100 ms."""
    a = np.array(v)
    idx = (np.arange(len(a)) * 1000 / fps / HOP_MS).astype(int)
    k = idx[-1] + 1
    cnt = np.maximum(1, np.bincount(idx, minlength=k))
    return np.round(np.bincount(idx, a, minlength=k) / cnt, 2).tolist()
