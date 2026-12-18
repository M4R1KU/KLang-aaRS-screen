; Inno Setup 6 script of the Windows installer. Built by packaging/build.ps1 from the folder PyInstaller made (build/dist/klang-aars-screen);
; compile by hand with: ISCC.exe /DAppVersion=0.1.0 packaging\installer.iss
; It installs for the current user only (no administrator needed), into %LOCALAPPDATA%\Programs. The settings (config.json), the data folder and the user folder
; are never touched by the installer or the uninstaller: they belong to the user, and a newer version finds them where they are.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "KLang aaRS Screen"
#define AppExe "KLang aaRS Screen.exe"

[Setup]
AppId={{6D0F3B1E-5C0A-4E57-9B66-AA52E1C4D7A1}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=KLang lab
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\build\installer
OutputBaseFilename=KLang-aaRS-Screen-setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=icon.ico
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\build\dist\klang-aars-screen\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
; the app opens in its own window; closing the window stops the server
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{userdocs}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{userdocs}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName}"; WorkingDir: "{userdocs}"; Flags: nowait postinstall skipifsilent

[Code]
// The app's window is Microsoft Edge WebView2 (the "Evergreen" runtime). It comes with Windows 11 and current Windows 10; where it is missing the setup downloads Microsoft's
// small bootstrapper and runs it (it installs for this user when the setup is not elevated). Without a network it says so and carries on: the app then tells the user how to get the runtime.
const
  WebView2Client = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2Url = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703';
  WebView2Setup = 'MicrosoftEdgeWebview2Setup.exe';

var
  DownloadPage: TDownloadWizardPage;
  WebView2Downloaded: Boolean;

function WebView2Version(Root: Integer; const Key: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

function WebView2Installed: Boolean;
begin
  Result := WebView2Version(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2Client)
         or WebView2Version(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2Client)
         or WebView2Version(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WebView2Client);
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing), SetupMessage(msgPreparingDesc), nil);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if WebView2Installed then
    Exit;
  DownloadPage.Clear;
  DownloadPage.Add(WebView2Url, WebView2Setup, '');
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
      WebView2Downloaded := True;
    except
      SuppressibleMsgBox('The Microsoft Edge WebView2 runtime that the app opens its window with is not installed, and it could not be downloaded (' + GetExceptionMessage + ').' + #13#10 +
        'Install it from ' + WebView2Url + ' to use the app; the setup goes on.', mbError, MB_OK, IDOK);
    end;
  finally
    DownloadPage.Hide;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if (CurStep = ssPostInstall) and WebView2Downloaded and not WebView2Installed then
    Exec(ExpandConstant('{tmp}\') + WebView2Setup, '/silent /install', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
end;
