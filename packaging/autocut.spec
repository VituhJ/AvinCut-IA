# PyInstaller (onedir). Rode por scripts/build_windows.ps1.
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent
STAGE = Path(os.environ["AUTOCUT_STAGE"])          # ffmpeg, licenças e ícone preparados pelo script
# Fora do pacote: PyAV (libx264/libx265, GPL), huggingface_hub (rede) e tudo que o app não usa.
EXCLUDES = ["av", "huggingface_hub", "hf_xet", "httpx2", "httpcore2", "tkinter", "PIL", "pytest", "yaml", "setuptools", "pip",
            "matplotlib", "scipy", "pandas", "torch", "IPython", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore",
            "PySide6.QtPdf", "PySide6.Qt3DCore", "PySide6.QtCharts", "sympy", "onnxruntime.quantization", "onnxruntime.tools",
            "onnxruntime.transformers", "ctranslate2.converters"]
DATAS = [(str(ROOT / "assets" / "avincut-ia.png"), "assets"), (str(ROOT / "assets" / "check.svg"), "assets"), (str(STAGE / "face_detection_yunet_2023mar.onnx"), "assets"),
         (str(ROOT / "models" / "manifest.json"), "models"), (str(ROOT / "THIRD_PARTY_NOTICES.txt"), "."),
         (str(STAGE / "licenses"), "licenses"), *collect_data_files("faster_whisper")]
BINS = [(str(f), "ffmpeg") for f in (STAGE / "ffmpeg").iterdir()]
HIDDEN = ["faster_whisper", "faster_whisper.vad", "ctranslate2", "onnxruntime", "tokenizers"]


def analyse(script):
    a = Analysis([str(ROOT / "packaging" / script)], pathex=[str(ROOT / "src")], binaries=[], datas=DATAS, hiddenimports=HIDDEN,
                 excludes=EXCLUDES, noarchive=False)

    def keep(entry):
        n = entry[0].replace("\\", "/").lower()
        base = n.rsplit("/", 1)[-1]
        if base.startswith(("opencv_videoio_ffmpeg", "cudnn", "opengl32sw", "libx26", "qt6qml", "qt6quick", "qt6pdf", "qt6virtualkeyboard",
                            "qtvirtualkeyboardplugin", "qtuiotouchplugin")):   # Qt6Network fica: o Qt6Multimedia depende dela
            return False
        if "av.libs" in n or "/qml/" in n or "plugins/tls" in n or "plugins/networkinformation" in n:
            return False
        if "translations/" in n:
            return base == "qtbase_pt_br.qm"
        return True
    a.binaries = [b for b in a.binaries if keep(b)]
    a.datas = [d for d in a.datas if keep(d)]
    return a


gui, cli = analyse("launcher_gui.py"), analyse("launcher_cli.py")
common = dict(exclude_binaries=True, upx=False, icon=str(STAGE / "autocut.ico"), version=str(STAGE / "version.txt"))
exe_gui = EXE(PYZ(gui.pure), gui.scripts, [], name="AvinCut", console=False, **common)
exe_cli = EXE(PYZ(cli.pure), cli.scripts, [], name="avincut-cli", console=True, **common)
# O FFmpeg entra como dado: assim o PyInstaller não mistura as DLLs dele com as do Qt.
coll = COLLECT(exe_gui, exe_cli, gui.binaries, gui.datas, cli.binaries, cli.datas, [(f"ffmpeg/{Path(s).name}", s, "DATA") for s, _ in BINS],
               upx=False, name="AvinCut")
