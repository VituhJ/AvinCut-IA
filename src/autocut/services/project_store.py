import json
import os
import re
from pathlib import Path

from ..domain.project import Project
from ..errors import AutocutError
from ..infrastructure import paths

MAX_PROJECT_BYTES = 80 * 1024 * 1024


def write_atomic(path: Path, text: str):
    """Grava em temporário na mesma pasta, sincroniza e troca: nunca deixa arquivo pela metade."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save(project: Project, path: Path):
    try:
        write_atomic(Path(path), json.dumps(project.to_dict(), ensure_ascii=False))
    except OSError as e:
        raise AutocutError("Não foi possível salvar o projeto. Verifique o espaço em disco e se a pasta "
                           "permite gravação.", str(e)) from e


def load(path: Path) -> Project:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_PROJECT_BYTES:
            raise ValueError("arquivo grande demais")
        return Project.from_dict(json.loads(p.read_text("utf-8")))
    except FileNotFoundError as e:
        raise AutocutError(f"O projeto “{p.name}” não existe mais nesse local.", str(e)) from e
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
        raise AutocutError(f"“{p.name}” não é um projeto válido do AvinCut IA ou está danificado.", repr(e)) from e


def autosave_path(project: Project) -> Path:
    return paths.autosave_dir() / (re.sub(r"[^A-Za-z0-9]", "", project.id)[:32] + ".autocut")
