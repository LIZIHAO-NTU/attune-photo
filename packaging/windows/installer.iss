; 从 build.ps1 传入与 attune 一致的版本号。
#define Product "同调 Attune Photo"
#define ExeName "AttunePhoto.exe"
#define PackageDir "..\..\dist\windows\AttunePhoto"

[Setup]
AppId={{DA30DD9C-C6C3-4F71-AE76-C84D419346C3}
AppName={#Product}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\AttunePhoto
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=..\..\assets\icon\attune.ico
UninstallDisplayIcon={app}\{#ExeName}
LicenseFile=..\..\LICENSE
OutputDir=..\..\dist\windows
OutputBaseFilename=AttunePhoto-{#AppVersion}-win-x64-setup
Compression=lzma2
SolidCompression=yes

[Languages]
#if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#elif FileExists(AddBackslash(CompilerPath) + "Languages\SimplifiedChinese.isl")
Name: "zh"; MessagesFile: "compiler:Languages\SimplifiedChinese.isl"
#else
Name: "en"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "在桌面创建快捷方式"; Flags: unchecked

[Files]
Source: "{#PackageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\{#Product}"; Filename: "{app}\{#ExeName}"
Name: "{userdesktop}\{#Product}"; Filename: "{app}\{#ExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#ExeName}"; Description: "启动同调"; Flags: nowait postinstall skipifsilent
