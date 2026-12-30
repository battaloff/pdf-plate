; Установщик «PDF на пластину». Собирается через python app/build.py --setup
; Ставится в профиль пользователя, права администратора не нужны, поэтому обновление проходит без вопросов.
#ifndef PlateVer
  #error Укажите /DPlateVer=номер
#endif
[Setup]
AppId={{6B1F6C1E-3C0B-4B7E-9E0B-5D1D7A2C41F8}
AppName=PDF на пластину
AppVersion={#PlateVer}
AppVerName=PDF на пластину {#PlateVer}
AppPublisher=Politext Design
VersionInfoVersion={#PlateVer}
DefaultDirName={autopf}\PDF-plate
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=PDF-plate-setup
SetupIconFile=..\app\assets\icon.ico
UninstallDisplayIcon={app}\PDF-plate.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
MinVersion=10.0

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; библиотеки прошлой версии, чтобы не смешивались с новыми
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\PDF-plate\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\PDF на пластину"; Filename: "{app}\PDF-plate.exe"
Name: "{autodesktop}\PDF на пластину"; Filename: "{app}\PDF-plate.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PDF-plate.exe"; Description: "{cm:LaunchProgram,PDF на пластину}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\PDF-plate.exe"; Flags: nowait; Check: Relaunch

[UninstallRun]
; программа может висеть в трее, перед удалением её надо закрыть
Filename: "{app}\PDF-plate.exe"; Parameters: "--quit"; RunOnceId: "QuitApp"; Flags: runhidden

[Registry]
; автозапуск включает сам пользователь в меню трея, здесь он только убирается при удалении
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "PDF-plate"; Flags: uninsdeletevalue dontcreatekey

[Code]
function Relaunch: Boolean;
var i: Integer;
begin
  Result := False;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/RELAUNCH') = 0 then Result := True;
end;
