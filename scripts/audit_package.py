"""Falha a build se algo proibido (GPL, NVIDIA, rede, segredos) ou faltante aparecer no pacote."""
import os
import sys
from pathlib import Path

import pefile

app = Path(sys.argv[1])
files = [f for f in app.rglob("*") if f.is_file()]
names = {f.name.lower() for f in files}
bad = [f for f in files if any(k in f.name.lower() for k in ("x264", "x265", "cudnn", "opencv_videoio_ffmpeg", "ffplay"))
       or any(p.lower() in ("av", "av.libs", "huggingface_hub", "pil") for p in f.relative_to(app).parts)]
need = ["autocut.exe", "autocut-cli.exe", "ffmpeg.exe", "ffprobe.exe", "face_detection_yunet_2023mar.onnx", "manifest.json",
        "third_party_notices.txt", "silero_vad_v6.onnx", "gpl-3.0.txt", "lgpl-3.0.txt", "check.svg", "qwindows.dll"]
missing = [n for n in need if n not in names]
secret = [f for f in files if f.suffix in (".env", ".pem", ".key")]
system = Path(os.environ["SYSTEMROOT"]) / "System32"
loose = []          # DLL importada que não está no pacote nem no Windows: o app quebraria só na máquina do usuário
for f in files:
    if f.suffix.lower() in (".dll", ".pyd", ".exe"):
        pe = pefile.PE(str(f), fast_load=True)
        pe.parse_data_directories([1])
        for i in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
            n = i.dll.decode().lower()
            if n not in names and not n.startswith(("api-ms", "ext-ms")) and not (system / n).exists():
                loose.append(f"{f.name} -> {n}")
        pe.close()
print(f"{len(files)} arquivos, {sum(f.stat().st_size for f in files) / 1e6:.0f} MB")
for t, l in (("PROIBIDO", bad), ("FALTANDO", missing), ("SUSPEITO", secret), ("DLL AUSENTE", loose)):
    for x in l:
        print(t, x)
sys.exit(1 if bad or missing or secret or loose else 0)
