; Not used by the production build or publication workflow.
; Supply a fresh, verified NativeStage directory and TrialVersion at build time.
#ifndef NativeStage
  #error NativeStage is required
#endif
#ifndef TrialVersion
  #error TrialVersion is required
#endif
#define TrialData "{localappdata}\ServiciosRadioBroadcasterEnsayo\Datos"
[Setup]
AppId=ServiciosRadioBroadcasterEnsayoNativo
AppName=Servicios Radio Broadcaster - Ensayo nativo
AppVersion={#TrialVersion}
DefaultDirName={localappdata}\Programs\ServiciosRadioBroadcasterEnsayo
DefaultGroupName=Servicios Radio Broadcaster - Ensayo nativo
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=ServiciosRadioBroadcaster_Ensayo_Nativo
UninstallDisplayIcon={app}\srb_shell.exe
AppMutex=ServiciosRadioBroadcasterEnsayoNativoInstaller
CloseApplications=no
RestartApplications=no

[Files]
Source: "{#NativeStage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
Name: "{#TrialData}"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\Abrir ensayo nativo"; Filename: "{app}\srb_shell.exe"; Parameters: "--isolated-trial --data-dir ""{#TrialData}"""; WorkingDir: "{#TrialData}"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CompareText(ExpandConstant('{app}'),
    ExpandConstant('{localappdata}\Programs\ServiciosRadioBroadcasterEnsayo')) <> 0 then
    Result := 'El ensayo se instala en su propia carpeta y no permite cambiar el destino.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Marker: string;
begin
  if CurStep = ssPostInstall then begin
    Marker := ExpandConstant('{#TrialData}\trial-profile.marker');
    if not FileExists(Marker) then
      if not SaveStringToFile(Marker, 'SRB isolated trial profile', False) then
        RaiseException('No se pudo preparar la carpeta de ensayo.');
  end;
end;
