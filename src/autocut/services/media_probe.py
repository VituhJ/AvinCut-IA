import hashlib
import json
from fractions import Fraction
from pathlib import Path

from ..domain.media import MediaInfo
from ..errors import AutocutError
from ..infrastructure.process_runner import run
from .ffmpeg_service import ffprobe

MAX_DURATION_MS = 12 * 3600 * 1000
_STD = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
        Fraction(50), Fraction(60000, 1001), Fraction(60)]


def file_identity(path: Path) -> str:
    """Hash de tamanho + amostras do conteúdo; não lê arquivos enormes por inteiro."""
    size = path.stat().st_size
    h = hashlib.sha256(str(size).encode())
    chunk = 1 << 20
    with open(path, "rb") as f:
        for pos in sorted({0, max(0, size // 4), max(0, size // 2), max(0, size - chunk)}):
            f.seek(pos)
            h.update(f.read(chunk))
    return h.hexdigest()[:24]


def _frac(s: str | None) -> Fraction:
    try:
        return Fraction(s or "0")
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def project_fps(avg: Fraction, nominal: Fraction) -> tuple[Fraction, bool]:
    """Taxa constante do projeto e se a fonte parece VFR."""
    if avg <= 0:
        avg = nominal if 0 < nominal <= 120 else Fraction(30)
    vfr = nominal > 0 and abs(nominal - avg) / avg > Fraction(1, 200)
    if vfr and avg <= nominal <= 61:
        avg = nominal                        # a média cai com quadros retidos; a nominal preserva o movimento
    near = min(_STD, key=lambda s: abs(s - avg))
    if vfr and avg <= 61 or abs(near - avg) / near < Fraction(3, 1000):
        return near, vfr
    if avg > 60:
        half = avg / 2
        near = min(_STD, key=lambda s: abs(s - half))
        return (near if abs(near - half) / near < Fraction(1, 100) else Fraction(60)), vfr
    return avg.limit_denominator(1001), vfr


def probe(path: str | Path) -> MediaInfo:
    p = Path(path)
    if not p.is_file():
        raise AutocutError(f"Arquivo não encontrado: {p.name}", str(p))
    if p.stat().st_size == 0:
        raise AutocutError(f"O arquivo “{p.name}” está vazio.", str(p))
    code, out, err = run([ffprobe(), "-v", "error", "-show_format", "-show_streams", "-of", "json",
                          str(p.resolve())], timeout=60)
    try:
        data = json.loads(out) if code == 0 else {}
    except json.JSONDecodeError:
        data = {}
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video or not video.get("width"):
        raise AutocutError(f"“{p.name}” não é um vídeo que o AutoCut consegue ler. "
                           "Tente um arquivo MP4, MOV, MKV ou WebM.", err or out[:500])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    dur = 0.0
    for src in (fmt, video):
        try:
            dur = float(src.get("duration", 0) or 0)
        except ValueError:
            dur = 0.0
        if dur > 0:
            break
    dur_ms = round(dur * 1000)
    if dur_ms < 200:
        raise AutocutError(f"“{p.name}” não tem duração válida ou é curto demais para editar.", out[:500])
    if dur_ms > MAX_DURATION_MS:
        raise AutocutError("Vídeos com mais de 12 horas não são aceitos nesta beta.")
    rot = 0
    for sd in video.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(round(float(sd["rotation"]))) % 360
    w, h = int(video["width"]), int(video["height"])
    sar = _frac((video.get("sample_aspect_ratio") or "1:1").replace(":", "/"))
    if sar > 0 and sar != 1:
        w = round(w * sar)
    if rot in (90, 270):
        w, h = h, w
    if w > 8192 or h > 8192:
        raise AutocutError("Resolução acima de 8K não é aceita nesta beta.")
    fps, vfr = project_fps(_frac(video.get("avg_frame_rate")), _frac(video.get("r_frame_rate")))
    return MediaInfo(
        path=str(p.resolve()), identity=file_identity(p), size_bytes=p.stat().st_size,
        duration_ms=dur_ms, width=w, height=h, fps_num=fps.numerator, fps_den=fps.denominator,
        vfr=vfr, rotation=rot, video_codec=video.get("codec_name", "?"),
        pix_fmt=video.get("pix_fmt", ""), color_space=video.get("color_space", ""),
        color_transfer=video.get("color_transfer", ""),
        container=fmt.get("format_name", ""), has_audio=audio is not None,
        audio_codec=(audio or {}).get("codec_name", ""),
        audio_channels=int((audio or {}).get("channels", 0) or 0),
        audio_rate=int((audio or {}).get("sample_rate", 0) or 0))
