[Setup]
AppId=ServiciosRadioProcesorPruebaWav
AppName=Servicios de Radio Procesor - Prueba WAV
AppVersion=0.1
LicenseFile=..\..\LICENCIA.txt
DefaultDirName={localappdata}\Programs\ServiciosRadioProcesorPruebaWav
DefaultGroupName=Servicios de Radio Procesor - Prueba WAV
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=output
OutputBaseFilename=ServiciosRadioProcesor-PruebaWAV-Instalador
Compression=lzma2
SolidCompression=yes
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\ProcesorPruebaWav.exe
[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
[Files]
Source: "dist\ProcesorPruebaWav\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\Servicios de Radio Procesor - Prueba WAV"; Filename: "{app}\ProcesorPruebaWav.exe"
