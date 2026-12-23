import re
from typing import Callable, Sequence

from ..errors import AutocutError
from ..infrastructure import paths
from ..infrastructure.process_runner import CancelToken, run


def ffmpeg() -> str:
    d = paths.ffmpeg_dir()
    return str(d / "ffmpeg.exe") if d else "ffmpeg"


def ffprobe() -> str:
    d = paths.ffmpeg_dir()
    return str(d / "ffprobe.exe") if d else "ffprobe"


BASE = ["-hide_banner", "-nostdin", "-loglevel", "error"]


def run_ffmpeg(args: Sequence[str], cancel: CancelToken | None = None, duration_ms: int = 0,
               progress: Callable[[float], None] | None = None, loglevel: str = "error",
               message: str = "O processamento do vídeo falhou.") -> str:
    """Roda o FFmpeg; o progresso vem de -progress (tempo de saída real). Retorna o stderr."""
    def on_line(line: str):
        m = re.match(r"out_time_us=(\d+)", line)
        if m and progress and duration_ms:
            progress(min(1.0, int(m.group(1)) / 1000 / duration_ms))

    cmd = [ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", loglevel, "-progress", "pipe:1",
           "-nostats", "-y", *args]
    code, _, err = run(cmd, cancel, on_line=on_line)
    if code != 0:
        raise AutocutError(message, err)
    return err
