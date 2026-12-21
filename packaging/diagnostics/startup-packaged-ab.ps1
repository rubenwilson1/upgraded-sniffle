param([Parameter(Mandatory)][string]$Candidate,[Parameter(Mandatory)][string]$CandidateVersion)
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Disposable hosted Windows runner only' }
$root=Join-Path $env:RUNNER_TEMP ('srb-start-ab-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$setup=Join-Path $root 'baseline.exe'
$rules=@()
$oldLocal,$oldRoaming=$env:LOCALAPPDATA,$env:APPDATA
function Install-FixtureSrb($label,$installer,$version) {
    $dir=Join-Path $root $label
    $bin=Join-Path $dir 'bin'
    $local=Join-Path $dir 'local'
    $roaming=Join-Path $dir 'roaming'
    $data=Join-Path $local 'ServiciosRadioBroadcaster/principal'
    New-Item -ItemType Directory -Path $bin,$data,$roaming -Force | Out-Null
    $env:LOCALAPPDATA=$local; $env:APPDATA=$roaming
    $rule='SRB startup AB outbound ' + [Guid]::NewGuid().ToString('N')
    $exe=Join-Path $bin 'ServiciosRadioBroadcaster.exe'
    New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
    $script:rules+=@($rule)
    $i=Start-Process -FilePath $installer -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/NORESTARTAPPLICATIONS',('/DIR="'+$bin+'"')) -PassThru
    if (!$i.WaitForExit(90000)) { taskkill /PID $i.Id /T /F;throw 'Setup timed out' }
    if ($i.ExitCode -ne 0) { throw 'Setup failed' }
    $info=Get-Content -Raw -LiteralPath (Join-Path $bin 'build_info.json') | ConvertFrom-Json
    if ($info.version -ne $version) { throw 'Wrong installed build' }
    if ($label -eq 'baseline' -and $info.commit -ne 'd5f1ecbc16266d73c765f6766ec494bcc9503765') { throw 'Wrong baseline commit' }
    if ($label -eq 'candidate' -and $info.commit -ne $env:GITHUB_SHA) { throw 'Wrong candidate commit' }
    return @{label=$label;bin=$bin;exe=$exe;info=$info;local=$local;roaming=$roaming;data=$data;logs=(Split-Path $data)}
}
function Measure-Startup($target,$mode,$n) {
    $env:LOCALAPPDATA=$target.local; $env:APPDATA=$target.roaming
    $data=$target.data
    $log=Join-Path $target.logs 'error.log'
    $stages=Join-Path $data 'tiempos_arranque.txt'
    foreach($item in @($log,$stages,(Join-Path $data 'playlist_session.json'))) {
        if(Test-Path -LiteralPath $item) { Remove-Item -LiteralPath $item -Force }
    }
    $playlist=@()
    if($n -gt 0) { $playlist=@(1..$n | ForEach-Object { Join-Path $root ('fixture-'+$_+'.wav') }) }
    @{system=@{playlist_autoplay=$false;development_updates=$false;start_minimized=$false};playlist=$playlist} |
        ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $data 'radio_config.json') -Encoding utf8NoBOM
    $sw=[System.Diagnostics.Stopwatch]::StartNew()
    $p=Start-Process -FilePath $target.exe -WorkingDirectory $target.bin -PassThru
    $enter=$null; $ready=$null
    try {
        while($sw.Elapsed.TotalSeconds -lt 45) {
            $p.Refresh()
            if($p.HasExited) { throw "Startup exited $($p.ExitCode)" }
            if($null -eq $enter -and (Test-Path -LiteralPath $log)) {
                try { if((Get-Content -Raw -LiteralPath $log -ErrorAction Stop) -match ('Arranque del programa: pid='+$p.Id+'\b')) { $enter=$sw.ElapsedMilliseconds } } catch [System.IO.IOException] {}
            }
            if($p.MainWindowHandle -ne 0 -and $p.Responding -and $p.MainWindowTitle -like 'Servicios Radio Broadcaster - Perfil:*') { $ready=$sw.ElapsedMilliseconds; break }
            Start-Sleep -Milliseconds 25
        }
        if($null -eq $ready -or $null -eq $enter) { throw "No responsive window or startup marker in $mode for $($target.label)" }
        $session=Join-Path $data 'playlist_session.json'; $until=$sw.ElapsedMilliseconds+6500
        while($sw.ElapsedMilliseconds -lt $until -and (!(Test-Path -LiteralPath $session) -or !(Test-Path -LiteralPath $stages))) { Start-Sleep -Milliseconds 80 }
        $sessionData=Get-Content -Raw -LiteralPath $session | ConvertFrom-Json
        if($sessionData.decks[0].entries.Count -ne $n) { throw 'Unexpected playlist on startup' }
        $steps=@(Get-Content -LiteralPath $stages)
        [ordered]@{build=$target.label;version=$target.info.version;commit=$target.info.commit;mode=$mode;startup_marker_ms=$enter;
            responsive_window_ms=$ready;verified_playlist_rows=$n;stages=$steps} | ConvertTo-Json -Depth 4 -Compress | ForEach-Object { Write-Host "SRB-STARTUP-AB $_" }
    } finally {
        if (!$p.HasExited) { [void]$p.CloseMainWindow();if (!$p.WaitForExit(2000)) { Stop-Process -Id $p.Id -Force;[void]$p.WaitForExit(5000) } }
    }
}
try {
    $url='https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.593-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
    Invoke-WebRequest -Uri $url -OutFile $setup
    if ((Get-Item -LiteralPath $setup).Length -ne 287718107 -or (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ine 'ef13dab3b4136405e9444672f20a3e70ae9d82def7c605d796eb4c7d69b43037') { throw 'Different baseline installer bytes' }
    $before=Install-FixtureSrb 'baseline' $setup '1.70.593-dev'
    $after=Install-FixtureSrb 'candidate' $Candidate $CandidateVersion
    Measure-Startup $before 'first' 0
    Measure-Startup $after 'first' 0
    Measure-Startup $after 'repeat' 0
    Measure-Startup $before 'repeat' 0
    Measure-Startup $before 'repeat-with-playlist' 1500
    Measure-Startup $after 'repeat-with-playlist' 1500
} finally {
    $env:LOCALAPPDATA=$oldLocal; $env:APPDATA=$oldRoaming
    foreach($rule in $rules) { Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule }
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
