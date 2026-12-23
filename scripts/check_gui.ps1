<# Abre o AvinCut.exe empacotado com um vídeo, aciona "Editar automaticamente" por acessibilidade e espera o fim.
   Uso: check_gui.ps1 -Exe <AvinCut.exe> -Video <vídeo> -DataHome <pasta com o modelo instalado> #>
param([string]$Exe, [string]$Video, [string]$DataHome)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"; $env:AUTOCUT_HOME = $DataHome
$p = Start-Process $Exe "`"$Video`"" -PassThru
$all = [Windows.Automation.Condition]::TrueCondition
function Find([string]$rx) {
    $p.Refresh(); if ($p.HasExited -or $p.MainWindowHandle -eq 0) { return }
    $root = [Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
    foreach ($e in $root.FindAll('Descendants', $all)) { if ($e.Current.Name -match $rx) { return $e } }
}
function Wait-For([string]$rx, [int]$s) { $t = Get-Date; while (((Get-Date) - $t).TotalSeconds -lt $s) { $e = Find $rx; if ($e -and $e.Current.IsEnabled) { return $e }; Start-Sleep -Milliseconds 700 } }
$code = 1
$b = Wait-For '^EDITAR AUTOMATICAMENTE$' 60
if ($b) {
    Start-Sleep 1
    $b.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
    $r = Wait-For 'Edi..o pronta' 240
    if ($r) { $r.Current.Name; $code = 0 } else { 'a edição não terminou'; (Find '.*erro.*').Current.Name }
} else { "botão não encontrado: $($p.MainWindowTitle)" }
if (-not $p.HasExited) { $null = $p.CloseMainWindow(); if (-not $p.WaitForExit(4000)) { $p.Kill() } }
exit $code
