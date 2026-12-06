; Установщик программы «Нормоконтроль» (Inno Setup 6).
; Перед компиляцией соберите программу: python packaging\build.py installed
; Компиляция: iscc /DAppVersion=0.5 packaging\installer.iss  →  dist\Normokontrol-Setup-0.5.exe
;
; Установленная версия хранит историю проверок, свои шаблоны и настройки в
; %APPDATA%\DocxChecker — они сохраняются после перезагрузки компьютера и обновления программы.

#ifndef AppVersion
  #define AppVersion "0.5"
#endif
#define AppName "Нормоконтроль"
#define AppPublisher "ESKA"
#define AppExeName "Normokontrol.exe"

[Setup]
AppId={{AC637686-6B71-4FC2-91C3-93C4C524AB63}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoCompany={#AppPublisher}
VersionInfoProductName={#AppName}
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppPublisher}\Normokontrol
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=Normokontrol-Setup-{#AppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Normokontrol\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Удалить {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
