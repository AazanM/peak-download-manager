; Inno Setup script: builds PeakSetup.exe from the PyInstaller folder.
#define StoreExtensionId ""
[Setup]
AppName=Peak Download Manager
AppVersion=1.0.0
AppPublisher=Peak
DefaultDirName={localappdata}\Programs\Peak Download Manager
DefaultGroupName=Peak Download Manager
PrivilegesRequired=lowest
OutputBaseFilename=PeakSetup
SetupIconFile=peak.ico
UninstallDisplayIcon={app}\Peak Download Manager.exe
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Files]
Source: "dist\Peak Download Manager\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Peak Download Manager"; Filename: "{app}\Peak Download Manager.exe"
Name: "{autodesktop}\Peak Download Manager"; Filename: "{app}\Peak Download Manager.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"
Name: "startup"; Description: "Start Peak when Windows starts"
Name: "torrents"; Description: "Open magnet links and .torrent files with Peak"

[Registry]
Root: HKCU; Subkey: "Software\Google\Chrome\NativeMessagingHosts\com.peakdm.launcher"; ValueType: string; ValueData: "{app}\com.peakdm.launcher.json"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Microsoft\Edge\NativeMessagingHosts\com.peakdm.launcher"; ValueType: string; ValueData: "{app}\com.peakdm.launcher.json"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\com.peakdm.launcher"; ValueType: string; ValueData: "{app}\com.peakdm.launcher.json"; Flags: uninsdeletekey

; Optional Web Store registration: Chrome and Brave then install/update the published extension automatically.
#if StoreExtensionId != ""
Root: HKCU; Subkey: "Software\Google\Chrome\Extensions\{#StoreExtensionId}"; ValueType: string; ValueName: "update_url"; ValueData: "https://clients2.google.com/service/update2/crx"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\BraveSoftware\Brave-Browser\Extensions\{#StoreExtensionId}"; ValueType: string; ValueName: "update_url"; ValueData: "https://clients2.google.com/service/update2/crx"; Flags: uninsdeletekey
#endif

Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Peak"; \
  ValueData: """{app}\Peak Download Manager.exe"" --hidden"; Tasks: startup; Flags: uninsdeletevalue

; magnet: links and .torrent files -> Peak (opens the New download box first)
Root: HKCU; Subkey: "Software\Classes\magnet"; ValueType: string; ValueData: "URL:Magnet link"; Tasks: torrents; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\magnet"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Tasks: torrents
Root: HKCU; Subkey: "Software\Classes\magnet\DefaultIcon"; ValueType: string; ValueData: """{app}\Peak Download Manager.exe"",0"; Tasks: torrents
Root: HKCU; Subkey: "Software\Classes\magnet\shell\open\command"; ValueType: string; ValueData: """{app}\Peak Download Manager.exe"" ""%1"""; Tasks: torrents
Root: HKCU; Subkey: "Software\Classes\.torrent"; ValueType: string; ValueData: "Peak.Torrent"; Tasks: torrents; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\Peak.Torrent"; ValueType: string; ValueData: "Torrent file"; Tasks: torrents; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Peak.Torrent\shell\open\command"; ValueType: string; ValueData: """{app}\Peak Download Manager.exe"" ""%1"""; Tasks: torrents

[Run]
Filename: "{app}\Peak Download Manager.exe"; Parameters: "--setup-extension"; Description: "Open Peak and add it to Chrome"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/IM ""Peak Download Manager.exe"" /F /T"; Flags: runhidden; RunOnceId: "KillPeak"

[UninstallDelete]
Type: files; Name: "{app}\com.peakdm.launcher.json"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var
  LauncherPath, Manifest: String;
begin
  if CurStep = ssPostInstall then
  begin
    LauncherPath := ExpandConstant('{app}\peak-chrome-launcher.exe');
    StringChangeEx(LauncherPath, '\', '\\', True);
    Manifest := '{"name":"com.peakdm.launcher",' +
      '"description":"Launch Peak Download Manager",' +
      '"path":"' + LauncherPath + '","type":"stdio",' +
      '"allowed_origins":["chrome-extension://mdlpghkgoamjlfcgdiijooabbkmmcglf/"';
#if StoreExtensionId != ""
    Manifest := Manifest + ',"chrome-extension://{#StoreExtensionId}/"';
#endif
    Manifest := Manifest + ']}';
    if not SaveStringToFile(ExpandConstant('{app}\com.peakdm.launcher.json'),
      UTF8Encode(Manifest), False) then
      RaiseException('Could not write the Peak native messaging manifest.');
  end;
end;
