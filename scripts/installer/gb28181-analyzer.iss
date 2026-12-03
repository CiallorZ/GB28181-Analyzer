; GB28181 Analyzer — Inno Setup 6 安装脚本
;
; 覆盖安装：同一 AppId 每次发布直接覆盖，不写版本号到安装目录名；
; 程序更新靠“卸载重装”或覆盖安装，不留多份旧版。
; 单用户安装：默认 %LOCALAPPDATA%\Programs\GB28181 Analyzer，
; 无管理员权限要求；标准卸载默认不删用户数据（%LOCALAPPDATA%\
; GB28181 Analyzer\data 与日志），重装后数据还在。
; AppMutex 与桌面壳 main.rs 的命名互斥体同名：程序在跑时
; 安装器会先提示关闭再继续。
;
; 实跑只在 Windows 上：本机（Linux VM）只做静态校验
; （语法/路径/引用文件存在性），见 docs/RELEASE.md §5。
; Inno Setup 6（ISCC.exe）由 scripts/build-installer.ps1 调用。

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppSrc
  ; 默认指向 build-windows.ps1 -StageOnly 的暂存包目录；
  ; build-installer.ps1 总是显式传 /DAppSrc。
  #define AppSrc "..\..\build\windows\stage\GB28181-Analyzer"
#endif

[Setup]
AppId={{0D5B0B2A-C4AA-4B83-B6C6-252393FDF004}
AppName=GB28181 Analyzer
AppVersion={#AppVersion}
AppVerName=GB28181 Analyzer {#AppVersion}
AppPublisher=GB28181 Analyzer
DefaultDirName={localappdata}\Programs\GB28181 Analyzer
DefaultGroupName=GB28181 Analyzer
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
WizardImageFile=wizard-image.bmp
WizardSmallImageFile=wizard-small.bmp
LicenseFile=..\..\LICENSE
OutputDir=..\..\build\windows
OutputBaseFilename=gb28181-analyzer-windows-x64-v{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\GB28181-Analyzer.exe
AppMutex=GB28181AnalyzerSingleInstance
; 发布前如有代码签名证书，取消下面一行的注释并填证书名：
;SignTool=signtool $f

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#AppSrc}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\GB28181 Analyzer"; Filename: "{app}\GB28181-Analyzer.exe"
Name: "{group}\运行日志"; Filename: "{localappdata}\GB28181 Analyzer\logs"
Name: "{group}\卸载 GB28181 Analyzer"; Filename: "{uninstallexe}"
Name: "{autodesktop}\GB28181 Analyzer"; Filename: "{app}\GB28181-Analyzer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\GB28181-Analyzer.exe"; Description: "{cm:LaunchProgram,GB28181 Analyzer}"; Flags: nowait postinstall skipifsilent
