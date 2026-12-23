<# Gera a pasta executável, o Setup.exe e o SHA-256. Tudo que é intermediário fica fora do OneDrive.
   Uso: powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1 [-SkipInstaller] #>
param([switch]$SkipInstaller)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$dev = if ($env:AUTOCUT_DEV) { $env:AUTOCUT_DEV } else { "$env:USERPROFILE\.autocut-dev" }
$py = "$dev\venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Ambiente ausente. Rode scripts\setup_dev.ps1 primeiro." }
$env:AUTOCUT_STAGE = "$dev\stage"
$env:PYTHONUTF8 = '1'
function Invoke-Step([string]$name, [scriptblock]$cmd) {
    Write-Host "== $name"
    & $cmd
    if ($LASTEXITCODE -ne 0) { throw "$name falhou ($LASTEXITCODE)" }
}
Invoke-Step 'Preparar componentes' { & $py "$root\scripts\prepare_stage.py" $env:AUTOCUT_STAGE }
Invoke-Step 'PyInstaller' { & $py -m PyInstaller --noconfirm --log-level WARN --distpath "$dev\dist" --workpath "$dev\build" "$root\packaging\autocut.spec" }
Invoke-Step 'Conferir pacote' { & $py "$root\scripts\audit_package.py" "$dev\dist\AvinCut" }
if ($SkipInstaller) { return }
$iscc = @("$dev\inno\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 não encontrado.' }
$out = "$root\dist"
New-Item -ItemType Directory -Force $out | Out-Null
Invoke-Step 'Inno Setup' { & $iscc /Q "/DRoot=$root" "/DApp=$dev\dist\AvinCut" "/DStage=$env:AUTOCUT_STAGE" "/DOut=$out" "$root\packaging\autocut.iss" }
$setup = Get-ChildItem "$out\*Setup.exe" | Sort-Object LastWriteTime | Select-Object -Last 1
$hash = (Get-FileHash $setup.FullName -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$($setup.FullName).sha256", "$hash  $($setup.Name)`n")
Write-Host "$($setup.FullName)  $([math]::Round($setup.Length/1MB)) MB  $hash"
