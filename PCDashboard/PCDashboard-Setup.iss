#define AppName "PcDashboard"
#define AppVersion "1.0.0"

[Setup]
AppId={{B72F7E83-2C2D-4B87-A6D3-BF6B0A72D3E1}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Auritra Bose
AppPublisherURL=https://github.com/Arbose25/PCDashboard
AppSupportURL=https://github.com/Arbose25/PCDashboard/releases
DefaultDirName={autopf}\PcDashboard
DefaultGroupName=PcDashboard
SourceDir=..
OutputDir=dist
OutputBaseFilename=PcDashboard_v1.0.0-Setup-Windows-x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=PCDashboard\assets\pcdashboard.ico
UninstallDisplayIcon={app}\PCDashboard.exe
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked
Name: "startup"; Description: "Start PcDashboard when Windows starts"; GroupDescription: "Startup options:"; Flags: unchecked

[Files]
Source: "dist\PCDashboard\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PcDashboard"; Filename: "{app}\PCDashboard.exe"
Name: "{autodesktop}\PcDashboard"; Filename: "{app}\PCDashboard.exe"; Tasks: desktopicon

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
