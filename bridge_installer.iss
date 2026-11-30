[Setup]
AppId=ServiciosRadioBridge
AppName=Servicios Radio Bridge
AppVersion=1.0
DefaultDirName={autopf}\ServiciosRadioBridge
DefaultGroupName=Servicios Radio Bridge
OutputDir=installer-output
OutputBaseFilename=ServiciosRadioBridge-Setup
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
[Files]
Source: "dist\BridgeService\*"; DestDir: "{app}\service"; Flags: recursesubdirs ignoreversion
Source: "dist\BridgeAdmin\*"; DestDir: "{app}\admin"; Flags: recursesubdirs ignoreversion
Source: "dist\BridgeProvision\*"; DestDir: "{app}\provision"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{group}\Administrar servidor puente"; Filename: "{app}\admin\BridgeAdmin.exe"
[Run]
Filename: "{app}\provision\BridgeProvision.exe"; Parameters: """{app}\service\BridgeService.exe"""; Flags: waituntilterminated
Filename: "{app}\admin\BridgeAdmin.exe"; Description: "Abrir administración"; Flags: postinstall skipifsilent nowait
[UninstallRun]
Filename: "{sys}\sc.exe"; Parameters: "stop ServiciosRadioBridge"; Flags: runhidden waituntilterminated
Filename: "{sys}\sc.exe"; Parameters: "delete ServiciosRadioBridge"; Flags: runhidden waituntilterminated
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Servicios Radio Bridge"""; Flags: runhidden waituntilterminated
[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\service\BridgeService.exe')) then begin
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -NonInteractive -Command "Stop-Service -Name ServiciosRadioBridge -ErrorAction Stop; (Get-Service ServiciosRadioBridge).WaitForStatus(''Stopped'', [TimeSpan]::FromSeconds(30))"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
      Result := 'No se pudo detener el servicio anterior.';
  end;
end;
