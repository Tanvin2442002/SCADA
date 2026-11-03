; Inno Setup script for the Wind Turbine SCADA HMI.
; Compiling this produces ONE file: Output\WindTurbineSCADA-Setup.exe
; Give that single setup.exe to any Windows machine. Running it installs the
; app, a settings.ini (editable), this README, and Start-menu/desktop shortcuts.
; No Python is needed on the target machine.
;
; Build it with build.ps1 (recommended) or by opening this file in Inno Setup.

#define MyAppName    "Wind Turbine SCADA HMI"
#define MyAppVersion "1.0"
#define MyAppExe     "WindTurbineSCADA.exe"

[Setup]
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\WindTurbineSCADA
DefaultGroupName=Wind Turbine SCADA
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=WindTurbineSCADA-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
; Installing into Program Files needs admin; the wizard will prompt (UAC).
PrivilegesRequired=admin

[Files]
; The whole PyInstaller one-folder build (exe + its bundled libraries).
Source: "..\dist\WindTurbineSCADA\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs
; Editable settings. 'onlyifdoesntexist' => a later re-install never overwrites
; the IPs the operator has already set.
Source: "..\settings.ini"; DestDir: "{app}"; Flags: onlyifdoesntexist
; End-user readme (offered at the end of setup).
Source: "README.txt"; DestDir: "{app}"; Flags: isreadme

[Icons]
Name: "{group}\Wind Turbine SCADA";              Filename: "{app}\{#MyAppExe}"
Name: "{group}\Edit PLC Settings (settings.ini)"; Filename: "notepad.exe"; Parameters: """{app}\settings.ini"""
Name: "{group}\Read Me";                          Filename: "{app}\README.txt"
Name: "{group}\Uninstall Wind Turbine SCADA";     Filename: "{uninstallexe}"
Name: "{autodesktop}\Wind Turbine SCADA";         Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
; Offer to open the settings file right after install so IPs get set first.
Filename: "notepad.exe"; Parameters: """{app}\settings.ini"""; Description: "Edit PLC IP addresses now (settings.ini)"; Flags: postinstall skipifsilent
Filename: "{app}\{#MyAppExe}"; Description: "Launch Wind Turbine SCADA"; Flags: nowait postinstall skipifsilent
