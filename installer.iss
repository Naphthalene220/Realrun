#define MyAppName "RealRun"
#ifndef MyBuildDir
  #define MyBuildDir "dist\iOSRealRun"
#endif
#ifndef MyInstallerDir
  #define MyInstallerDir "dist\installer"
#endif
#define MyAppVersion GetStringFileInfo(MyBuildDir + "\iOSRealRun.exe", "ProductVersion")
#define MyAppPublisher "RealRun"
#define MyAppExeName "iOSRealRun.exe"

[Setup]
AppId={{8DB6C5C5-4F4D-4AA8-AF5A-2EAA4A153C5F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\iOSRealRun
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
SetupIconFile=assets\RealRun.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir={#MyInstallerDir}
OutputBaseFilename=iOS-RealRun-Setup
Compression=lzma
SolidCompression=yes
PrivilegesRequired=lowest
; v1.5.0 passes /DIR without a scope. Inno only honors UsePreviousPrivileges
; with the dialog override, which also permits /CURRENTUSER and /ALLUSERS.
PrivilegesRequiredOverridesAllowed=dialog
UsePreviousPrivileges=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
AppMutex=Local\iOSRealRunGui
CloseApplications=no

[Messages]
SetupWindowTitle=安装 %1
PrivilegesRequiredOverrideTitle=安装 RealRun
PrivilegesRequiredOverrideInstruction=谁可以使用 RealRun？
PrivilegesRequiredOverrideText1=可以为所有用户安装 %1（需要管理员权限），也可以仅为当前用户安装。
PrivilegesRequiredOverrideText2=可以仅为当前用户安装 %1，也可以为所有用户安装（需要管理员权限）。
PrivilegesRequiredOverrideAllUsers=为所有用户安装(&A)
PrivilegesRequiredOverrideAllUsersRecommended=为所有用户安装（推荐）(&A)
PrivilegesRequiredOverrideCurrentUser=仅为当前用户安装(&M)
PrivilegesRequiredOverrideCurrentUserRecommended=仅为当前用户安装（推荐）(&M)
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
ButtonWizardBrowse=浏览(&R)...
WizardSelectDir=安装位置
SelectDirDesc=选择 [name] 的安装位置
SelectDirLabel3=[name] 将安装到以下文件夹。
SelectDirBrowseLabel=点击「下一步」继续，或点击「浏览」更改安装位置。
DiskSpaceMBLabel=至少需要 [mb] MB 的可用空间。
WizardSelectTasks=选择功能
SelectTasksDesc=按需启用 Android 虚拟手机
SelectTasksLabel2=默认支持 iPhone 和 iPad。Android 需要另行准备 SDK，稍后也可以在设置中开启。升级时保留原有偏好。
WizardReady=准备安装
ReadyLabel1=即将在这台电脑上安装 [name]。
ReadyLabel2a=点击「安装」继续，或点击「上一步」更改选项。
ReadyMemoDir=安装位置
ReadyMemoTasks=附加选项
WizardPreparing=正在准备安装
WizardInstalling=正在安装
InstallingLabel=正在将 [name] 安装到这台电脑上。
StatusExtractFiles=正在解压文件…
StatusCreateIcons=正在创建快捷方式…
FinishedHeadingLabel=[name] 已安装
FinishedLabel=现在可以从桌面或开始菜单打开 [name]。
FinishedLabelNoIcons=已完成 [name] 安装。

[Tasks]
Name: "android"; Description: "启用 Android 虚拟手机（可选）"; Flags: unchecked
Name: "desktopicon"; Description: "创建桌面快捷方式"

[Files]
Source: "{#MyBuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[INI]
Filename: "{app}\RealRun.ini"; Section: "Features"; Key: "Android"; String: "1"; Tasks: android
Filename: "{app}\RealRun.ini"; Section: "Features"; Key: "Android"; String: "0"; Tasks: not android

[UninstallDelete]
Type: files; Name: "{app}\RealRun.ini"

[Icons]
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动 RealRun"; Flags: nowait postinstall skipifsilent
