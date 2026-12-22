[CmdletBinding()]
param([ValidateSet('010','015','sin-marca')][string]$Caso='010', [switch]$SoloPreparar,
      [string]$CarpetaDeInstalacion, [datetime]$HoraDeReferencia=(Get-Date))
$ErrorActionPreference='Stop'
$media=Join-Path $PSScriptRoot 'Audio de prueba'
$info=Get-Content -LiteralPath (Join-Path $media 'Muestra.json') -Raw | ConvertFrom-Json
$fileVoice=Join-Path $media 'Locucion 05.mp3'
$fileNews=Join-Path $media 'Informativo 05.mp3'
foreach ($source in @(@{path=$fileVoice;sha=$info.voice_sha256},@{path=$fileNews;sha=$info.news_sha256})) {
    if ((Get-FileHash -LiteralPath $source.path -Algorithm SHA256).Hash -ine $source.sha) { throw 'Un archivo de la muestra no coincide. Extrae el ZIP completo otra vez.' }
}
if (!$SoloPreparar) {
    if ($env:OS -ne 'Windows_NT') { throw 'La prueba del programa requiere Windows.' }
    if (Get-Process -Name 'ServiciosRadioBroadcaster','srb_shell' -ErrorAction SilentlyContinue) { throw 'Broadcaster ya esta abierto. No lo cierres si esta emitiendo. Usa solo el PC que no emite.' }
    if (!$CarpetaDeInstalacion) {
        $keys=@('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ServiciosRadioBroadcaster_is1','HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ServiciosRadioBroadcaster_is1')
        $dirs=@(foreach ($key in $keys) { if (Test-Path -LiteralPath $key) { (Get-ItemProperty -LiteralPath $key).InstallLocation } })
        $dirs+=Join-Path $env:LOCALAPPDATA 'Programs\ServiciosRadioBroadcaster'
        $CarpetaDeInstalacion=$dirs | Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $_ 'ServiciosRadioBroadcaster.exe')) } | Select-Object -First 1
    }
    if (!$CarpetaDeInstalacion) { throw 'No encontre Broadcaster instalado en este PC.' }
    $exe=Join-Path $CarpetaDeInstalacion 'ServiciosRadioBroadcaster.exe'
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'No encontre el programa en la instalacion registrada.' }
    $version=Get-Content -LiteralPath (Join-Path $CarpetaDeInstalacion 'build_info.json') -Raw | ConvertFrom-Json
    if ($version.version -ne $info.version -or $version.commit -ne $info.commit) { throw 'La prueba necesita la dev indicada junto al ZIP. No se ha abierto ni cambiado el programa.' }
    $HoraDeReferencia=Get-Date
}
$base=$HoraDeReferencia.AddSeconds(-$HoraDeReferencia.Second).AddMilliseconds(-$HoraDeReferencia.Millisecond)
$target=$base.AddMinutes(2)
$stage=Join-Path ([IO.Path]::GetTempPath()) ('srb-fundidos-' + [Guid]::NewGuid().ToString('N'))
$local=Join-Path $stage 'Local'
$roaming=Join-Path $stage 'Roaming'
$profile=Join-Path $local 'ServiciosRadioBroadcaster/perfiles/PruebaFundidos'
$voiceDir=Join-Path $stage 'Locuciones'
$fixtureName='h{0:00}m{1:00}.mp3' -f $target.Hour,$target.Minute
$voice=Join-Path $voiceDir $fixtureName
$news=Join-Path $stage 'Informativo.mp3'
[void](New-Item -ItemType Directory -Path $profile,$roaming,$voiceDir)
Copy-Item -LiteralPath $fileVoice -Destination $voice
Copy-Item -LiteralPath $fileNews -Destination $news
$advance=if ($Caso -eq '015') { .15 } else { .10 }
$fades=@{enabled=$true;curve='linear';'in'=0;'out'=0;overlap=$advance;trim_silence=$false}
$event=@{name='Informativo de prueba local';action='Reproducir Archivo de Audio...';kind='Normal';param=$news;immediate=$false;conflicts_resolved=$true;schedules=@(@{time=$target.ToString('HH:mm:ss',[Globalization.CultureInfo]::InvariantCulture);days=@((([int]$target.DayOfWeek)+6)%7)})}
$cfg=@{audio=@{principal_enabled=$true;principal_device_id=-1;output_volumes=@{principal=65};monitor_enabled=$false;master2_enabled=$false;monitor2_enabled=$false};
    fades=$fades;time_announcement=@{enabled=$true;format=24;folder=$voiceDir;manual_folder=$voiceDir;minutes=@($target.Minute);fades=$fades;toks=@{enabled=$false;generated=1}};
    informativo=@($event);scheduler=@{paused=$false;events=@()};playlist=@();
    system=@{playlist_autoplay=$false;start_minimized=$false;autostart=$false;development_updates=$false;ntp=@{enabled=$false};enlatados=@{enabled=$false;shows=@()}}}
$utf=[Text.UTF8Encoding]::new($false)
[IO.File]::WriteAllText((Join-Path $profile 'radio_config.json'),($cfg | ConvertTo-Json -Depth 12),$utf)
[IO.File]::WriteAllText((Join-Path $profile 'encoders_config.json'),'[]',$utf)
[IO.File]::WriteAllText((Join-Path $profile 'server_config.json'),'{"default_bind_host":"127.0.0.1","encoders":{},"tls":{},"distribution":{}}',$utf)
if ($Caso -ne 'sin-marca') {
    $marks=@{version=1;media=@(@{path=$voice;sha256=$info.voice_sha256;point_seconds=$info.point_seconds;protected_until_seconds=$info.protected_until_seconds})}
    [IO.File]::WriteAllText((Join-Path $profile 'puntos-musicales.json'),($marks | ConvertTo-Json -Depth 5),$utf)
}
if ($SoloPreparar) { [pscustomobject]@{Root=$stage;Local=$local;Roaming=$roaming;Perfil=$profile;Hora=$target.ToString('yyyy-MM-dd HH:mm:ss')} | ConvertTo-Json -Compress; return }
try {
    if (Get-Process -Name 'ServiciosRadioBroadcaster','srb_shell' -ErrorAction SilentlyContinue) { throw 'Broadcaster se abrio durante la preparacion. La prueba no se va a iniciar.' }
    $env:LOCALAPPDATA=$local
    $env:APPDATA=$roaming
    $env:SRB_MAIN_DATA_DIR=$profile
    Write-Host ('Prueba local, sin codificadores. Sonara a las ' + $target.ToString('HH:mm') + '. Cierra solo el perfil PruebaFundidos cuando termines.')
    $app=Start-Process -FilePath $exe -ArgumentList @('--profile','PruebaFundidos') -WorkingDirectory $CarpetaDeInstalacion -PassThru
    $app.WaitForExit()
} finally {
    if ($app -and !$app.HasExited) { Write-Host 'La carpeta temporal se conserva hasta que cierres la prueba.' }
    else { Remove-Item -LiteralPath $stage -Recurse -Force }
}
