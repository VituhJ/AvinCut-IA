"""Prepara o material do pacote: FFmpeg LGPL, licenças, ícone e metadados."""
import importlib.metadata as md
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from autocut import APP_NAME, __version__  # noqa: E402
from autocut.infrastructure import paths  # noqa: E402

# Componentes que realmente entram no pacote (o restante do ambiente é só de desenvolvimento).
SHIPPED = ["PySide6-Essentials", "PySide6-Addons", "shiboken6", "numpy", "opencv-python-headless", "onnxruntime", "ctranslate2",
           "faster-whisper", "tokenizers", "tqdm", "flatbuffers", "protobuf", "packaging", "typing_extensions", "colorama", "pyinstaller"]


def main(stage: Path):
    shutil.rmtree(stage, ignore_errors=True)
    lic = stage / "licenses"
    lic.mkdir(parents=True)
    src = paths.ffmpeg_dir()
    conf = subprocess.run([src / "ffmpeg.exe", "-hide_banner", "-version"], capture_output=True, text=True, check=True).stdout
    if "--enable-gpl" in conf or "--enable-nonfree" in conf:
        sys.exit("ERRO: esta build do FFmpeg é GPL ou nonfree e não pode ser distribuída com o AutoCut.")
    (stage / "ffmpeg").mkdir()
    for f in src.iterdir():
        if f.name != "ffplay.exe":
            shutil.copy2(f, stage / "ffmpeg")
    shutil.copy2(src.parent / "LICENSE.txt", lic / "FFmpeg-LICENSE.txt")
    (lic / "FFmpeg-configuracao.txt").write_text(conf, "utf-8")
    shutil.copy2(paths.face_model_path(), stage)
    shutil.copy2(paths.dev_root() / "yunet" / "LICENSE", lic / "YuNet-LICENSE.txt")
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", lic / "Python-LICENSE.txt")
    for f in (ROOT / "packaging" / "licenses").glob("*.txt"):
        shutil.copy2(f, lic)
    for name in SHIPPED:
        d = md.distribution(name)
        n = 0
        for f in d.files or []:
            low = f.name.lower()
            if any(k in low for k in ("licen", "copying", "notice", "thirdparty")) and not low.endswith((".py", ".pyc")):
                p = Path(d.locate_file(f))
                if p.is_file():
                    n += 1
                    shutil.copy2(p, lic / f"{d.name}-{n}-{f.name}{'' if '.' in f.name else '.txt'}")
        print(f"{d.name} {d.version}: {n} arquivo(s) de licença")
    icon(stage / "autocut.ico")
    (stage / "version.txt").write_text(f"""VSVersionInfo(ffi=FixedFileInfo(filevers=(0,1,0,0), prodvers=(0,1,0,0), mask=0x3f, flags=0x2, OS=0x40004,
fileType=0x1, subtype=0x0, date=(0,0)), kids=[StringFileInfo([StringTable('041604B0', [StringStruct('CompanyName','AutoCut'),
StringStruct('FileDescription','{APP_NAME}'), StringStruct('FileVersion','{__version__}'), StringStruct('ProductName','{APP_NAME}'),
StringStruct('ProductVersion','{__version__}'), StringStruct('LegalCopyright','AutoCut AI Studio')])]),
VarFileInfo([VarStruct('Translation',[1046,1200])])])""", "utf-8")


def icon(dest: Path):
    from PIL import Image
    from PySide6.QtGui import QGuiApplication
    from autocut.ui.theme import theme
    _app = QGuiApplication.instance() or QGuiApplication([])
    ic = theme.app_icon()
    ims = []
    for n in (256, 128, 64, 48, 32, 24, 16):
        q = ic.pixmap(n, n).toImage()
        q = q.convertToFormat(q.Format.Format_RGBA8888)
        ims.append(Image.frombytes("RGBA", (q.width(), q.height()), bytes(q.constBits()), "raw", "RGBA", q.bytesPerLine()))
    ims[0].save(dest, format="ICO", append_images=ims[1:], sizes=[i.size for i in ims])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
