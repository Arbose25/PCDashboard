#define AppName "PC Dashboard V2"
#define AppVersion "2.1.0"

[Setup]
AppId={{B72F7E83-2C2D-4B87-A6D3-BF6B0A72D3E1}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Auritra Bose
DefaultDirName={autopf}\PCDashboardV2
DefaultGroupName=PC Dashboard V2
SourceDir=..
OutputDir=dist
OutputBaseFilename=PCDashboard-V2-Setup-Windows-x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\PCDashboard.exe
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked
Name: "startup"; Description: "Start PC Dashboard when Windows starts"; GroupDescription: "Startup options:"; Flags: unchecked

[Files]
Source: "dist\PCDashboard\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PC Dashboard"; Filename: "{app}\PCDashboard.exe"
Name: "{autodesktop}\PC Dashboard"; Filename: "{app}\PCDashboard.exe"; Tasks: desktopicon

[Run]
Filename: "schtasks.exe"; Parameters: "/Create /TN ""PCDashboardAutoStart"" /TR """"""{app}\PCDashboard.exe"""" --autostart"" /SC ONLOGON /RL HIGHEST /F"; Flags: runhidden waituntilterminated; Tasks: startup

[UninstallRun]
Filename: "schtasks.exe"; Parameters: "/Delete /TN ""PCDashboardAutoStart"" /F"; Flags: runhidden waituntilterminated; RunOnceId: "RemovePCDashboardAutoStart"

[UninstallDelete]
Type: files; Name: "{app}\.installed"
Type: files; Name: "{app}\settings.json"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    SaveStringToFile(ExpandConstant('{app}\.installed'), 'installed=1' + #13#10, False);
  end;
end;
