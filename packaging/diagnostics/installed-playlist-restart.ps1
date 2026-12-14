param([Parameter(Mandatory)][string] $Candidate)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Hosted disposable runner required' }
$root = Join-Path $env:RUNNER_TEMP ('srb-playlist-' + [Guid]::NewGuid())
$env:LOCALAPPDATA = Join-Path $root 'local'
$env:APPDATA = Join-Path $root 'roaming'
$bin = Join-Path $root 'app'
$install = Join-Path $root '488.exe'
$logs = Join-Path $env:LOCALAPPDATA 'ServiciosRadioBroadcaster'
$data = Join-Path $logs 'principal'
$exe = Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule = 'SRB offline playlist test ' + [Guid]::NewGuid()
New-Item -ItemType Directory -Force $root,$bin,$data,$env:APPDATA | Out-Null
Invoke-WebRequest 'https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.488-dev/ServiciosRadioBroadcaster_Setup_DEV.exe' -OutFile $install -TimeoutSec 120
function Verify-Hash($path,$hash) {
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ine $hash) { throw "Wrong installer hash: $path" }
}
Verify-Hash $install '25334a0465c2e4083cc6a24e7a63a87e7fb08fae114d21032398d67d4780a5e1'
Verify-Hash $Candidate '7c07cd78a247e0f68e06a0062c48797453332aaa902563dc914dee70fcef7b95'
function Install-Exact($path,$version) {
    $p = Start-Process -FilePath $path -PassThru -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/NORESTARTAPPLICATIONS',('/DIR="' + $bin + '"'))
    if (!$p.WaitForExit(85000)) { taskkill /PID $p.Id /T /F; throw "Installer timeout $version" }
    if ($p.ExitCode -ne 0) { throw "Installer $version returned $($p.ExitCode)" }
    if ((Get-Content -Raw (Join-Path $bin 'build_info.json') | ConvertFrom-Json).version -ne $version) { throw "Wrong build $version" }
}
function Wait-Until([scriptblock]$Condition,[int]$Seconds,[string]$Description) {
    $end = [DateTime]::UtcNow.AddSeconds($Seconds)
    while ([DateTime]::UtcNow -lt $end) { if (& $Condition) { return }; Start-Sleep -Milliseconds 150 }
    throw "Timed out: $Description"
}
function Start-App {
    $p = Start-Process -FilePath $exe -WorkingDirectory $bin -PassThru
    Wait-Until { $p.Refresh(); !$p.HasExited -and $p.Responding -and $p.MainWindowTitle -eq 'Servicios Radio Broadcaster - Perfil: Principal' } 50 'window ready'
    return $p
}
function Stop-Gracefully($p) {
    $null = $p.Handle
    if (!$p.CloseMainWindow()) { throw 'The window rejected the close request' }
    if (!$p.WaitForExit(16000)) { throw 'Graceful close did not exit' }
    if ($null -ne $p.ExitCode -and $p.ExitCode -ne 0) { throw "Unexpected application exit $($p.ExitCode)" }
    if (!(Select-String -LiteralPath $errorLog -SimpleMatch "Cierre del programa: pid=$($p.Id)" -Quiet)) { throw "No graceful close marker for $($p.Id)" }
}
$source = Join-Path $data 'User playlist.m3u'
$eventPath = Join-Path $data 'Synthetic event.m3u'
$sessionFile = Join-Path $data 'playlist_session.json'
$configFile = Join-Path $data 'radio_config.json'
$errorLog = Join-Path $logs 'error.log'
$original = @('[SILENCIO: 11]','[SILENCIO: 22]','[SILENCIO: 11]','[SILENCIO: 33]')
$expectedRows = $original | ConvertTo-Json -Compress
function Check-Snapshot($label) {
    $session = Get-Content -Raw -LiteralPath $sessionFile | ConvertFrom-Json
    $cfg = Get-Content -Raw -LiteralPath $configFile | ConvertFrom-Json
    $deck = $session.decks[0]
    if (($deck.entries | ConvertTo-Json -Compress) -cne $expectedRows -or ($cfg.playlist | ConvertTo-Json -Compress) -cne $expectedRows -or $deck.row -ne 2 -or $deck.path -cne $source) { throw "Playlist changed at $label" }
    Write-Host "PASS $label rows, order, duplicates, cursor and M3U origin"
}
$short = Join-Path $data 'event-first.wav'
$long = Join-Path $data 'event-second.wav'
& python -c 'import sys,wave; [(lambda f,n: (f.setparams((2,2,44100,0,"NONE","not compressed")),f.writeframes(b"\x00\x00\x00\x00"*n),f.close()))(wave.open(p,"wb"),n) for p,n in zip(sys.argv[1:],(44100*2,44100*25))]' $short $long
if ($LASTEXITCODE -ne 0) { throw 'Synthetic wave generation failed' }
Get-Item -LiteralPath $short,$long | Out-Null
Set-Content -LiteralPath $eventPath -Encoding utf8NoBOM -Value @('event-first.wav','event-second.wav')
Set-Content -LiteralPath $source -Encoding utf8NoBOM -Value $original
$decks = @(@{entries=$original;saved=$original;row=2;path=$source},@{entries=@();saved=@();row=-1;path=$null},@{entries=@();saved=@();row=-1;path=$null})
@{version=1;decks=$decks;queue=@();sintonias_m3u=$false;auxiliar_m3u=$false} | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8NoBOM -LiteralPath $sessionFile
New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
$p = $null
try {
    Install-Exact $install '1.70.488-dev'
    function Set-UncheckedEventDue {
    $due = (Get-Date).AddSeconds(22)
    $weekday = (([int]$due.DayOfWeek + 6) % 7)
    @{ playlist=$original; system=@{playlist_autoplay=$false;development_updates=$false}; time_announcement=@{enabled=$false;toks=@{enabled=$false}}; fades=@{enabled=$false}; scheduler=@{events=@(@{name='Diagnostic unchecked M3U';action='Reproducir Archivo de Audio...';kind='Normal';param=$eventPath;immediate=$true;m3u_principal=$false;schedules=@(@{time=$due.ToString('HH:mm:ss');days=@($weekday)})})} } | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8NoBOM -LiteralPath $configFile
    }
    Set-UncheckedEventDue
    $p = Start-App
    Wait-Until { (Test-Path -LiteralPath $errorLog) -and ((Get-Content -LiteralPath $errorLog -Tail 100) -match 'Canción empezada: .*event-second\.wav') } 65 'second M3U track actually started'
    Write-Host 'PASS 488 exact binary played second unchecked M3U track'
    Stop-Gracefully $p
    Check-Snapshot '488 clean close during event'
    $p = Start-App
    Stop-Gracefully $p
    Check-Snapshot '488 reopen and close'
    Remove-Item -LiteralPath $errorLog -Force
    Set-UncheckedEventDue
    $p = Start-App
    Wait-Until { (Test-Path -LiteralPath $errorLog) -and ((Get-Content -LiteralPath $errorLog -Tail 100) -match 'Canción empezada: .*event-second\.wav') } 65 'second M3U track active just before updater handoff'
    $download = Join-Path $env:TEMP 'RadioBroadcasterUpdate-abcd1234'
    if (Test-Path -LiteralPath $download) { throw 'Expected a fresh download directory' }
    New-Item -ItemType Directory -Path $download | Out-Null
    $staged = Join-Path $download 'ServiciosRadioBroadcaster_Setup_DEV.exe'
    Copy-Item -LiteralPath $Candidate -Destination $staged
    Verify-Hash $staged '7c07cd78a247e0f68e06a0062c48797453332aaa902563dc914dee70fcef7b95'
    # Invoke the actual checked-in handoff generator from exact 488 source, not a reimplementation.
    $script = (& python -c 'import sys; from update_cleanup import windows_update_script; print(windows_update_script(sys.argv[1],sys.argv[2],int(sys.argv[3])))' $staged $bin $p.Id) -join [Environment]::NewLine
    if ($LASTEXITCODE -ne 0 -or !$script) { throw 'The actual updater rejected the staged installer' }
    $ps = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    $handoff = Start-Process powershell.exe -PassThru -ArgumentList @('-NoProfile','-NonInteractive','-EncodedCommand',$ps)
    Start-Sleep -Milliseconds 300
    if ($handoff.HasExited) { throw 'Updater did not wait for the old app' }
    Stop-Gracefully $p
    if (!$handoff.WaitForExit(100000) -or $handoff.ExitCode -ne 0) { throw 'Real updater handoff did not complete' }
    if (Test-Path -LiteralPath $staged) { throw 'Updater did not remove its staged installer' }
    if ((Get-Content -Raw (Join-Path $bin 'build_info.json') | ConvertFrom-Json).version -ne '1.70.495-dev') { throw 'Upgrade did not install exact 495' }
    $p = $null
    Wait-Until { $script:relaunched = Get-Process -Name 'ServiciosRadioBroadcaster' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe -and $_.MainWindowTitle -eq 'Servicios Radio Broadcaster - Perfil: Principal' } | Select-Object -First 1; $null -ne $script:relaunched } 45 'Inno /RELANZAR starts the exact new binary'
    $p = $script:relaunched
    Stop-Gracefully $p
    Check-Snapshot '495 reopened by actual staged installer handoff'
} finally {
    if ($p -and !$p.HasExited) { Stop-Process -Id $p.Id -Force }
    if (Test-Path -LiteralPath $errorLog) { Get-Content -LiteralPath $errorLog -Tail 85 }
    Remove-NetFirewallRule -DisplayName $rule
}
