"""Detecção por teste REAL do que esta máquina consegue fazer."""
import ctypes
import json
import os
import platform
import shutil
from pathlib import Path

from ..infrastructure import paths
from .process_runner import run

ENCODERS = {
    "h264_mf": "CPU (Windows Media Foundation)",
    "libopenh264": "CPU (OpenH264)",
    "h264_amf": "GPU AMD (AMF)",
    "h264_nvenc": "GPU NVIDIA (NVENC)",
    "h264_qsv": "GPU Intel (Quick Sync)",
}
CPU_ENCODERS = ("h264_mf", "libopenh264")


def encoder_args(name: str, bitrate: int, gop: int) -> list[str]:
    b = str(bitrate)
    common = ["-c:v", name, "-b:v", b, "-g", str(gop)]
    if name == "h264_mf":
        return [*common, "-hw_encoding", "0", "-rate_control", "u_vbr"]
    if name == "libopenh264":
        return [*common, "-rc_mode", "bitrate", "-allow_skip_frames", "0"]
    peak = ["-maxrate", str(int(bitrate * 1.5)), "-bufsize", str(bitrate * 2)]
    if name == "h264_amf":
        return [*common, *peak, "-rc", "vbr_peak", "-quality", "quality"]
    if name == "h264_nvenc":
        return [*common, *peak, "-rc", "vbr", "-preset", "p5"]
    return [*common, *peak]


def pix_fmt(name: str) -> str:
    return "yuv420p" if name == "libopenh264" else "nv12"


def test_encoder(name: str) -> tuple[bool, str]:
    from ..services.ffmpeg_service import BASE, ffmpeg
    out = paths.tmp_dir() / f"enc_{name}_{os.getpid()}.mp4"
    try:
        code, _, err = run([ffmpeg(), *BASE, "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=0.5",
                            "-vf", f"format={pix_fmt(name)}", *encoder_args(name, 1_000_000, 30), str(out)],
                           timeout=30)
        if code != 0 or not out.exists() or out.stat().st_size < 1000:
            return False, err.splitlines()[0][:200] if err else f"código {code}"
        code, _, err = run([ffmpeg(), *BASE, "-xerror", "-i", str(out), "-f", "null", "-"], timeout=30)
        return code == 0, err[:200]
    finally:
        out.unlink(missing_ok=True)


def _ram_gb() -> float:
    class MS(ctypes.Structure):
        _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "avail", "a", "b", "c", "d", "e")]
    m = MS()
    m.l = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return round(m.total / 2**30, 1)


def threads(performance: str = "equilibrado") -> int:
    n = os.cpu_count() or 4
    phys = max(1, n // 2)
    return {"economico": max(1, min(4, phys // 2)), "rapido": min(16, phys)}.get(performance, max(2, min(8, phys)))


def detect(refresh: bool = False) -> dict:
    """Capacidades, com cache enquanto FFmpeg e sistema forem os mesmos."""
    from ..services.ffmpeg_service import ffmpeg
    exe = Path(shutil.which(ffmpeg()) or ffmpeg())
    key = f"{exe}|{exe.stat().st_mtime_ns if exe.exists() else 0}|{platform.version()}"
    f = paths.data_root() / "capabilities.json"
    if not refresh:
        try:
            d = json.loads(f.read_text("utf-8"))
            if d["key"] == key and any(e["ok"] for e in d["encoders"].values()):
                return d
        except (OSError, ValueError, KeyError):
            pass
    enc = {}
    for name in ENCODERS:
        ok, err = test_encoder(name)
        enc[name] = {"ok": ok, "error": "" if ok else err}
    try:
        import ctranslate2
        cuda = ctranslate2.get_cuda_device_count()
    except Exception:
        cuda = 0
    d = {"key": key, "encoders": enc, "cuda_devices": cuda, "cpu": platform.processor(),
         "threads": os.cpu_count(), "ram_gb": _ram_gb(), "os": platform.platform()}
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
    return d


def choose_encoders(preference: str = "auto") -> list[str]:
    """Ordem de tentativa. Sempre termina em CPU."""
    ok = [n for n, e in detect()["encoders"].items() if e["ok"]]
    order = [preference] if preference in ok else []
    return order + [n for n in CPU_ENCODERS if n in ok and n not in order]
