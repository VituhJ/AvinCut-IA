<# Instala, usa e desinstala o AutoCut de verdade, no usuário atual, e confere o que sobra.
   Recusa rodar se já houver uma instalação ou dados do AutoCut. #>
param([string]$Setup, [string]$Video, [string]$Project, [string]$Report)
$ErrorActionPreference = 'Continue'
$app = "$env:LOCALAPPDATA\Programs\AutoCut AI Studio"; $data = "$env:LOCALAPPDATA\AutoCutAIStudio"
$lnk = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\AutoCut AI Studio.lnk"
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{7E0C6B1B-6C0B-4B0E-9C55-2B9F5B3D1A40}_is1'
$r = [ordered]@{}
function Save { $r | ConvertTo-Json -Depth 4 | Out-File $Report -Encoding utf8 }
if ((Test-Path $app) -or (Test-Path $data)) { $r.abortado = 'já existe instalação ou dados'; Save; exit 1 }
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"   # sem Python nem FFmpeg do sistema
$orig = (Get-FileHash $Video).Hash
$t = Get-Date
$p = Start-Process $Setup '/VERYSILENT /CURRENTUSER /NORESTART /SUPPRESSMSGBOXES' -Wait -PassThru
$r.instalar_codigo = $p.ExitCode; $r.instalar_s = [math]::Round(((Get-Date) - $t).TotalSeconds, 1)
$r.arquivos = @(Get-ChildItem $app -Recurse -File).Count
$r.atalho = Test-Path $lnk; $r.registro_desinstalar = Test-Path $key
$r.associacao = (Get-ItemProperty 'HKCU:\Software\Classes\AutoCut.Project\shell\open\command' -ErrorAction SilentlyContinue).'(default)'
$r.versao = (& "$app\autocut-cli.exe" --version | Out-String).Trim()
$out = Join-Path (Split-Path $Report) 'instalado'
& "$app\autocut-cli.exe" edit $Video --preset gaming --res 720 --out $out > "$Report.cli.log" 2>&1
$r.editar_codigo = $LASTEXITCODE
$r.exportados = @(Get-ChildItem $out -Filter *.mp4 -ErrorAction SilentlyContinue | ForEach-Object { "$($_.Name) $($_.Length)" })
foreach ($c in @(@('atalho', $lnk), @('projeto', $Project))) {
    Start-Process $c[1]; Start-Sleep 7
    $w = Get-Process AutoCut -ErrorAction SilentlyContinue | Where-Object MainWindowTitle | Select-Object -First 1
    $r["janela_$($c[0])"] = "$($w.MainWindowTitle)"; $r["caminho_$($c[0])"] = "$($w.Path)"
    if ($w) { $null = $w.CloseMainWindow(); $r["fechou_$($c[0])"] = $w.WaitForExit(8000); if (-not $w.HasExited) { $w.Kill() } }
}
$p = Start-Process "$app\unins000.exe" '/VERYSILENT /NORESTART /SUPPRESSMSGBOXES' -Wait -PassThru
Start-Sleep 3
$r.desinstalar_codigo = $p.ExitCode; $r.pasta_restou = Test-Path $app; $r.atalho_restou = Test-Path $lnk; $r.registro_restou = Test-Path $key
$r.associacao_restou = Test-Path 'HKCU:\Software\Classes\AutoCut.Project'
$r.dados_mantidos = Test-Path $data; $r.projeto_mantido = Test-Path $Project; $r.exportacao_mantida = @(Get-ChildItem $out -Filter *.mp4).Count -gt 0
$r.original_intacto = (Get-FileHash $Video).Hash -eq $orig
Save
