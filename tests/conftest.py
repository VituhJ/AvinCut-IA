import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEV = Path(os.environ.get("AUTOCUT_DEV", Path.home() / ".autocut-dev"))
os.environ.setdefault("AUTOCUT_HOME", str(DEV / "home-test"))
os.environ["PYTHONPATH"] = str(ROOT / "src")


@pytest.fixture(scope="session")
def fx():
    d = DEV / "fixtures" / "Mídia de teste ção"
    if not (d / "vazio.mp4").exists():
        pytest.skip("rode scripts/make_fixtures.py antes")
    return d


@pytest.fixture(scope="session")
def model():
    from autocut.services import model_manager as mm
    if not mm.installed("small"):
        src = DEV / "home" / "models" / "whisper-small"
        if not src.exists():
            pytest.skip("modelo small não instalado")
        mm.import_folder(src)
    return "small"
