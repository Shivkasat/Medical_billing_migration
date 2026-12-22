; Medverse_Setup.exe (local-first step S3c). Inno Setup 6.x. WINDOWS: NOT BUILT, NOT RUN in the assistant's sandbox.
; Build: installer\build_installer.ps1 (it passes the /D values below).
;   /DAppVersion=1.0.0  /DServiceDist=<Nuitka dist of medverse_service, with frontend\ inside>  /DLauncherDist=<Nuitka dist of medverse_launcher>
;   /DPgDist=<PostgreSQL 16 folder with bin\>  /DWinSwExe=<WinSW-x64.exe>  /DRepoRoot=<repo folder>  /DOutDir=<folder>
;   S6c: /DUpdaterDist=<Nuitka dist of medverse_updater>  /DUpdateBaseUrl=https://downloads.example.com  /DTrustedThumbprints=<40 hex[;40 hex]>  /DUpdateChannel=stable
;        (the compile STOPS without UpdaterDist, UpdateBaseUrl, or with an empty TrustedThumbprints: an updater that trusts nobody would refuse every update)
; ONE file, two jobs: fresh install (wizard) and UPGRADE (an existing <ProgramData>\Medverse\config\install.json is found: wizard skipped,
; mode / licence / data kept, service stopped, program files replaced, service started).
;
; Silent switches (all optional): /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="C:\temp\setup.log"
;   /MODE=single|lan_server|lan_client|sync     /SERVER=https://SHOP-PC:8443 (client)    /DEVICE="Counter 1" (sync)    /PAIRFILE=C:\temp\code.txt (sync; a FILE, never the code itself)
;   Upgrade by the updater (S6b):  Medverse_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPGRADE /LOG="..."   (refuses to run if there is nothing to upgrade)
; Uninstall: unins000.exe /VERYSILENT keeps the shop data. Only /REMOVEDATA=1 (or the ticked box in the normal uninstaller) deletes it.

#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif
#ifndef OutDir
  #define OutDir "Output"
#endif
#define AppName "Medivere"

; ---- S6c: the updater is part of every installer (D21). The compile refuses to produce one that cannot update.
#ifndef UpdaterDist
  #error UpdaterDist is required: the Nuitka folder of medverse_updater (installer\build_installer.ps1 -UpdaterDist)
#endif
#ifndef UpdateBaseUrl
  #error UpdateBaseUrl is required: the https address of the release downloads (installer\build_installer.ps1 -UpdateBaseUrl)
#endif
#ifndef TrustedThumbprints
  #define TrustedThumbprints ""
#endif
#if TrustedThumbprints == ""
  #error TrustedThumbprints is empty: pass the thumbprint(s) of your code signing certificate (installer\build_installer.ps1 -TrustedThumbprints)
#endif
#ifndef LicenseServerUrl
  #error LicenseServerUrl is required: the address your customers' app activates against (installer\build_installer.ps1 -LicenseServerUrl)
#endif
#ifndef UpdateChannel
  #define UpdateChannel "stable"
#endif
#ifndef UpdateKeysFile
  #define UpdateKeysFile RepoRoot + "\release\keys\update_public_keys.json"
#endif

[Setup]
AppId={{6E1C3B0A-5B7D-4C58-9D2A-3F1D5C8A7E41}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppName}
DefaultDirName={autopf}\Medverse
DefaultGroupName=Medverse
DisableProgramGroupPage=yes
DisableDirPage=auto
UsePreviousAppDir=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=Medverse_Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupIconFile={#RepoRoot}\installer\branding\medverse.ico
UninstallDisplayIcon={app}\launcher\medverse_launcher.exe
SetupLogging=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayName={#AppName}
UninstallFilesDir={app}\uninstall
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Dirs]
Name: "{app}\tools"

[Files]
Source: "{#RepoRoot}\installer\service_setup.ps1"; DestName: "service_setup_upgrade.ps1"; Flags: dontcopy noencryption
; every install type: the launcher (the program the shop owner double-clicks) and the installer helper files
Source: "{#LauncherDist}\*"; DestDir: "{app}\launcher"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#RepoRoot}\installer\service_setup.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "{#RepoRoot}\installer\trust_lan_certificate.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "{#RepoRoot}\backend\scripts\service\medverse-service-installed.xml.template"; DestDir: "{app}\tools"; Flags: ignoreversion
; S6c: the updater program and the PUBLIC update key. Installed for every type (a LAN client gets the files but no updater.json, no shortcut, no schedule: it is inert there).
; It is never started from this folder for an update: `apply` copies itself to <home>\updates\runner first, so this folder can be replaced by the next upgrade (D21 A).
Source: "{#UpdaterDist}\*"; DestDir: "{app}\updater"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#UpdateKeysFile}"; DestDir: "{app}\updater"; Flags: ignoreversion
; ONLY a PC that has a database (single / lan_server / sync). A LAN CLIENT gets none of these: no backend, no PostgreSQL.
Source: "{#ServiceDist}\*"; DestDir: "{app}\service"; Flags: recursesubdirs createallsubdirs ignoreversion; Check: HasBackend
Source: "{#PgDist}\*"; DestDir: "{app}\pgsql"; Flags: recursesubdirs createallsubdirs ignoreversion; Check: HasBackend
Source: "{#WinSwExe}"; DestDir: "{app}\winsw"; DestName: "WinSW-x64.exe"; Flags: ignoreversion; Check: HasBackend

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\launcher\medverse_launcher.exe"; Parameters: "{code:LauncherArgs}"; WorkingDir: "{app}\launcher"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\launcher\medverse_launcher.exe"; Parameters: "{code:LauncherArgs}"; WorkingDir: "{app}\launcher"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
; S6c: "Check for updates" (a PC with a database only). Asks for administrator rights (UAC), checks, shows the release notes, asks "install now?". Never silent.
Name: "{group}\Check for updates"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command ""Start-Process -Verb RunAs -FilePath '{app}\updater\medverse_updater.exe' -ArgumentList 'update','--pause'"""; WorkingDir: "{sys}"; Comment: "Look for a new version of Medverse"; Check: HasBackend

[Tasks]
; S6c, optional, OFF by default (a silent install turns it on with /TASKS="schedcheck"). The task runs `check` ONLY: it never installs anything (D20 G, D21 D).
Name: "schedcheck"; Description: "Look for new versions of Medverse once a day (it only checks and tells you inside Medverse; it never installs by itself)"; Flags: unchecked; Check: HasBackend

[Run]
; Opens Medverse on the first screen (activation). Not run by a silent install.
Filename: "{app}\launcher\medverse_launcher.exe"; Parameters: "{code:LauncherArgs}"; Description: "Open {#AppName} now"; Flags: postinstall nowait skipifsilent; Check: CanLaunchAfterSetup
; S6c: the daily check (only when the task was chosen). 13:00 local time, as SYSTEM, `check` only. An existing task is replaced (/F); an upgrade without the task chosen leaves it alone.
Filename: "{sys}\schtasks.exe"; Parameters: "/Create /F /TN ""Medverse\Check for updates"" /SC DAILY /ST 13:00 /RU SYSTEM /RL HIGHEST /TR ""\""{app}\updater\medverse_updater.exe\"" check"""; Flags: runhidden waituntilterminated; Tasks: schedcheck; Check: HasBackend; StatusMsg: "Scheduling the daily update check..."

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\tools\trust_lan_certificate.ps1"" -Action remove -Home ""{commonappdata}\Medverse"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveLocalLanTrust"
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /F /TN ""Medverse\Check for updates"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveUpdateCheck"
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\tools\service_setup.ps1"" -Action uninstall -Home ""{commonappdata}\Medverse"" -AppDir ""{app}"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveService"

[Code]
const
  MarkerRel = '\Medverse\config\install.json';

var
  UpgradeMode: Boolean;
  SetupFailureCode: Integer;
  Mode: string;
  ModePage: TInputOptionWizardPage;
  ServerPage: TInputQueryWizardPage;
  SyncPage: TInputQueryWizardPage;
  ServerUrl, DeviceName, PairFile: string;
  RemoveDataBox: TNewCheckBox;

function GetCustomSetupExitCode: Integer;
begin
  Result := SetupFailureCode;
end;

function DataRoot: string;
begin
  Result := ExpandConstant('{commonappdata}\Medverse');
end;

function MarkerPath: string;
begin
  Result := ExpandConstant('{commonappdata}') + MarkerRel;
end;

function ReadMarkerValue(const Key: string): string;
var
  Text: AnsiString;
  P, Q: Integer;
  S, Needle: string;
begin
  Result := '';
  if not LoadStringFromFile(MarkerPath, Text) then Exit;
  S := string(Text);
  Needle := '"' + Key + '": "';
  P := Pos(Needle, S);
  if P = 0 then Exit;
  S := Copy(S, P + Length(Needle), 200);
  Q := Pos('"', S);
  if Q > 0 then Result := Copy(S, 1, Q - 1);
end;

function HasSwitch(const Name: string): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/' + Name) = 0 then Result := True;
end;

function WithScheme(const Url: string): string;
begin
  Result := Trim(Url);
  if (Result <> '') and (Pos('://', Result) = 0) then Result := 'https://' + Result;
end;

function HasBackend: Boolean;
begin
  Result := (Mode = 'single') or (Mode = 'lan_server') or (Mode = 'sync');
end;

function IsClient: Boolean;
begin
  Result := Mode = 'lan_client';
end;

function LauncherArgs(Param: string): string;
begin
  if IsClient then
  begin
    Result := '--lan-client';
    if ServerUrl <> '' then Result := Result + ' --url "' + ServerUrl + '"';
  end
  else if Mode = 'lan_server' then Result := '--url https://127.0.0.1:8443'
  else Result := '';
end;

function CmdLineValue(const Name: string): string;
begin
  Result := ExpandConstant('{param:' + Name + '|}');
end;

function InitializeSetup: Boolean;
var
  Found: string;
begin
  Result := True;
  UpgradeMode := FileExists(MarkerPath);
  if UpgradeMode then
  begin
    Found := ReadMarkerValue('mode');
    if Found = '' then
    begin
      MsgBox('A Medverse installation was found on this PC but its settings file cannot be read. Nothing was changed. Please contact your vendor.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    Mode := Found;           // the chosen mode is kept (also when /MODE= is passed: it is ignored on an upgrade)
    ServerUrl := ReadMarkerValue('server_url');
  end
  else
  begin
    Mode := LowerCase(CmdLineValue('MODE'));
#if GetEnv("MEDVERSE_DESKTOP_LAUNCH_ONLY") == "1"
    if Mode = 'sync' then
    begin
      Log('Cloud Sync is unavailable in this desktop pilot.');
      Result := False;
      Exit;
    end;
#endif
    if HasSwitch('UPGRADE') then
    begin
      Log('UPGRADE was requested but there is no installation (no install.json). Refusing.');
      if not WizardSilent then MsgBox('There is no Medverse installation on this PC to upgrade.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure InitializeWizard;
begin
  ModePage := CreateInputOptionPage(wpWelcome, 'Install type', 'How will this PC be used?',
    'Choose one. It cannot be changed later without uninstalling first (your data is kept).', True, False);
  ModePage.Add('Single PC: one computer does the billing');
  ModePage.Add('LAN Server: this PC keeps the data, other PCs in the shop connect to it');
  ModePage.Add('LAN Client: this PC connects to the shop server (no database is installed here)');
#if GetEnv("MEDVERSE_DESKTOP_LAUNCH_ONLY") != "1"
  ModePage.Add('Cloud Sync: an independent PC that also syncs with the cloud');
#endif
  ModePage.SelectedValueIndex := 0;

  ServerPage := CreateInputQueryPage(ModePage.ID, 'Shop server', 'Which PC is the Medverse server?',
    'Enter the name or IP address of the server PC, for example https://SHOP-PC:8443');
  ServerPage.Add('Server address:', False);

  SyncPage := CreateInputQueryPage(ServerPage.ID, 'Cloud Sync', 'Name this PC',
    'The device name is shown in the cloud. The pairing code comes from your vendor or the Medverse cloud account.');
  SyncPage.Add('Device name:', False);
  SyncPage.Add('Pairing code:', True);
end;

function ModeFromPage: string;
begin
  case ModePage.SelectedValueIndex of
    1: Result := 'lan_server';
    2: Result := 'lan_client';
    3: Result := 'sync';
  else Result := 'single';
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if UpgradeMode then
  begin
    // upgrade: no wizard questions at all
    Result := (PageID = ModePage.ID) or (PageID = ServerPage.ID) or (PageID = SyncPage.ID) or (PageID = wpSelectDir) or (PageID = wpSelectTasks);
    Exit;
  end;
  if WizardSilent then Exit;
  if PageID = ServerPage.ID then Result := ModeFromPage <> 'lan_client';
  if PageID = SyncPage.ID then Result := ModeFromPage <> 'sync';
end;

function ValidDeviceName(Value: string): Boolean;
var I: Integer;
begin
  Result := False;
  if (Length(Value) < 2) or (Length(Value) > 60) then Exit;
  if Pos(Value[1], 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789') = 0 then Exit;
  for I := 1 to Length(Value) do
    if Pos(Value[I], 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 _.-') = 0 then Exit;
  Result := True;
end;

function ValidPairingCode(Value: string): Boolean;
var I: Integer;
begin
  Result := False;
  if (Length(Value) < 6) or (Length(Value) > 64) then Exit;
  for I := 1 to Length(Value) do
    if (Ord(Value[I]) <= 32) or (Ord(Value[I]) = 133) or (Ord(Value[I]) = 160) or
       (Ord(Value[I]) = 5760) or ((Ord(Value[I]) >= 8192) and (Ord(Value[I]) <= 8202)) or
       (Ord(Value[I]) = 8232) or (Ord(Value[I]) = 8233) or (Ord(Value[I]) = 8239) or
       (Ord(Value[I]) = 8287) or (Ord(Value[I]) = 12288) then Exit;
  Result := True;
end;

function CanLaunchAfterSetup: Boolean;
begin
  Result := SetupFailureCode = 0;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if UpgradeMode or WizardSilent then Exit;
  if CurPageID = ModePage.ID then Mode := ModeFromPage;
  if CurPageID = ServerPage.ID then
  begin
    ServerUrl := WithScheme(ServerPage.Values[0]);
    if (ServerUrl = '') or (Pos(' ', ServerUrl) > 0) or (Pos('@', ServerUrl) > 0) then
    begin
      MsgBox('Enter the server address without spaces, for example https://SHOP-PC:8443', mbError, MB_OK);
      Result := False;
    end;
  end;
  if CurPageID = SyncPage.ID then
  begin
    DeviceName := Trim(SyncPage.Values[0]);
    if (not ValidDeviceName(DeviceName)) or (not ValidPairingCode(Trim(SyncPage.Values[1]))) then
    begin
      MsgBox('Device name: 2 to 60 letters/digits/space/._-, starting with a letter or digit. Pairing code: 6 to 64 characters without spaces.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

function RunHidden(const File, Params: string; out Code: Integer): Boolean;
begin
  try
    Result := ExecAndLogOutput(File, Params, '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code, nil);
  except
    Log('Setup helper output capture failed: ' + GetExceptionMessage);
    Code := -1;
    Result := False;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): string;
var
  Code: Integer;
begin
  Result := '';
  if WizardSilent then
  begin
    if not UpgradeMode then
    begin
      if Mode = '' then Mode := 'single';
      ServerUrl := WithScheme(CmdLineValue('SERVER'));
      DeviceName := CmdLineValue('DEVICE');
      PairFile := CmdLineValue('PAIRFILE');
    end;
  end;
  if UpgradeMode and FileExists(ExpandConstant('{app}\tools\service_setup.ps1')) then
  begin
    // stop the service (PostgreSQL stops with it) and close the launcher before files are replaced.
    // The updater is NOT killed by name here: the copy that is running THIS upgrade is also called medverse_updater.exe (it lives in updates\runner).
    // A `check` still running from {app}\updater is closed by CloseApplications (Restart Manager) because it holds a file of this folder.
    RunHidden(ExpandConstant('{sys}\taskkill.exe'), '/IM medverse_launcher.exe /F', Code);
    ExtractTemporaryFile('service_setup_upgrade.ps1');
    if (not RunHidden(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\service_setup_upgrade.ps1') +
        '" -Action stop -Home "' + DataRoot + '" -AppDir "' + ExpandConstant('{app}') + '"', Code)) or (Code <> 0) then
      Result := 'The Medverse service could not be stopped, so nothing was changed. Close Medverse and try again.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Tool, Args, Dir: string;
begin
  if CurStep <> ssPostInstall then Exit;
  Dir := ExpandConstant('{app}');
  Tool := Dir + '\service\medverse_service.exe';
  if IsClient then Tool := '';

  // Protect executable destinations before configuration or service-wrapper copies.
  if HasBackend then
  begin
    if (not RunHidden(Tool, 'tool secure-execution --home "' + DataRoot + '"', Code)) or (Code <> 0) then
    begin
      SuppressibleMsgBox('Execution-directory security checks failed. Shop data was preserved. See the setup log; do not disable these checks.', mbError, MB_OK, IDOK);
      SetupFailureCode := 13;
      Exit;
    end;
  end;

  // 1) marker + env + folders (the authoritative validation of the answers happens here, in tested Python)
  if IsClient then Tool := Dir + '\launcher\medverse_launcher.exe';
  if (not RunHidden(Tool, 'tool verify-release --prune-assets', Code)) or (Code <> 0) then
  begin
    SuppressibleMsgBox('Release file verification failed. Shop data was preserved. See the setup log and use the official repair installer.', mbError, MB_OK, IDOK);
    SetupFailureCode := 14;
    Exit;
  end;
  if IsClient then
  begin
    // a client has no service exe: the same helper runs from the launcher exe ("tool" subcommand)
    Tool := Dir + '\launcher\medverse_launcher.exe';
    Args := 'tool configure --home "' + DataRoot + '" --mode lan_client --version {#AppVersion}';
  end
  else
    Args := 'tool configure --home "' + DataRoot + '" --mode ' + Mode + ' --version {#AppVersion}';
  // The licence server address goes into a NEW medverse.env so the customer never types it (an existing file is never touched). A LAN client activates nothing itself.
  if not IsClient then Args := Args + ' --pg-bin "' + Dir + '\pgsql\bin"';
  if not IsClient then Args := Args + ' --license-url "{#LicenseServerUrl}"';
  if UpgradeMode then Args := Args + ' --upgrade'
  else
  begin
    if IsClient then Args := Args + ' --server-url "' + ServerUrl + '"';
    if Mode = 'sync' then
    begin
      if not WizardSilent then
      begin
        DeviceName := Trim(SyncPage.Values[0]);
        PairFile := ExpandConstant('{tmp}\pair.txt');
        SaveStringToFile(PairFile, Trim(SyncPage.Values[1]), False);     // a file, never the command line
      end;
      Args := Args + ' --device-name "' + DeviceName + '" --pairing-code-file "' + PairFile + '"';
    end;
  end;
  if (not RunHidden(Tool, Args, Code)) or (Code <> 0) then
  begin
    SuppressibleMsgBox('The installation settings were refused (exit code ' + IntToStr(Code) + '). The program files were copied but Medverse was not set up. See the setup log, then run Medverse_Setup again.', mbError, MB_OK, IDOK);
    SetupFailureCode := 10;
    Exit;
  end;
  if (not WizardSilent) and (PairFile <> '') then DeleteFile(PairFile);

  // 1b) Reset legacy update policy from this installer's trusted build settings.
  //     Not fatal: without it the updater says "not configured" and nothing else is affected. A PC without a database gets none.
  if HasBackend then
  begin
    if (not RunHidden(Dir + '\updater\medverse_updater.exe', 'write-config --home "' + DataRoot + '" --base-url "{#UpdateBaseUrl}" --app-dir "' + Dir +
        '" --service-name Medverse --thumbprints "{#TrustedThumbprints}" --config-channel {#UpdateChannel} --reset-policy', Code)) or (Code <> 0) then
      SuppressibleMsgBox('Medverse is installed, but the update settings could not be written (exit code ' + IntToStr(Code) +
        '). Updating from inside Medverse will not work until this is fixed. See the setup log, then run Medverse_Setup again.', mbInformation, MB_OK, IDOK);
  end;

  // 2) service + permissions + start (not for a client)
  if HasBackend then
  begin
    if (not RunHidden(Tool, 'tool secure-execution --policy-only --home "' + DataRoot + '"', Code)) or (Code <> 0) then
    begin
      SetupFailureCode := 13;
      Exit;
    end;
    if (not RunHidden(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -ExecutionPolicy Bypass -File "' + Dir + '\tools\service_setup.ps1" -Action install -AppDir "' + Dir +
        '" -Home "' + DataRoot + '" -Mode ' + Mode, Code)) or (Code <> 0) then
    begin
      SuppressibleMsgBox('The Medverse service could not be installed (exit code ' + IntToStr(Code) + '). See the setup log.', mbError, MB_OK, IDOK);
      SetupFailureCode := 11;
      Exit;
    end;
    // 2b) LAN Server only (S4a): Windows Firewall rule for the app port, Private profile + local subnet only. Not fatal: the owner gets the steps.
    if Mode = 'lan_server' then
    begin
      if (not RunHidden(Tool, 'tool firewall add --port 8443 --program "' + Tool + '"', Code)) or (Code <> 0) then
        SuppressibleMsgBox('Medverse is installed, but the Windows Firewall rule for the other PCs could not be created (exit code ' + IntToStr(Code) +
          '). Run Medverse_Setup again as Administrator, or see docs\\local-first\\LAN_RUNBOOK.md.', mbInformation, MB_OK, IDOK);
    end;
    if (not RunHidden(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -ExecutionPolicy Bypass -File "' + Dir + '\tools\service_setup.ps1" -Action start -Home "' + DataRoot + '" -Mode ' + Mode, Code)) or (Code <> 0) then
    begin
      SetupFailureCode := 12;
      SuppressibleMsgBox('Medverse files were installed, but the service did not become ready (exit code ' + IntToStr(Code) +
        '). Check the Medverse service log in ' + DataRoot + '\logs\service.log.', mbError, MB_OK, IDOK);
    end
    else if Mode = 'lan_server' then
    begin
      if (not RunHidden(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -ExecutionPolicy Bypass -File "' + Dir + '\tools\trust_lan_certificate.ps1" -Action trust -Home "' + DataRoot + '"', Code)) or (Code <> 0) then
        SuppressibleMsgBox('Medverse is installed, but Windows could not trust this PC''s local LAN certificate. Run setup again as Administrator before opening the LAN server app.', mbError, MB_OK, IDOK);
    end;
  end;
end;

// ---- uninstall: data is kept unless the owner ticks the box (or passes /REMOVEDATA=1 to a silent uninstall)
function InitializeUninstall: Boolean;
var
  Form: TSetupForm;
  Note: TNewStaticText;
  Ok, Cancel: TNewButton;
begin
  Result := True;
  if UninstallSilent then
  begin
    RemoveDataBox := nil;
    Exit;
  end;
  Form := CreateCustomForm(ScaleX(420), ScaleY(230), False, True);
  Form.Caption := 'Uninstall Medverse';
  Note := TNewStaticText.Create(Form);
  Note.Parent := Form;
  Note.Left := ScaleX(16); Note.Top := ScaleY(12); Note.Width := Form.ClientWidth - ScaleX(32);
  Note.WordWrap := True;
  Note.Caption := 'Medverse will be removed from this PC. Your shop data (bills, customers, stock, backups and the licence) is KEPT in ' + DataRoot +
                  ' so a later install finds it again.';
  RemoveDataBox := TNewCheckBox.Create(Form);
  RemoveDataBox.Parent := Form;
  RemoveDataBox.Left := ScaleX(16); RemoveDataBox.Top := ScaleY(90); RemoveDataBox.Width := Form.ClientWidth - ScaleX(32); RemoveDataBox.Height := ScaleY(60);
  RemoveDataBox.Caption := 'ALSO PERMANENTLY DELETE all shop data on this PC (bills, customers, stock, backups, licence). This cannot be undone. ' +
                           'Deactivate the licence in Medverse first if you want to free its place.';
  RemoveDataBox.Checked := False;
  Ok := TNewButton.Create(Form);
  Ok.Parent := Form; Ok.Caption := 'Uninstall'; Ok.ModalResult := mrOk; Ok.Left := Form.ClientWidth - ScaleX(180); Ok.Top := ScaleY(180); Ok.Width := ScaleX(80);
  Cancel := TNewButton.Create(Form);
  Cancel.Parent := Form; Cancel.Caption := 'Cancel'; Cancel.ModalResult := mrCancel; Cancel.Left := Form.ClientWidth - ScaleX(92); Cancel.Top := ScaleY(180); Cancel.Width := ScaleX(80);
  Cancel.Cancel := True;
  Result := Form.ShowModal = mrOk;
  if not Result then Exit;
  if RemoveDataBox.Checked then
    Result := MsgBox('Really delete ALL shop data on this PC? This cannot be undone.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  if not Result then RemoveDataBox.Checked := False;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Remove: Boolean;
  FwCode: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    // S4a: remove the firewall rules this setup created (harmless when there are none)
    if FileExists(ExpandConstant('{app}\service\medverse_service.exe')) then
      Exec(ExpandConstant('{app}\service\medverse_service.exe'), 'tool firewall remove', '', SW_HIDE, ewWaitUntilTerminated, FwCode);
    Exit;
  end;
  if CurUninstallStep <> usPostUninstall then Exit;
  if UninstallSilent then
    Remove := ExpandConstant('{param:REMOVEDATA|0}') = '1'
  else
    Remove := (RemoveDataBox <> nil) and RemoveDataBox.Checked;
  if Remove then
  begin
    Log('Removing shop data: ' + DataRoot);
    DelTree(DataRoot, True, True, True);
  end
  else
    Log('Shop data kept: ' + DataRoot);
end;
