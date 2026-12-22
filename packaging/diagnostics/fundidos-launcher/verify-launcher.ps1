[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^1\.70\.[0-9]+-dev$')][string]$Version,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Commit,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Sha256)
$ErrorActionPreference='Stop'
if (!$IsWindows -or $env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Windows runner desechable solamente' }
$work=Join-Path $env:RUNNER_TEMP ('ensayo-acceso-' + [Guid]::NewGuid().ToString('N'))
$kit=Join-Path $work 'Kit sintético'
$install=Join-Path $work 'app'
$audio=Join-Path $kit 'Audio de prueba'
[void](New-Item -ItemType Directory -Path $audio,$install)
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Preparar prueba.ps1'),(Join-Path $PSScriptRoot 'Probar 010 con marca.cmd') -Destination $kit
$location=Join-Path $env:LOCALAPPDATA 'ServiciosRadioBroadcaster'
$list=@(Get-ChildItem -LiteralPath $location -Filter radio_config.json -File -Recurse -ErrorAction SilentlyContinue)
$prior=@{}; foreach($f in $list) { $prior[$f.FullName]=(Get-FileHash -Algorithm SHA256 -LiteralPath $f.FullName).Hash }
$setup=Join-Path $work 'installer.exe'
$url="https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v$Version/ServiciosRadioBroadcaster_Setup_DEV.exe"
Invoke-WebRequest -Uri $url -OutFile $setup -TimeoutSec 180
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $setup).Hash -ine $Sha256) { throw 'SHA del instalador no coincide' }
$installer=Start-Process -FilePath $setup -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/NORESTARTAPPLICATIONS',('/DIR="'+$install+'"')) -PassThru
if (!$installer.WaitForExit(120000) -or $installer.ExitCode -ne 0) { throw 'No se instaló la revisión solicitada' }
$data=Get-Content -Raw -LiteralPath (Join-Path $install 'build_info.json') | ConvertFrom-Json
if ($data.version -ne $Version -or $data.commit -ne $Commit) { throw 'La revisión instalada no coincide' }
python "$PSScriptRoot/make-fixtures.py" "$audio" (Join-Path $install "ffmpeg.exe")
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron preparar ondas de prueba' }
$manifest=@{version=$Version;commit=$Commit;voice_sha256=(Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $audio 'Locucion 05.mp3')).Hash.ToLowerInvariant();
    news_sha256=(Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $audio 'Informativo 05.mp3')).Hash.ToLowerInvariant();point_seconds=17.19;protected_until_seconds=17}
[IO.File]::WriteAllText((Join-Path $audio 'Muestra.json'),($manifest|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
$out=Join-Path $work 'launcher.log'; $err=Join-Path $work 'launcher.err'; $cmd=Join-Path $kit 'Probar 010 con marca.cmd'
$exe=Join-Path $install 'ServiciosRadioBroadcaster.exe'; $rule='No outbound synthetic launcher '+[Guid]::NewGuid().ToString('N')
New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
$oldQT=$env:QT_QPA_PLATFORM
try {
    $env:QT_QPA_PLATFORM='windows'
    $folders=@(Get-ChildItem -Path $env:TEMP -Directory -Filter 'srb-fundidos-*' | ForEach-Object FullName)
    $wrapper=Start-Process -FilePath $env:ComSpec -ArgumentList @('/d','/s','/c',('""'+$cmd+'""')) -WorkingDirectory $kit -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
    $until=(Get-Date).AddSeconds(45)
    do {
        Start-Sleep -Milliseconds 250
        $app=Get-Process -Name 'ServiciosRadioBroadcaster' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe -and $_.MainWindowTitle -match 'PruebaFundidos' -and $_.Responding } | Select-Object -First 1
    } until($app -or (Get-Date) -gt $until)
    if (!$app) { throw 'El acceso .cmd no abrió el perfil aislado de la revisión solicitada' }
    $new=@(Get-ChildItem -Path $env:TEMP -Directory -Filter 'srb-fundidos-*' | Where-Object { $_.FullName -notin $folders })
    if ($new.Count -ne 1) { throw 'No se identificó exactamente una carpeta temporal nueva' }
    $local=Join-Path $new[0].FullName 'Local/ServiciosRadioBroadcaster'
    $profile=Join-Path $local 'perfiles/PruebaFundidos'
    $state=Get-Content -LiteralPath (Join-Path $profile 'radio_config.json') -Raw | ConvertFrom-Json
    $marks=Get-Content -LiteralPath (Join-Path $profile 'puntos-musicales.json') -Raw | ConvertFrom-Json
    if ($state.informativo.Count -ne 1 -or $state.time_announcement.fades.overlap -ne .1 -or $marks.media.Count -ne 1) { throw 'Perfil generado incorrecto' }
    if ((Get-Content -LiteralPath (Join-Path $profile 'encoders_config.json') -Raw).Trim() -ne '[]') { throw 'Perfil de ensayo con codificador' }
    $log=Join-Path $local 'error.log'
    $until=(Get-Date).AddSeconds(144)
    do {
        Start-Sleep -Seconds 1
        $app.Refresh()
        if ($app.HasExited) { throw 'Broadcaster se cerró antes del pase local' }
        $found=(Test-Path -LiteralPath $log) -and [bool](Select-String -LiteralPath $log -Pattern 'evento Informativo de prueba local: primer audio sonando' -Quiet)
    } until($found -or (Get-Date) -gt $until)
    if (!$found) { if(Test-Path -LiteralPath $log){Get-Content -LiteralPath $log -Tail 30}; throw 'No apareció primer audio del informativo local' }
    if (!$app.CloseMainWindow() -or !$app.WaitForExit(30000)) { throw 'No se pudo cerrar limpiamente el perfil de prueba' }
    if (!$wrapper.WaitForExit(20000) -or $wrapper.ExitCode -ne 0 -or (Test-Path -LiteralPath $new[0].FullName)) { throw 'El acceso no retiró su carpeta temporal' }
    foreach($f in $prior.Keys){if((Get-FileHash -Algorithm SHA256 -LiteralPath $f).Hash -ne $prior[$f]) { throw 'Un perfil preexistente cambió' }}
    Write-Host "PASS .cmd -> PowerShell -> instalador exacto $Version -> ventana aislada -> primer audio local -> cierre y limpieza"
} finally {
    if(Test-Path -LiteralPath $out){Get-Content -LiteralPath $out -Tail 15}
    if(Test-Path -LiteralPath $err){Get-Content -LiteralPath $err -Tail 15}
    $env:QT_QPA_PLATFORM=$oldQT
    Remove-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
}
