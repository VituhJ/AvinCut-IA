<# Abre o AvinCut IA a partir do código. Argumentos extras vão para o app. #>
$root = Split-Path $PSScriptRoot -Parent
$dev = if ($env:AUTOCUT_DEV) { $env:AUTOCUT_DEV } else { "$env:USERPROFILE\.autocut-dev" }
$env:PYTHONPATH = "$root\src"
if (-not $env:AUTOCUT_HOME) { $env:AUTOCUT_HOME = "$dev\home" }
& "$dev\venv\Scripts\python.exe" -m autocut.app @args
exit $LASTEXITCODE
