#ifndef AppVersion
#define AppVersion "1.0.0"
#endif
#ifndef SetupName
#define SetupName "ServiciosRadioBroadcaster_Setup"
#endif
[Setup]
AppId=ServiciosRadioBroadcaster
AppCopyright=Copyright (c) 2026 Servicios de Radio
LicenseFile=LICENCIA.txt
AppName=Servicios Radio Broadcaster
AppVersion={#AppVersion}
VersionInfoProductTextVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\ServiciosRadioBroadcaster
DefaultGroupName=Servicios Radio Broadcaster
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=installer-output
OutputBaseFilename={#SetupName}
Compression=lzma2
SolidCompression=yes
CloseApplications=force
RestartApplications=no
UninstallDisplayIcon={app}\ServiciosRadioBroadcaster.exe
[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"
[InstallDelete]
; Vaciar el runtime Python viejo antes de copiar el nuevo: las librerias que la
; nueva version ya no trae desaparecen de las instalaciones existentes (pedido
; de Ruben). Los perfiles y ajustes viven fuera de {app}, no se tocan.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\ServiciosRadioBroadcaster\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\Servicios Radio Broadcaster"; Filename: "{app}\ServiciosRadioBroadcaster.exe"
Name: "{userdesktop}\Servicios Radio Broadcaster"; Filename: "{app}\ServiciosRadioBroadcaster.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\ServiciosRadioBroadcaster.exe"; Description: "Iniciar Servicios Radio Broadcaster"; Flags: nowait postinstall; Check: DebeRelanzar

[Code]
function DebeRelanzar: Boolean;
var
  i: Integer;
begin
  { Asistente normal: ofrece la casilla de siempre. Silencioso: solo relanza con /RELANZAR (actualizacion desatendida). }
  Result := not WizardSilent;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/RELANZAR') = 0 then Result := True;
end;
