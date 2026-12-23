import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def data_root() -> Path:
    base = os.environ.get("AUTOCUT_HOME")
    if base:
        root = Path(base)
    else:
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AutoCutAIStudio"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sub(name: str) -> Path:
    p = data_root() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def cache_dir() -> Path:
    return _sub("cache")


def models_dir() -> Path:
    return _sub("models")


def logs_dir() -> Path:
    return _sub("logs")


def autosave_dir() -> Path:
    return _sub("autosave")


def tmp_dir() -> Path:
    return _sub("tmp")


def db_path() -> Path:
    return data_root() / "autocut.db"


def resource_root() -> Path:
    """Raiz dos recursos: pasta do pacote congelado ou raiz do repositório."""
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[3]


def dev_root() -> Path:
    return Path(os.environ.get("AUTOCUT_DEV", Path.home() / ".autocut-dev"))


def ffmpeg_dir() -> Path | None:
    """Pasta com ffmpeg.exe/ffprobe.exe; None = usar o PATH (só em desenvolvimento)."""
    env = os.environ.get("AUTOCUT_FFMPEG_DIR")
    if env:
        return Path(env)
    if is_frozen():
        return resource_root() / "ffmpeg"
    found = sorted(dev_root().glob("ffmpeg/*/bin/ffmpeg.exe"))
    return found[-1].parent if found else None


def face_model_path() -> Path:
    name = "face_detection_yunet_2023mar.onnx"
    p = resource_root() / "assets" / name
    return p if p.exists() else dev_root() / "yunet" / name


def worker_command() -> list[str]:
    if is_frozen():
        return [str(Path(sys.executable).parent / "avincut-cli.exe")]
    return [sys.executable, "-X", "utf8", "-m", "autocut.cli"]
