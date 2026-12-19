; Inno Setup script for the Revon Windows installer. Built by build-installer.ps1,
; which passes /DAppVersion, /DDistDir and /DOutputDir and generates openwith.iss.
; Per-user install (no admin): %LOCALAPPDATA%\Programs\Revon.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F2C1B7E-4D3A-4E8B-9A51-52C3E1A0B7D4}
AppName=Revon
AppVersion={#AppVersion}
AppVerName=Revon {#AppVersion}
AppPublisher=Pledge
AppPublisherURL=https://github.com/suyunpledge/pledge-revon
AppSupportURL=https://github.com/suyunpledge/pledge-revon/issues
DefaultDirName={localappdata}\Programs\Revon
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
#if Ver >= EncodeVer(7, 0, 0)
SetupArchitecture=x64
#endif
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=Revon-Setup-{#AppVersion}
SetupIconFile=..\revon.ico
UninstallDisplayIcon={app}\Revon.exe
UninstallDisplayName=Revon
WizardStyle=modern
Compression=zip/7
SolidCompression=yes
LicenseFile=..\..\..\LICENSE
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "openwith"; Description: "Add Revon to ""Open with"" for code and text files, and ""Open with Revon"" for folders"; GroupDescription: "Explorer:"

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Source files removed in a newer version must not linger in app\.
Type: filesandordirs; Name: "{app}\app"
; Replace private runtimes as a unit, including obsolete Python DLLs and TS libraries.
Type: filesandordirs; Name: "{app}\runtimes"

[Icons]
#define TaskbarAppId "Pledge.Revon.Desktop"
Name: "{autoprograms}\Revon"; Filename: "{app}\Revon.exe"; WorkingDir: "{app}"; AppUserModelID: "{#TaskbarAppId}"
Name: "{autodesktop}\Revon"; Filename: "{app}\Revon.exe"; WorkingDir: "{app}"; AppUserModelID: "{#TaskbarAppId}"; Tasks: desktopicon

[Registry]
; Revon creates this per-user value only when login startup is enabled in the desktop.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Revon"; Flags: dontcreatekey uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\Applications\Revon.exe"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "Revon"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\Revon.exe\DefaultIcon"; ValueType: string; ValueData: """{app}\Revon.exe"",0"; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Applications\Revon.exe\shell\open\command"; ValueType: string; ValueData: """{app}\Revon.exe"" ""%1"""; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Revon"; ValueType: string; ValueData: "Open with Revon"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Revon"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\Revon.exe"",0"; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Revon\command"; ValueType: string; ValueData: """{app}\Revon.exe"" ""%V"""; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Revon"; ValueType: string; ValueData: "Open with Revon"; Flags: uninsdeletekey; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Revon"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\Revon.exe"",0"; Tasks: openwith
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Revon\command"; ValueType: string; ValueData: """{app}\Revon.exe"" ""%V"""; Tasks: openwith
#include "openwith.iss"

[Run]
; WebView2 Fixed 120+ requires AppContainer read/execute access on Windows 10 only.
Filename: "{sys}\icacls.exe"; Parameters: """{app}\app\sagix\webview2"" /grant *S-1-15-2-2:(OI)(CI)(RX) *S-1-15-2-1:(OI)(CI)(RX)"; OnlyBelowVersion: 10.0.22000; Flags: runhidden
Filename: "{app}\revon-python.exe"; Parameters: "-m qt_frontend.chart_fonts"; StatusMsg: "Indexing installed chart fonts..."; Flags: runhidden runasoriginaluser
Filename: "{app}\Revon.exe"; Description: "Launch Revon"; Flags: nowait postinstall skipifsilent
