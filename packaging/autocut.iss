; Instalador por usuário (sem administrador). Compilado por scripts/build_windows.ps1.
#define AppName "AvinCut IA"
#define AppVer "0.1.1-beta"
[Setup]
AppId={{7E0C6B1B-6C0B-4B0E-9C55-2B9F5B3D1A40}
AppName={#AppName}
AppVersion={#AppVer}
AppVerName={#AppName} {#AppVer}
AppPublisher=AvinCut IA
VersionInfoVersion=0.1.1.0
DefaultDirName={autopf}\AvinCut IA
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
SetupIconFile={#Stage}\autocut.ico
UninstallDisplayIcon={app}\AvinCut.exe
OutputDir={#Out}
OutputBaseFilename=AvinCut-IA-{#AppVer}-Setup
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=8
LZMAUseSeparateProcess=yes
WizardStyle=modern
CloseApplications=yes
ChangesAssociations=yes
InfoBeforeFile={#Root}\docs\ANTES_DE_INSTALAR.txt

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#App}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\AvinCut.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\AvinCut.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.autocut"; ValueType: string; ValueData: "AutoCut.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\AutoCut.Project"; ValueType: string; ValueData: "Projeto AvinCut IA"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\AutoCut.Project\DefaultIcon"; ValueType: string; ValueData: "{app}\AvinCut.exe,0"
Root: HKA; Subkey: "Software\Classes\AutoCut.Project\shell\open\command"; ValueType: string; ValueData: """{app}\AvinCut.exe"" ""%1"""

[Run]
Filename: "{app}\AvinCut.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// Vídeos, projetos e exportações nunca são tocados. Modelos e cache só saem se a pessoa confirmar.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then begin
    Data := ExpandConstant('{localappdata}\AutoCutAIStudio');
    if DirExists(Data) then
      if MsgBox('Apagar também os modelos baixados, o cache e as configurações do AvinCut IA?' + #13#10 + #13#10 +
                'Seus vídeos, projetos salvos e exportações não serão apagados.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Data, True, True, True);
  end;
end;
