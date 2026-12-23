from dataclasses import asdict, dataclass
from fractions import Fraction


@dataclass
class MediaInfo:
    path: str
    identity: str            # hash de identidade do conteúdo (amostrado)
    size_bytes: int
    duration_ms: int
    width: int               # já com rotação e proporção de pixel aplicadas
    height: int
    fps_num: int             # taxa constante usada no projeto
    fps_den: int
    vfr: bool
    rotation: int
    video_codec: str
    pix_fmt: str
    color_space: str
    color_transfer: str
    container: str
    has_audio: bool
    audio_codec: str = ""
    audio_channels: int = 0
    audio_rate: int = 0

    @property
    def fps(self) -> Fraction:
        return Fraction(self.fps_num, self.fps_den)

    @property
    def hdr(self) -> bool:
        return self.color_transfer in ("smpte2084", "arib-std-b67")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MediaInfo":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})
