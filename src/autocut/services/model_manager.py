"""Modelos de transcrição: download consentido, retomável e verificado por SHA-256."""
import hashlib
import json
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..errors import AutocutError, Cancelled
from ..infrastructure import paths
from ..infrastructure.process_runner import CancelToken


def manifest() -> list[dict]:
    return json.loads((paths.resource_root() / "models" / "manifest.json").read_text("utf-8"))["models"]


def spec(key: str) -> dict:
    for m in manifest():
        if m["key"] == key:
            return m
    raise AutocutError(f"Modelo desconhecido: {key}")


def model_path(key: str) -> Path:
    return paths.models_dir() / f"whisper-{key}"


def total_size(m: dict) -> int:
    return sum(f["size"] for f in m["files"])


def installed(key: str) -> bool:
    """Confere marca de verificação e tamanhos (o hash completo é checado na instalação)."""
    d = model_path(key)
    m = spec(key)
    try:
        return (d / "verified").read_text() == m["revision"] and all(
            (d / f["name"]).stat().st_size == f["size"] for f in m["files"])
    except OSError:
        return False


def best_installed(preferred: str) -> str | None:
    if installed(preferred):
        return preferred
    return next((k for k in ("small", "base", "turbo", "tiny") if installed(k)), None)


def _sha(p: Path, cancel: CancelToken | None) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(4 << 20):
            if cancel:
                cancel.check()
            h.update(b)
    return h.hexdigest()


def _finish(tmp: Path, key: str, m: dict):
    (tmp / "verified").write_text(m["revision"])
    dest = model_path(key)
    if dest.exists():
        shutil.rmtree(dest)
    tmp.replace(dest)


def _fetch(url: str, dest: Path, size: int, cancel: CancelToken | None, tick):
    """Baixa com retomada. Até 4 tentativas."""
    last: Exception | None = None
    for attempt in range(4):
        have = dest.stat().st_size if dest.exists() else 0
        if have >= size:
            return
        req = urllib.request.Request(url, headers={"User-Agent": "AvinCut-IA", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if have and r.status != 206:
                    have = 0
                with open(dest, "ab" if have else "wb") as f:
                    while b := r.read(1 << 18):
                        if cancel:
                            cancel.check()
                        have += len(b)
                        if have > size:
                            raise AutocutError("O arquivo recebido é maior que o esperado; download interrompido.")
                        f.write(b)
                        tick(have)
            if have == size:
                return
            last = OSError(f"conexão encerrada em {have}/{size}")
        except (urllib.error.URLError, OSError) as e:
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise AutocutError("Não foi possível baixar o modelo. Verifique sua internet e tente de novo; "
                       "o download continua de onde parou.", repr(last))


def download(key: str, cancel: CancelToken | None = None, progress=None) -> Path:
    m = spec(key)
    if installed(key):
        return model_path(key)
    total = total_size(m)
    if shutil.disk_usage(paths.models_dir()).free < total + 500e6:
        raise AutocutError("Espaço em disco insuficiente para o modelo.")
    tmp = paths.models_dir() / f".partial-{key}"
    tmp.mkdir(exist_ok=True)
    done = 0
    for f in m["files"]:
        url = f"https://huggingface.co/{m['repo']}/resolve/{m['revision']}/{f['name']}"
        dest = tmp / f["name"]
        _fetch(url, dest, f["size"], cancel,
               lambda n, d=done: progress and progress(min(0.98, (d + n) / total)))
        if _sha(dest, cancel) != f["sha256"]:
            dest.unlink()
            raise AutocutError("O modelo baixado não passou na verificação de integridade e foi descartado. "
                               "Tente novamente.", f["name"])
        done += f["size"]
    _finish(tmp, key, m)
    return model_path(key)


def import_folder(folder: Path, cancel: CancelToken | None = None) -> str:
    """Instala um modelo já baixado (uso offline), aceitando só arquivos idênticos ao manifesto."""
    folder = Path(folder)
    big = folder / "model.bin"
    if not big.is_file():
        raise AutocutError("A pasta escolhida não contém o arquivo model.bin.")
    m = next((m for m in manifest() if m["files"][0]["size"] == big.stat().st_size), None)
    if not m:
        raise AutocutError("Este modelo não está na lista de modelos aceitos pelo AvinCut IA.")
    tmp = paths.models_dir() / f".import-{m['key']}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        for f in m["files"]:
            if not (folder / f["name"]).is_file():
                raise AutocutError(f"Falta o arquivo {f['name']} na pasta escolhida.")
            shutil.copyfile(folder / f["name"], tmp / f["name"])
            if _sha(tmp / f["name"], cancel) != f["sha256"]:
                raise AutocutError(f"O arquivo {f['name']} é diferente do original publicado.")
        _finish(tmp, m["key"], m)
    except (AutocutError, Cancelled):
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return m["key"]


def remove(key: str):
    shutil.rmtree(model_path(spec(key)["key"]), ignore_errors=True)
