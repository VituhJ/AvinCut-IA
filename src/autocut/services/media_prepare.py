"""Proxy de prévia e áudio de trabalho. O arquivo original só é lido, nunca alterado."""
import shutil
from pathlib import Path
from typing import Callable

from ..domain.media import MediaInfo
from ..errors import AutocutError
from ..infrastructure.capabilities import choose_encoders, encoder_args, pix_fmt
from ..infrastructure.process_runner import CancelToken
from . import cache
from .ffmpeg_service import run_ffmpeg

PROXY_H = 480


def color_filter(m: MediaInfo) -> str:
    """Normaliza a cor de entrada para BT.709 SDR."""
    if m.hdr:
        return ("zscale=t=linear:npl=203,format=gbrpf32le,tonemap=hable:desat=0,"
                "zscale=p=bt709:t=bt709:m=bt709:r=tv,format=yuv420p,")
    return ""


def proxy_size(m: MediaInfo) -> tuple[int, int]:
    s = min(1.0, PROXY_H / min(m.width, m.height))
    return max(2, round(m.width * s / 2) * 2), max(2, round(m.height * s / 2) * 2)


def files(m: MediaInfo) -> dict[str, Path]:
    d = cache.media_dir(m.identity)
    return {"proxy": d / "proxy.mp4", "a48": d / "audio48.wav", "a16": d / "audio16.wav"}


def ready(m: MediaInfo) -> bool:
    f = files(m)
    return f["proxy"].exists() and (not m.has_audio or f["a48"].exists() and f["a16"].exists())


def prepare(m: MediaInfo, cancel: CancelToken | None = None,
            progress: Callable[[float], None] | None = None) -> dict[str, Path]:
    f = files(m)
    if ready(m):
        cache.touch(m.identity)
        return f
    need = m.duration_ms / 1000 * (48000 * 4 + 32000 + 1_800_000 / 8) + 200e6
    free = shutil.disk_usage(f["proxy"].parent).free
    if free < need:
        raise AutocutError(f"Espaço insuficiente no disco do cache: são necessários cerca de "
                           f"{need / 1e9:.1f} GB e há {free / 1e9:.1f} GB livres.")
    encs = choose_encoders()
    if not encs:
        raise AutocutError("Nenhum codificador H.264 funcionou neste computador.")
    w, h = proxy_size(m)
    tmp = {k: p.with_name("tmp_" + p.name) for k, p in f.items()}
    vf = f"fps={m.fps_num}/{m.fps_den}:start_time=0,{color_filter(m)}scale={w}:{h}:flags=bilinear,setsar=1,format={pix_fmt(encs[0])}"
    args = ["-i", m.path, "-map", "0:V:0", "-vf", vf, *encoder_args(encs[0], 1_800_000, 15), "-an", str(tmp["proxy"])]
    if m.has_audio:
        ar = "aresample=async=1:first_pts=0"
        args += ["-map", "0:a:0", "-af", ar, "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-rf64", "auto",
                 str(tmp["a48"]),
                 "-map", "0:a:0", "-af", ar, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-rf64", "auto",
                 str(tmp["a16"])]
    try:
        run_ffmpeg(args, cancel, m.duration_ms, progress,
                   message="Não foi possível ler este vídeo até o fim. O arquivo pode estar danificado.")
        for k, t in tmp.items():
            if t.exists():
                t.replace(f[k])
    finally:
        for t in tmp.values():
            t.unlink(missing_ok=True)
    return f


def denoised_audio(m: MediaInfo, cancel: CancelToken | None = None) -> Path:
    """Versão com redução de ruído, gerada uma vez por mídia."""
    src = files(m)["a48"]
    out = src.with_name("audio48_nr.wav")
    if not out.exists():
        tmp = out.with_name("tmp_" + out.name)
        try:
            run_ffmpeg(["-i", str(src), "-af", "highpass=f=70,afftdn=nr=12:nf=-40:tn=1", "-c:a", "pcm_s16le",
                        "-rf64", "auto", str(tmp)], cancel, m.duration_ms,
                       message="A redução de ruído falhou.")
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
    return out
