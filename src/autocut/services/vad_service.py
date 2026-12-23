"""Atividade de fala (Silero VAD) e envelope de energia."""
from pathlib import Path

import numpy as np

from ..infrastructure.process_runner import CancelToken
from .wav import open_pcm16

HOP_MS = 50


def merge(iv: list[list[int]], gap: int = 0) -> list[list[int]]:
    out: list[list[int]] = []
    for a, b in sorted(iv):
        if out and a - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def detect_speech(a16: Path, cancel: CancelToken | None = None, progress=None) -> list[list[int]]:
    from .avstub import install
    install()
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    pcm, rate = open_pcm16(a16)
    opts = VadOptions(threshold=0.5, min_speech_duration_ms=120, min_silence_duration_ms=160, speech_pad_ms=30)
    block = 600 * rate
    out: list[list[int]] = []
    for off in range(0, len(pcm), block):
        if cancel:
            cancel.check()
        x = np.asarray(pcm[off:off + block, 0], np.float32) / 32768
        if len(x) >= 1024:
            for t in get_speech_timestamps(x, opts):
                out.append([round((off + t["start"]) * 1000 / rate), round((off + t["end"]) * 1000 / rate)])
        if progress:
            progress(min(1.0, (off + block) / len(pcm)))
    return merge(out, 60)


def energy_db(a16: Path) -> list[float]:
    """RMS em dBFS a cada 50 ms."""
    pcm, rate = open_pcm16(a16)
    hop = rate * HOP_MS // 1000
    out: list[float] = []
    for off in range(0, len(pcm), hop * 12000):
        x = np.asarray(pcm[off:off + hop * 12000, 0], np.float32) / 32768
        n = len(x) // hop
        if n:
            rms = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1))
            out += np.round(20 * np.log10(np.maximum(rms, 1e-5)), 1).tolist()
    return out


def peaks(a48: Path, per_second: int = 40) -> np.ndarray:
    """Forma de onda reduzida (0..1) para a timeline."""
    pcm, rate = open_pcm16(a48)
    hop = rate // per_second
    out = []
    for off in range(0, len(pcm), hop * 4000):
        x = np.abs(np.asarray(pcm[off:off + hop * 4000], np.float32)).max(axis=1) / 32768
        n = len(x) // hop
        if n:
            out.append(x[:n * hop].reshape(n, hop).max(axis=1))
    return np.concatenate(out) if out else np.zeros(0, np.float32)
