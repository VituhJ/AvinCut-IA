"""Mixagem de voz e trilha por acesso aleatório: a prévia e a exportação leem do mesmo mixer."""
import bisect
import hashlib
import re
from pathlib import Path

import numpy as np

from ..domain.edit_plan import SAMPLE_RATE, EditPlan, Timeline
from ..domain.media import MediaInfo
from ..errors import AutocutError
from ..infrastructure import paths
from ..infrastructure.process_runner import CancelToken
from . import media_prepare
from .ffmpeg_service import run_ffmpeg
from .wav import open_pcm16

EDGE = 288            # 6 ms: evita estalo em cortes secos
CEILING = 0.84        # -1,5 dBFS


def db(x: float) -> float:
    return 10 ** (x / 20)


def decode_music(path: str, cancel: CancelToken | None = None) -> Path:
    p = Path(path)
    if not p.is_file():
        raise AutocutError(f"A trilha “{p.name}” não foi encontrada.")
    st = p.stat()
    key = hashlib.sha256(f"{p.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:20]
    out = paths.tmp_dir() / f"music_{key}.wav"
    if not out.exists():
        tmp = out.with_name("tmp_" + out.name)
        try:
            run_ffmpeg(["-i", str(p), "-map", "0:a:0", "-ac", "2", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le",
                        "-rf64", "auto", str(tmp)], cancel, message=f"A trilha “{p.name}” não pôde ser lida.")
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
    return out


def measure(args: list[str], cancel: CancelToken | None = None) -> tuple[float, float]:
    """(LUFS integrado, pico real em dBTP) medidos pelo filtro ebur128."""
    err = run_ffmpeg([*args, "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"], cancel, loglevel="info",
                     message="A medição de volume falhou.")
    i = re.findall(r"\bI:\s+(-?[\d.]+|-inf) LUFS", err)
    pk = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", err)
    return float(i[-1]) if i else -70.0, float(pk[-1]) if pk else -70.0


class AudioMixer:
    def __init__(self, plan: EditPlan, media: MediaInfo, cancel: CancelToken | None = None):
        self.plan, self.tl = plan, Timeline(plan)
        a = plan.audio
        self.src = None
        if media.has_audio:
            f = media_prepare.denoised_audio(media, cancel) if a.denoise else media_prepare.files(media)["a48"]
            self.src = open_pcm16(f)[0]
        self.music = open_pcm16(decode_music(a.music_path, cancel))[0] if a.music_path else None
        if self.music is not None and len(self.music) < SAMPLE_RATE // 10:
            self.music = None
        self.length = self.tl.sample(self.tl.duration)
        tl = self.tl
        segs = plan.segments
        self.ranges = [(tl.sample(tl.start[i]), tl.sample(tl.seg_end(i))) for i in range(len(segs))]
        self.starts = [r[0] for r in self.ranges]
        self.fades = []
        for i, s in enumerate(segs):
            def edge(j, k):                       # emenda contínua na fonte não precisa de fade
                return 0 if 0 <= j and k < len(segs) and segs[j].src_out == segs[k].src_in else EDGE
            fin = self.ranges[i - 1][1] - self.ranges[i][0] if i and tl.overlap[i] else edge(i - 1, i)
            fout = self.ranges[i][1] - self.ranges[i + 1][0] if i + 1 < len(segs) and tl.overlap[i + 1] else edge(i, i + 1)
            self.fades.append((max(0, fin), max(0, fout)))
        self.duck = self._duck_curve() if self.music is not None and self.src is not None and a.duck else None

    @property
    def silent(self) -> bool:
        return self.src is None and self.music is None

    def _duck_curve(self) -> np.ndarray:
        """Ganho da trilha a 100 Hz: abaixa um pouco antes da fala e volta devagar."""
        n = self.tl.duration // 10 + 2
        x = np.zeros(n, np.float32)
        for a, b in self.plan.speech:
            r = self.tl.map_range(a, b)
            if r:
                x[max(0, r[0] // 10 - 12):r[1] // 10 + 35] = 1
        k = np.hanning(33)
        x = np.convolve(x, k / k.sum(), "same")
        return (10 ** (self.plan.audio.duck_db * x / 20)).astype(np.float32)

    def read(self, start: int, n: int) -> np.ndarray:
        n = max(0, min(n, self.length - start))
        out = np.zeros((n, 2), np.float32)
        if n == 0:
            return out
        a = self.plan.audio
        end = start + n
        if self.src is not None:
            i = max(0, bisect.bisect_right(self.starts, start) - 2)
            while i < len(self.ranges) and self.ranges[i][0] < end:
                s0, s1 = self.ranges[i]
                x, y = max(start, s0), min(end, s1)
                if x < y:
                    seg = self.plan.segments[i]
                    off = seg.src_in * SAMPLE_RATE // 1000 + x - s0
                    chunk = np.asarray(self.src[off:off + y - x], np.float32) / 32768
                    m = len(chunk)
                    if m:
                        chunk = chunk * db(seg.gain_db + a.voice_gain_db)
                        fin, fout = self.fades[i]
                        pos = np.arange(x - s0, x - s0 + m, dtype=np.float32)
                        if fin and x - s0 < fin:
                            chunk *= np.sin(np.clip(pos / fin, 0, 1) * (np.pi / 2))[:, None]
                        if fout and y > s1 - fout:
                            chunk *= np.sin(np.clip((s1 - s0 - pos) / fout, 0, 1) * (np.pi / 2))[:, None]
                        out[x - start:x - start + m] += chunk
                i += 1
        if self.music is not None:
            idx = np.arange(start, end)
            mus = np.asarray(self.music[idx % len(self.music)], np.float32) / 32768 * db(a.music_volume_db)
            if self.duck is not None:
                mus *= np.interp(idx / 480, np.arange(self.duck.size), self.duck)[:, None].astype(np.float32)
            env = np.clip(idx / 24000, 0, 1) * np.clip((self.length - idx) / 96000, 0, 1)
            out += mus * env[:, None].astype(np.float32)
        f = self.plan.fade_edges_ms * SAMPLE_RATE // 1000
        if f and (start < f or end > self.length - f):
            idx = np.arange(start, end)
            out *= (np.clip(idx / f, 0, 1) * np.clip((self.length - idx) / f, 0, 1))[:, None].astype(np.float32)
        return out

    def write_raw(self, path: Path, cancel: CancelToken | None = None):
        with open(path, "wb") as f:
            for off in range(0, self.length, SAMPLE_RATE * 10):
                if cancel:
                    cancel.check()
                f.write(self.read(off, SAMPLE_RATE * 10).tobytes())


RAW_IN = ["-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "2"]


def master_gain(plan: EditPlan, lufs: float) -> float:
    if not plan.audio.normalize or lufs <= -60:
        return 0.0
    return max(-24.0, min(24.0, plan.audio.target_lufs - lufs))


def soft_limit(x: np.ndarray) -> np.ndarray:
    """Limitador simples da prévia; a exportação usa o alimiter do FFmpeg."""
    k = 0.7
    a = np.abs(x)
    return np.where(a > k, np.sign(x) * (k + (CEILING - k) * np.tanh((a - k) / (CEILING - k))), x)
