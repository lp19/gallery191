; Inno Setup: ISCC /DMyAppVersion=2.0.0 packaging\installer.iss   (exige primeiro: pyinstaller packaging\iphone_fotos.spec)
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#define MyAppName "gallery191"

[Setup]
AppId={{6B1B0F4E-2C55-4D0A-9A53-7E1F0C9D3A11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=..\dist
OutputBaseFilename=gallery191-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
UninstallDisplayIcon={app}\gallery191.exe
SetupIconFile=gallery191.ico
WizardStyle=modern

[Languages]
Name: "portuguese"; MessagesFile: "compiler:Languages\Portuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho no ambiente de trabalho"; Flags: unchecked

[Files]
Source: "..\dist\gallery191\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\gallery191.exe"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\gallery191.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\gallery191.exe"; Description: "Abrir o {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
{ A comunicação USB com o iPhone precisa do serviço da Apple (vem com o iTunes ou com a app "Apple Devices").
  Não o podemos incluir aqui (licença da Apple), por isso avisa-se e oferece-se a instalação. Não bloqueia. }
function AppleServiceInstalled(): Boolean;
begin
  Result := RegKeyExists(HKLM, 'SYSTEM\CurrentControlSet\Services\Apple Mobile Device Service');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ErrCode: Integer;
begin
  if (CurStep = ssPostInstall) and (not AppleServiceInstalled()) and (not WizardSilent()) then
    if MsgBox('Para falar com o iPhone por USB, o Windows precisa da app "Apple Devices" (Microsoft Store) ' +
              'ou do iTunes.' + #13#10 + #13#10 + 'Não foi encontrado o serviço da Apple. ' +
              'Queres abrir a Microsoft Store para instalar o "Apple Devices"?',
              mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', 'ms-windows-store://search/?query=Apple%20Devices', '', '', SW_SHOWNORMAL, ewNoWait, ErrCode);
end;
