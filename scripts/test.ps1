<# Roda a suíte em 4 grupos paralelos, cada um com sua própria pasta de dados. -Fast roda só os testes de unidade. #>
param([switch]$Fast)
$root = Split-Path $PSScriptRoot -Parent
$dev = if ($env:AUTOCUT_DEV) { $env:AUTOCUT_DEV } else { "$env:USERPROFILE\.autocut-dev" }
$py = "$dev\venv\Scripts\python.exe"
$env:PYTHONUTF8 = '1'
$slow = 'sync or hdr or blur or crop or loudness or music'
$groups = @{ unidade = 'tests/unit' }
if (-not $Fast) {
    if (-not (Test-Path "$dev\fixtures")) { & $py "$root\scripts\make_fixtures.py" }
    $groups['motor-1'] = "tests/integration/test_engine.py -k `"$slow`""
    $groups['motor-2'] = "tests/integration/test_engine.py -k `"not ($slow)`""
    $groups['fluxo'] = 'tests/integration/test_pipeline.py'
    $groups['interface'] = 'tests/integration/test_ui.py'
}
New-Item -ItemType Directory -Force "$dev\logs" | Out-Null
$run = foreach ($g in $groups.Keys) {
    $env:AUTOCUT_HOME = "$dev\home-test-$g"
    $p = Start-Process $py "-m pytest -q -p no:cacheprovider $($groups[$g])" -WorkingDirectory $root -NoNewWindow -PassThru -RedirectStandardOutput "$dev\logs\$g.log" -RedirectStandardError "$dev\logs\$g.err"
    $null = $p.Handle   # sem isto o PowerShell 5.1 perde o ExitCode
    [pscustomobject]@{ Name = $g; Proc = $p }
}
$bad = 0
foreach ($r in $run) {
    $r.Proc.WaitForExit()
    if ($r.Proc.ExitCode -ne 0) { $bad = 1; Get-Content "$dev\logs\$($r.Name).log" -Tail 60 }
    '{0}: código {1} | {2}' -f $r.Name, $r.Proc.ExitCode, (Get-Content "$dev\logs\$($r.Name).log" -Tail 1)
}
Remove-Item Env:AUTOCUT_HOME
exit $bad
