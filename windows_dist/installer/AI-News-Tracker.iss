; Inno Setup installer script
; Compile with Inno Setup Compiler

#define MyAppName "AI News Tracker"
#define MyAppVersion "1.0.15"
#define MyAppPublisher "AI News"
#define MyAppExeName "AI-News-Tracker.exe"

[Setup]
AppId={{C2F4F61E-2F43-4A6E-8D74-6C0530D5D2A5}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\..\release
OutputBaseFilename=AI-News-Tracker-Setup-1.0.15
SetupIconFile=..\assets\ai_news_logo.ico
LicenseFile=DISCLAIMER_CN.txt
Compression=lzma
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\..\dist\AI-News-Tracker\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent
