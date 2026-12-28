#define AppName "PC Dashboard (Beta)"
#define AppVersion "1.0.0"

[Setup]
AppId={{B72F7E83-2C2D-4B87-A6D3-BF6B0A72D3E1}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=PC Dashboard
DefaultDirName={autopf}\PCDashboardBeta
DefaultGroupName=PC Dashboard V2
SourceDir=..
OutputDir=dist
OutputBaseFilename=PCDashboard-Beta-v1.0.0-Setup-Windows-x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\PCDashboard.exe
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "dist\PCDashboard\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PC Dashboard"; Filename: "{app}\PCDashboard.exe"
Name: "{autodesktop}\PC Dashboard"; Filename: "{app}\PCDashboard.exe"; Tasks: desktopicon
