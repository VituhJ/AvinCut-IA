<# Prepara o ambiente de desenvolvimento em %USERPROFILE%\.autocut-dev (nada global, nada no OneDrive).
   Uso: powershell -ExecutionPolicy Bypass -File scripts\setup_dev.ps1 [-WithInstaller] #>
param([switch]$WithInstaller)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = 'Tls12'
$root = Split-Path $PSScriptRoot -Parent
$dev = if ($env:AUTOCUT_DEV) { $env:AUTOCUT_DEV } else { "$env:USERPROFILE\.autocut-dev" }
New-Item -ItemType Directory -Force "$dev\dl", "$dev\yunet" | Out-Null

function Get-Verified([string]$url, [string]$dest, [string]$sha) {
    if (-not (Test-Path $dest)) { Write-Host "Baixando $url"; Invoke-WebRequest $url -OutFile $dest -UseBasicParsing }
    if ((Get-FileHash $dest -Algorithm SHA256).Hash -ne $sha) { throw "SHA-256 diferente do esperado: $dest" }
}

if (-not (Test-Path "$dev\venv\Scripts\python.exe")) {
    & py -3.12 -m venv "$dev\venv"
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 x64 não encontrado (https://www.python.org).' }
}
& "$dev\venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "$root\requirements.lock"
if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar as dependências.' }

# As builds diárias do FFmpeg saem do ar depois de algum tempo. Se a URL falhar, use outra win64-lgpl-shared e atualize o hash aqui.
$ff = 'ffmpeg-n9.1-55-g7b14643730-win64-lgpl-shared-9.1'
if (-not (Test-Path "$dev\ffmpeg\$ff\bin\ffmpeg.exe")) {
    Get-Verified "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-12-22-12-44/$ff.zip" "$dev\dl\ffmpeg.zip" '05e6a1318a8074f6e37cb4b83d0d45e09e4d21ee8156691c471da3a4f5cb7743'
    Expand-Archive "$dev\dl\ffmpeg.zip" "$dev\ffmpeg" -Force
}
Get-Verified 'https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx' "$dev\yunet\face_detection_yunet_2023mar.onnx" '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'
if (-not (Test-Path "$dev\yunet\LICENSE")) {
    Invoke-WebRequest 'https://raw.githubusercontent.com/opencv/opencv_zoo/main/models/face_detection_yunet/LICENSE' -OutFile "$dev\yunet\LICENSE" -UseBasicParsing
}
if ($WithInstaller -and -not (Test-Path "$dev\inno\ISCC.exe")) {
    Get-Verified 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe' "$dev\dl\innosetup-6.7.4.exe" 'a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c'
    Start-Process "$dev\dl\innosetup-6.7.4.exe" "/VERYSILENT /CURRENTUSER /NORESTART /DIR=`"$dev\inno`"" -Wait
}
Write-Host "Pronto: $dev"
