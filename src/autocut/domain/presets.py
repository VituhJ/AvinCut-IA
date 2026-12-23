"""Perfis de edição. Cada campo altera de fato o plano gerado pelo edit_planner."""
from dataclasses import asdict, dataclass, field, fields, replace


@dataclass(frozen=True)
class Preset:
    key: str
    name: str
    hint: str
    # silêncio: "fala" corta lacunas sem fala; "morto" só corta trechos quietos E parados; "nao" conserva
    silence: str = "fala"
    min_pause_ms: int = 700
    pad_before_ms: int = 140
    pad_after_ms: int = 220
    merge_gap_ms: int = 250
    zoom: bool = True
    zoom_scale: float = 1.10
    zoom_every_ms: int = 12000
    zoom_len_ms: int = 2200
    transition: str = "cut"
    transition_ms: int = 0
    transition_min_gap_ms: int = 0      # só suaviza junções que pulam mais que isto
    caption_style: str = "minimalista"
    captions: bool = True
    color: bool = False
    fade_edges_ms: int = 0
    denoise: bool = False
    lufs: float = -14.0
    outputs: str = "ambos"              # completo | shorts | ambos
    no_face: str = "blur"               # enquadramento vertical sem rosto confiável
    weights: dict = field(default_factory=lambda: dict(
        gancho=1.0, fala=1.0, energia=0.8, movimento=0.4, cenas=0.3, final=0.9, inicio=0.8))


PRESETS: dict[str, Preset] = {p.key: p for p in [
    Preset("padrao", "Padrão", "Equilibrado para a maioria dos vídeos."),
    Preset("gaming", "Gaming", "Mantém gameplay com ação mesmo sem voz. Ritmo rápido.",
           silence="morto", min_pause_ms=2500, pad_before_ms=250, pad_after_ms=350, merge_gap_ms=500,
           zoom_scale=1.18, zoom_every_ms=7000, zoom_len_ms=1300, caption_style="gaming",
           no_face="center",
           weights=dict(gancho=0.6, fala=0.5, energia=1.4, movimento=1.2, cenas=0.6, final=0.5, inicio=0.5)),
    Preset("podcast", "Podcast", "Para podcasts e entrevistas. Frases completas, voz clara e pessoas enquadradas.",
           min_pause_ms=1100, pad_before_ms=200, pad_after_ms=320, merge_gap_ms=400, zoom_scale=1.06,
           zoom_every_ms=25000, zoom_len_ms=4000, caption_style="podcast", denoise=True, lufs=-16.0,
           weights=dict(gancho=1.2, fala=1.3, energia=0.5, movimento=0.0, cenas=0.0, final=1.4, inicio=1.3)),
    Preset("vlog", "Vlog", "Conserva a cronologia e as cenas interessantes.",
           silence="morto", min_pause_ms=1500, pad_before_ms=200, pad_after_ms=300, zoom_scale=1.08,
           zoom_every_ms=18000, zoom_len_ms=2600, transition="crossfade", transition_ms=250,
           transition_min_gap_ms=4000, color=True,
           weights=dict(gancho=0.9, fala=0.8, energia=0.7, movimento=0.7, cenas=0.9, final=0.8, inicio=0.8)),
    Preset("shorts", "Shorts", "Trechos curtos na vertical com legendas em destaque.",
           min_pause_ms=380, pad_before_ms=90, pad_after_ms=140, merge_gap_ms=150, zoom_scale=1.14,
           zoom_every_ms=6000, zoom_len_ms=1500, caption_style="destaque", outputs="shorts",
           weights=dict(gancho=1.6, fala=1.1, energia=1.0, movimento=0.5, cenas=0.4, final=1.1, inicio=1.2)),
    Preset("cinema", "Cinematográfico", "Poucos cortes, transições suaves e cor sutil.",
           silence="morto", min_pause_ms=4000, pad_before_ms=500, pad_after_ms=700, merge_gap_ms=900,
           zoom=False, zoom_scale=1.05, zoom_every_ms=40000, zoom_len_ms=6000, transition="crossfade",
           transition_ms=600, captions=False, color=True, fade_edges_ms=700, lufs=-16.0,
           weights=dict(gancho=0.5, fala=0.5, energia=0.5, movimento=0.9, cenas=1.2, final=0.8, inicio=0.8)),
]}


@dataclass
class EditSettings:
    """Parâmetros escolhidos pelo usuário. None = usar o valor do perfil."""
    preset: str = "padrao"
    intensity: str = "media"            # leve | media | alta
    outputs: str | None = None
    target_ms: int = 0                  # 0 = sem limite no vídeo completo
    remove_silence: bool = True
    pad_before_ms: int | None = None
    pad_after_ms: int | None = None
    min_pause_ms: int | None = None
    captions: bool | None = None
    caption_style: str | None = None
    zoom: bool | None = None
    transitions: bool | None = None
    color: bool | None = None
    denoise: bool | None = None
    music_path: str = ""
    music_volume_db: float = -20.0
    quality: str = "media"
    resolution: int = 1080              # lado menor
    aspect: str = "16:9"                # do vídeo completo
    shorts_aspect: str = "9:16"
    fps: int = 0                        # 0 = original
    shorts_count: int = 3
    shorts_min_ms: int = 15000
    shorts_max_ms: int = 60000
    language: str = "auto"
    model: str = "small"
    performance: str = "equilibrado"    # economico | equilibrado | rapido
    encoder: str = "auto"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "EditSettings":
        s = cls(**{f.name: d[f.name] for f in fields(cls) if f.name in d})
        if s.preset not in PRESETS:
            s.preset = "padrao"
        s.shorts_count = max(1, min(20, int(s.shorts_count)))
        s.shorts_min_ms = max(3000, int(s.shorts_min_ms))
        s.shorts_max_ms = max(s.shorts_min_ms + 1000, int(s.shorts_max_ms))
        return s

    def resolved(self) -> Preset:
        """Perfil com intensidade e ajustes manuais aplicados."""
        p = PRESETS[self.preset]
        k = {"leve": 1.5, "media": 1.0, "alta": 0.65}.get(self.intensity, 1.0)
        z = {"leve": 0.6, "media": 1.0, "alta": 1.35}.get(self.intensity, 1.0)
        p = replace(p, min_pause_ms=round(p.min_pause_ms * k), pad_before_ms=round(p.pad_before_ms * k),
                    pad_after_ms=round(p.pad_after_ms * k), zoom_every_ms=round(p.zoom_every_ms * k),
                    zoom_scale=round(1 + (p.zoom_scale - 1) * z, 3))
        over = {name: getattr(self, name) for name in
                ("pad_before_ms", "pad_after_ms", "min_pause_ms", "captions", "caption_style", "zoom",
                 "color", "denoise", "outputs") if getattr(self, name) is not None}
        if not self.remove_silence:
            over["silence"] = "nao"
        if self.transitions is False:
            over.update(transition="cut", transition_ms=0)
        elif self.transitions and p.transition == "cut":
            over.update(transition="crossfade", transition_ms=250, transition_min_gap_ms=1500)
        return replace(p, **over)


def output_size(aspect: str, short_side: int) -> tuple[int, int]:
    s = 720 if short_side <= 720 else 1080
    long = s * 16 // 9
    return {"16:9": (long, s), "9:16": (s, long), "1:1": (s, s)}.get(aspect, (long, s))
