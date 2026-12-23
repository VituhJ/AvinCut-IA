"""Cache por identidade de mídia. Só mexe em pastas criadas pelo próprio aplicativo."""
import json
import re
import shutil
import time
from pathlib import Path

from ..infrastructure import paths
from .project_store import write_atomic

ANALYSIS_VERSION = 1
MARK = ".autocut-cache"


def media_dir(identity: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{8,64}", identity):
        raise ValueError("identidade de mídia inválida")
    d = paths.cache_dir() / identity
    d.mkdir(parents=True, exist_ok=True)
    (d / MARK).touch()
    return d


def load_stage(identity: str, stage: str, key: str):
    try:
        d = json.loads((media_dir(identity) / f"{stage}.json").read_text("utf-8"))
        return d["data"] if d["key"] == f"{ANALYSIS_VERSION}|{key}" else None
    except (OSError, ValueError, KeyError):
        return None


def save_stage(identity: str, stage: str, key: str, data):
    write_atomic(media_dir(identity) / f"{stage}.json",
                 json.dumps({"key": f"{ANALYSIS_VERSION}|{key}", "data": data}, ensure_ascii=False))


def _dirs() -> list[Path]:
    return [d for d in paths.cache_dir().iterdir() if d.is_dir() and (d / MARK).exists()]


def size_bytes() -> int:
    return sum(f.stat().st_size for d in _dirs() for f in d.rglob("*") if f.is_file())


def clear(keep: str = "") -> int:
    n = 0
    for d in _dirs():
        if d.name != keep:
            shutil.rmtree(d, ignore_errors=True)
            n += 1
    return n


def enforce_limit(limit_gb: float, keep: str = ""):
    items = sorted((((d / MARK).stat().st_mtime, d) for d in _dirs() if d.name != keep))
    total = size_bytes()
    for _, d in items:
        if total <= limit_gb * 2**30:
            break
        total -= sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
        shutil.rmtree(d, ignore_errors=True)


def touch(identity: str):
    (media_dir(identity) / MARK).touch()


def sweep_tmp(max_age_h: float = 24):
    """Remove temporários antigos do próprio app (de sessões encerradas à força)."""
    for f in paths.tmp_dir().iterdir():
        try:
            if time.time() - f.stat().st_mtime > max_age_h * 3600:
                shutil.rmtree(f) if f.is_dir() else f.unlink()
        except OSError:
            pass
