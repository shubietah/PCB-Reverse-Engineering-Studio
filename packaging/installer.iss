; Inno Setup 6 script: per-user install, no administrator rights, Start menu entry, uninstaller.
; Built by packaging/build.py, which passes AppVersion, SourceDir, OutputDir and IconFile.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
[Setup]
AppId={{6E0F3E1C-6C2B-4C51-9F73-5B0E6D3C2A71}
AppName=PCB Reverse Engineering Studio
AppVersion={#AppVersion}
AppPublisher=PCB Reverse Engineering Studio contributors
AppPublisherURL=https://github.com/shubietah/PCB-Reverse-Engineering-Studio
DefaultDirName={localappdata}\Programs\PCB Studio
DefaultGroupName=PCB Reverse Engineering Studio
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=PCB-Studio-{#AppVersion}-windows-x64-setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\pcb-studio.exe
LicenseFile={#SourceDir}\_internal\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\PCB Reverse Engineering Studio"; Filename: "{app}\pcb-studio.exe"
Name: "{group}\Uninstall PCB Reverse Engineering Studio"; Filename: "{uninstallexe}"
Name: "{userdesktop}\PCB Reverse Engineering Studio"; Filename: "{app}\pcb-studio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\pcb-studio.exe"; Description: "Start PCB Reverse Engineering Studio"; Flags: nowait postinstall skipifsilent
