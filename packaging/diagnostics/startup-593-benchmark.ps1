$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Disposable hosted Windows runner only' }
$root=Join-Path $env:RUNNER_TEMP ('srb-start-' + [Guid]::NewGuid().ToString('N'))
$bin=Join-Path $root 'bin'
$setup=Join-Path $root 'setup.exe'
$local=Join-Path $root 'local'
$roaming=Join-Path $root 'roaming'
$logs=Join-Path $local 'ServiciosRadioBroadcaster'
$profile=Join-Path $logs 'principal'
New-Item -ItemType Directory -Path $bin,$profile,$roaming | Out-Null
$env:LOCALAPPDATA=$local; $env:APPDATA=$roaming
$exe=Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule='SRB startup lab outbound ' + [Guid]::NewGuid().ToString('N')
try {
    $url='https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.593-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
    Invoke-WebRequest -Uri $url -OutFile $setup
    if ((Get-Item -LiteralPath $setup).Length -ne 287718107 -or (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ine 'ef13dab3b4136405e9444672f20a3e70ae9d82def7c605d796eb4c7d69b43037') { throw 'Different installer bytes' }
    New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
    $i=Start-Process -FilePath $setup -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/NORESTARTAPPLICATIONS',('/DIR="'+$bin+'"')) -PassThru
    if (!$i.WaitForExit(90000)) { taskkill /PID $i.Id /T /F; throw 'Setup timed out' }
    if ($i.ExitCode -ne 0) { throw 'Setup failed' }
    $info=Get-Content -Raw -LiteralPath (Join-Path $bin 'build_info.json') | ConvertFrom-Json
    if ($info.version -ne '1.70.593-dev' -or $info.commit -ne 'd5f1ecbc16266d73c765f6766ec494bcc9503765') { throw 'Wrong installer build' }
    foreach($mode in @('fresh','warm','dense')) {
        $cfg=@{system=@{playlist_autoplay=$false;development_updates=$false;start_minimized=$false};playlist=@()}
        if($mode -eq 'dense') { $cfg.playlist=@(1..5000 | ForEach-Object { Join-Path $root ('fixture-track-'+$_+'.wav') }) }
        $cfg | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $profile 'radio_config.json') -Encoding utf8NoBOM
        $log=Join-Path $logs 'error.log'
        if(Test-Path -LiteralPath $log) { Remove-Item -LiteralPath $log -Force }
        $sw=[System.Diagnostics.Stopwatch]::StartNew()
        $p=Start-Process -FilePath $exe -WorkingDirectory $bin -PassThru
        $mark=$null; $ready=$null
        try {
            while($sw.Elapsed.TotalSeconds -lt 50) {
                $p.Refresh()
                if($p.HasExited) { throw "Startup process exited $($p.ExitCode)" }
                if($null -eq $mark -and (Test-Path -LiteralPath $log)) {
                    try { if((Get-Content -Raw -LiteralPath $log -ErrorAction Stop) -match ('Arranque del programa: pid='+$p.Id)) { $mark=$sw.ElapsedMilliseconds } } catch [System.IO.IOException] {}
                }
                if($p.MainWindowHandle -ne 0 -and $p.Responding -and $p.MainWindowTitle -like 'Servicios Radio Broadcaster - Perfil:*') { $ready=$sw.ElapsedMilliseconds;break }
                Start-Sleep -Milliseconds 25
            }
            if($null -eq $ready -or $null -eq $mark) { throw "No responsive window or startup marker for $mode" }
            [ordered]@{mode=$mode;startup_marker_ms=$mark;responsive_window_ms=$ready;playlist_rows=$cfg.playlist.Count;version=$info.version} | ConvertTo-Json -Compress | ForEach-Object { Write-Host "SRB-STARTUP $_" }
        } finally {
            if (!$p.HasExited) { [void]$p.CloseMainWindow();if (!$p.WaitForExit(3500)) { Stop-Process -Id $p.Id -Force;[void]$p.WaitForExit(5000) } }
        }
    }
} finally {
    Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
