"""Leitura de WAV/RF64 PCM16 por memória mapeada (sem carregar o arquivo inteiro)."""
import struct
from pathlib import Path

import numpy as np


def open_pcm16(path: Path) -> tuple[np.ndarray, int]:
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:4] not in (b"RIFF", b"RF64") or head[8:12] != b"WAVE":
            raise ValueError("WAV inválido")
        ch = rate = 0
        big = None
        while True:
            h = f.read(8)
            if len(h) < 8:
                raise ValueError("WAV sem dados")
            cid, n = h[:4], struct.unpack("<I", h[4:])[0]
            if cid == b"ds64":
                big = struct.unpack("<QQ", f.read(16))[1]
                f.seek(n - 16, 1)
            elif cid == b"fmt ":
                _, ch, rate = struct.unpack("<HHI", f.read(8))
                f.seek(n - 8 + (n & 1), 1)
            elif cid == b"data":
                off = f.tell()
                if n == 0xFFFFFFFF and big:
                    n = big
                n = min(n, size - off)
                break
            else:
                f.seek(n + (n & 1), 1)
    frames = n // (2 * ch)
    if frames == 0:
        return np.zeros((0, ch), np.int16), rate
    return np.memmap(path, np.int16, "r", off, (frames, ch)), rate
