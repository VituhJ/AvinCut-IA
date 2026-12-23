"""EditPlan: a única fonte de decisões de edição, usada pela prévia e pela exportação.

Todos os tempos de conteúdo (segmentos, zooms, reenquadramento, legendas) são inteiros em
milissegundos do vídeo de ORIGEM. A posição na timeline é sempre derivada por `Timeline`.
"""
from __future__ import annotations

import bisect
import json
import uuid
from dataclasses import asdict, dataclass, field, fields
from fractions import Fraction
from typing import Any

PLAN_VERSION = 1
MIN_SEGMENT_MS = 100
SAMPLE_RATE = 48000


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def _load(cls, d: dict):
    return cls(**{f.name: d[f.name] for f in fields(cls) if f.name in d})


@dataclass
class Zoom:
    start: int
    end: int
    scale: float = 1.12
    cx: float = 0.5
    cy: float = 0.45
    ease: int = 250


@dataclass
class CropKey:
    t: int
    cx: float
    cut: bool = False     # True = salto (corte de cena), sem interpolação até aqui


@dataclass
class Segment:
    src_in: int
    src_out: int
    id: str = field(default_factory=new_id)
    transition: str = "cut"       # como este segmento ENTRA: cut | crossfade | dip
    transition_ms: int = 0
    reframe: str = "auto"         # auto | center | manual | blur
    manual_cx: float = 0.5
    zooms: list[Zoom] = field(default_factory=list)
    gain_db: float = 0.0
    reason: str = ""

    @property
    def duration(self) -> int:
        return self.src_out - self.src_in


@dataclass
class Word:
    text: str
    start: int
    end: int


@dataclass
class Caption:
    text: str
    start: int
    end: int
    words: list[Word] = field(default_factory=list)  # vazio = sem precisão por palavra
    id: str = field(default_factory=new_id)


@dataclass
class CaptionStyle:
    preset: str = "minimalista"   # minimalista | destaque | gaming | podcast
    font: str = "Segoe UI"
    size: float = 5.0             # % da altura (vertical: % da largura x 1,78)
    color: str = "#FFFFFF"
    highlight: str = "#FFD23F"
    outline: str = "#000000"
    outline_width: float = 0.10   # fração do tamanho da fonte
    y: float = 0.86               # centro vertical do bloco, 0..1
    enabled: bool = True


@dataclass
class AudioSettings:
    normalize: bool = True
    target_lufs: float = -14.0
    denoise: bool = False
    voice_gain_db: float = 0.0
    music_path: str = ""
    music_volume_db: float = -20.0
    duck: bool = True
    duck_db: float = -9.0


@dataclass
class Export:
    width: int = 1920
    height: int = 1080
    fps_num: int = 30
    fps_den: int = 1
    quality: str = "media"        # baixa | media | alta


@dataclass
class EditPlan:
    media_identity: str
    name: str = "Vídeo completo"
    mode: str = "full"            # full | short
    preset: str = "padrao"
    segments: list[Segment] = field(default_factory=list)
    captions: list[Caption] = field(default_factory=list)
    caption_style: CaptionStyle = field(default_factory=CaptionStyle)
    crop_path: list[CropKey] = field(default_factory=list)
    speech: list[list[int]] = field(default_factory=list)   # para o ducking da trilha
    audio: AudioSettings = field(default_factory=AudioSettings)
    export: Export = field(default_factory=Export)
    color: bool = False
    fade_edges_ms: int = 0
    info: dict[str, Any] = field(default_factory=dict)      # score, razões, contagens
    id: str = field(default_factory=new_id)
    version: int = PLAN_VERSION

    def to_dict(self) -> dict:
        return asdict(self)

    def dumps(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: dict) -> "EditPlan":
        if int(d.get("version", 0)) != PLAN_VERSION:
            raise ValueError(f"Versão de plano não suportada: {d.get('version')}")
        p = _load(cls, d)
        p.segments = [_load(Segment, s) for s in d.get("segments", [])]
        for s in p.segments:
            s.zooms = [_load(Zoom, z) for z in s.zooms]
        p.captions = [_load(Caption, c) for c in d.get("captions", [])]
        for c in p.captions:
            c.words = [_load(Word, w) for w in c.words]
        p.crop_path = [_load(CropKey, k) for k in d.get("crop_path", [])]
        p.caption_style = _load(CaptionStyle, d.get("caption_style", {}))
        p.audio = _load(AudioSettings, d.get("audio", {}))
        p.export = _load(Export, d.get("export", {}))
        p.validate()
        return p

    @classmethod
    def loads(cls, s: str) -> "EditPlan":
        return cls.from_dict(json.loads(s))

    def clone(self) -> "EditPlan":
        return EditPlan.from_dict(json.loads(self.dumps()))

    def validate(self):
        e = self.export
        if not (16 <= e.width <= 4096 and 16 <= e.height <= 4096) or e.width % 2 or e.height % 2:
            raise ValueError("Resolução de saída inválida")
        if not (0 < e.fps_num / e.fps_den <= 120):
            raise ValueError("FPS de saída inválido")
        if len(self.segments) > 20000 or len(self.captions) > 50000:
            raise ValueError("Plano grande demais")
        for s in self.segments:
            if not (isinstance(s.src_in, int) and isinstance(s.src_out, int)
                    and 0 <= s.src_in < s.src_out):
                raise ValueError("Segmento com tempos inválidos")


class Timeline:
    """Mapa entre o tempo da fonte e o da timeline.

    Fronteiras de quadro/amostra saem do tempo acumulado em ms: o arredondamento de um
    segmento nunca é somado ao do próximo.
    """

    def __init__(self, plan: EditPlan):
        self.plan = plan
        self.fps = Fraction(plan.export.fps_num, plan.export.fps_den)
        self.start: list[int] = []
        self.overlap: list[int] = []
        end = 0
        prev = None
        prev_overlap = 0
        for s in plan.segments:
            ov = 0
            if prev is not None and s.transition != "cut":
                ov = max(0, min(s.transition_ms, s.duration // 2, prev.duration - prev_overlap - 1,
                                prev.duration // 2))
            self.start.append(end - ov)
            self.overlap.append(ov)
            end = end - ov + s.duration
            prev, prev_overlap = s, ov
        self.duration = end
        self.frames = self.frame(end)

    def frame(self, ms: int) -> int:
        return round(ms * self.fps / 1000)

    def ms(self, frame: int) -> int:
        return round(frame * 1000 / self.fps)

    def sample(self, ms: int) -> int:
        """Amostra alinhada ao quadro correspondente, para A/V nunca se separarem."""
        return round(self.frame(ms) * SAMPLE_RATE / self.fps)

    def seg_end(self, i: int) -> int:
        return self.start[i] + self.plan.segments[i].duration

    def seg_frames(self, i: int) -> tuple[int, int]:
        return self.frame(self.start[i]), self.frame(self.seg_end(i))

    def index_at(self, tl_ms: int) -> int:
        """Segmento visível em tl_ms (o que entra, durante uma transição)."""
        if not self.start:
            return -1
        return max(0, bisect.bisect_right(self.start, max(0, tl_ms)) - 1)

    def to_source(self, tl_ms: int) -> int:
        i = self.index_at(tl_ms)
        if i < 0:
            return 0
        s = self.plan.segments[i]
        return min(s.src_out, s.src_in + max(0, tl_ms - self.start[i]))

    def to_timeline(self, src_ms: int) -> int | None:
        for i, s in enumerate(self.plan.segments):
            if s.src_in <= src_ms < s.src_out:
                return self.start[i] + src_ms - s.src_in
        return None

    def map_range(self, a: int, b: int) -> tuple[int, int] | None:
        """Intervalo da fonte → timeline. Partes removidas somem; None se nada restou."""
        lo = hi = None
        for i, s in enumerate(self.plan.segments):
            x, y = max(a, s.src_in), min(b, s.src_out)
            if x < y:
                ta, tb = self.start[i] + x - s.src_in, self.start[i] + y - s.src_in
                if lo is not None and ta - hi > 400:
                    break   # segmentos reordenados/distantes: fica com o primeiro bloco
                lo = ta if lo is None else min(lo, ta)
                hi = tb if hi is None else max(hi, tb)
        return None if lo is None else (lo, hi)

    def captions(self) -> list[Caption]:
        """Legendas em tempo de timeline, ordenadas e sem sobreposição."""
        out = []
        for c in self.plan.captions:
            r = self.map_range(c.start, c.end)
            if not r or r[1] - r[0] < 80 or not c.text.strip():
                continue
            words = []
            for w in c.words:
                wr = self.map_range(w.start, max(w.end, w.start + 1))
                if wr:
                    words.append(Word(w.text, *wr))
            # Palavras removidas pelo corte também saem do texto (se ele não foi reescrito).
            text = c.text
            if c.words and len(words) < len(c.words) and text.split() == [w.text for w in c.words]:
                if not words:
                    continue
                text = " ".join(w.text for w in words)
            elif len(words) < len(c.words):
                words = []
            out.append(Caption(text, r[0], r[1], words, c.id))
        out.sort(key=lambda c: c.start)
        for a, b in zip(out, out[1:]):
            a.end = min(a.end, b.start)
        return [c for c in out if c.end > c.start]


# ---------- operações manuais (todas alteram o próprio plano) ----------

def split_segment(plan: EditPlan, tl_ms: int) -> bool:
    tl = Timeline(plan)
    i = tl.index_at(tl_ms)
    if i < 0:
        return False
    s = plan.segments[i]
    cut = tl.to_source(tl_ms)
    if cut - s.src_in < MIN_SEGMENT_MS or s.src_out - cut < MIN_SEGMENT_MS:
        return False
    right = Segment(cut, s.src_out, reframe=s.reframe, manual_cx=s.manual_cx, gain_db=s.gain_db,
                    reason="Corte manual", zooms=[z for z in s.zooms if z.start >= cut])
    s.zooms = [z for z in s.zooms if z.start < cut]
    for z in s.zooms:
        z.end = min(z.end, cut)
    s.src_out = cut
    plan.segments.insert(i + 1, right)
    return True


def remove_segment(plan: EditPlan, seg_id: str) -> bool:
    if len(plan.segments) <= 1:
        return False
    n = len(plan.segments)
    plan.segments = [s for s in plan.segments if s.id != seg_id]
    return len(plan.segments) < n


def merge_with_next(plan: EditPlan, seg_id: str) -> bool:
    """Remove o corte depois do segmento, devolvendo o trecho que havia sido retirado."""
    for i, s in enumerate(plan.segments[:-1]):
        if s.id == seg_id:
            n = plan.segments[i + 1]
            if n.src_in < s.src_out:
                return False
            s.src_out = n.src_out
            s.zooms += n.zooms
            del plan.segments[i + 1]
            return True
    return False


def trim_segment(plan: EditPlan, seg_id: str, src_in: int, src_out: int, media_ms: int) -> bool:
    for i, s in enumerate(plan.segments):
        if s.id == seg_id:
            lo = max([p.src_out for p in plan.segments[:i] if p.src_out <= s.src_in], default=0)
            hi = min([p.src_in for p in plan.segments[i + 1:] if p.src_in >= s.src_out], default=media_ms)
            a = max(lo, min(src_in, s.src_out - MIN_SEGMENT_MS))
            b = min(hi, max(src_out, a + MIN_SEGMENT_MS))
            if (a, b) == (s.src_in, s.src_out):
                return False
            s.src_in, s.src_out = int(a), int(b)
            return True
    return False


def retime_caption(plan: EditPlan, cap_id: str, tl_start: int, tl_end: int) -> bool:
    """Move/redimensiona uma legenda. Os tempos chegam na timeline e são gravados na fonte."""
    tl = Timeline(plan)
    if tl_end - tl_start < 100 or tl_start < 0:
        return False
    tl_end = min(tl_end, tl.duration)
    for c in plan.captions:
        if c.id == cap_id:
            a, b = tl.to_source(tl_start), tl.to_source(max(tl_start + 1, tl_end - 1)) + 1
            if b - a < 80:
                return False
            old = tl.map_range(c.start, c.end)
            if old and c.words:
                shift = tl_start - old[0]
                same_len = abs((tl_end - tl_start) - (old[1] - old[0])) <= 2
                moved = []
                for w in c.words:
                    r = tl.map_range(w.start, max(w.end, w.start + 1))
                    if r and same_len:
                        moved.append(Word(w.text, tl.to_source(max(0, r[0] + shift)),
                                          tl.to_source(max(0, r[1] + shift))))
                    elif r:
                        moved.append(w)
                c.words = moved
            c.start, c.end = a, b
            return True
    return False


def set_caption_text(plan: EditPlan, cap_id: str, text: str) -> bool:
    text = " ".join(text.split())
    for c in plan.captions:
        if c.id == cap_id:
            if text == c.text:
                return False
            toks = text.split()
            if len(toks) == len(c.words):      # mesma contagem: mantém os tempos medidos
                for w, t in zip(c.words, toks):
                    w.text = t
            else:                              # não inventa tempo por palavra
                c.words = []
            c.text = text
            return True
    return False
