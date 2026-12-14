param([Parameter(Mandatory)][string] $Candidate)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Host-isolated Windows runner required' }
if ((Get-FileHash $Candidate -Algorithm SHA256).Hash -ine '7c07cd78a247e0f68e06a0062c48797453332aaa902563dc914dee70fcef7b95') { throw 'Wrong installer' }
$root = Join-Path $env:RUNNER_TEMP ('exact-clock-' + [Guid]::NewGuid())
$env:LOCALAPPDATA = Join-Path $root 'local'
$env:APPDATA = Join-Path $root 'roaming'
$data = Join-Path $env:LOCALAPPDATA 'ServiciosRadioBroadcaster/principal'
$bin = Join-Path $root 'app'
$record = Join-Path $root 'record'
New-Item -ItemType Directory -Force $data,$bin,$record,$env:APPDATA | Out-Null
$fixtures = (Resolve-Path 'packaging/diagnostics/exact-clock-fixture.py').Path
& python $fixtures generate $root
if ($LASTEXITCODE -ne 0) { throw 'Generating tones failed' }
$exe = Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule = 'SRB disposable exact clock no external network'
$zone = (Get-TimeZone).Id
$p = $null; $server = $null
function Wait-Until([scriptblock]$Condition,[int]$Seconds,[string]$Description) {
    $end = [DateTime]::UtcNow.AddSeconds($Seconds)
    while ([DateTime]::UtcNow -lt $end) { if (& $Condition) { return }; Start-Sleep -Milliseconds 120 }
    throw "Timed out: $Description"
}
New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any -RemoteAddress @('128.0.0.0/1','0.0.0.0/2','64.0.0.0/3','96.0.0.0/4','112.0.0.0/5','120.0.0.0/6','124.0.0.0/7','126.0.0.0/8','127.128.0.0/9','127.64.0.0/10','127.32.0.0/11','127.16.0.0/12','127.8.0.0/13','127.4.0.0/14','127.2.0.0/15','127.1.0.0/16','127.0.128.0/17','127.0.64.0/18','127.0.32.0/19','127.0.16.0/20','127.0.8.0/21','127.0.4.0/22','127.0.2.0/23','127.0.1.0/24','127.0.0.128/25','127.0.0.64/26','127.0.0.32/27','127.0.0.16/28','127.0.0.8/29','127.0.0.4/30','127.0.0.2/31','127.0.0.0/32','::/1','8000::/1') | Out-Null
try {
    $i = Start-Process -FilePath $Candidate -PassThru -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NORELANZAR',('/DIR="' + $bin + '"'))
    if (!$i.WaitForExit(85000) -or $i.ExitCode -ne 0) { throw 'Installer did not complete' }
    if ((Get-Content -Raw (Join-Path $bin 'build_info.json') | ConvertFrom-Json).version -ne '1.70.495-dev') { throw 'Not exact 495' }
    Set-TimeZone -Id 'Central America Standard Time'
    & openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=localhost' -addext 'subjectAltName=IP:127.0.0.1' -keyout (Join-Path $root 'loopback-key.pem') -out (Join-Path $root 'loopback-cert.pem')
    if ($LASTEXITCODE -ne 0) { throw 'Test certificate generation failed' }
    $clockStdout = Join-Path $root 'sntp.out'
    $clockStderr = Join-Path $root 'sntp.err'
    $python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
    $server = Start-Process -FilePath $python -ArgumentList ('"' + $fixtures + '" serve "' + $root + '"') -RedirectStandardOutput $clockStdout -RedirectStandardError $clockStderr -PassThru
    Wait-Until { if ($server.HasExited) { throw "TLS clock fixture exited $($server.ExitCode)" }; Test-Path -LiteralPath (Join-Path $root 'clock-endpoint.json') } 12 'localhost clock ready'
    $endpoint = Get-Content -Raw -LiteralPath (Join-Path $root 'clock-endpoint.json') | ConvertFrom-Json
    $weekday = [int](Get-Content -Raw -LiteralPath (Join-Path $root 'test-weekday.txt'))
    @{ playlist=@(); system=@{playlist_autoplay=$false;development_updates=$false;clock_chain=@{follow=$true;source=0;send=$false}}; remote_audio=@{receivers=@(@{name='Disposable loopback';mode='direct';address=('127.0.0.1:' + $endpoint.port);username='fixture';token='local-only-clock';fingerprint=$endpoint.fingerprint;bitrate=1411200;volume=0;destinations=@()})}; recorder=@{output_dir=$record;format='WAV';processed=$false;use_vst=$false}; time_announcement=@{folder=$root;format=24;enabled=$true;minutes=@(0);toks=@{enabled=$false}}; fades=@{enabled=$false}; scheduler=@{events=@(@{name='Synthetic bulletin';action='Reproducir Archivo de Audio...';kind='Normal';param=(Join-Path $root 'bulletin.wav');immediate=$true;schedules=@(@{time='11:00:00';days=@($weekday)})})} } | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8NoBOM -LiteralPath (Join-Path $data 'radio_config.json')
    $p = Start-Process -FilePath $exe -WorkingDirectory $bin -PassThru
    Wait-Until { $p.Refresh(); !$p.HasExited -and $p.Responding -and $p.MainWindowTitle -eq 'Servicios Radio Broadcaster - Perfil: Principal' } 28 'exact main window'
    Wait-Until { Test-Path -LiteralPath (Join-Path $root 'clock-sent') } 5 'exact program queried loopback clock'
    $shell = New-Object -ComObject WScript.Shell
    if (!$shell.AppActivate($p.Id)) { throw 'Could not focus the disposable app' }
    $shell.SendKeys('r')
    Wait-Until { @(Get-ChildItem $record -Filter '*.wav').Count -eq 1 } 5 'WAV recorder started'
    $log = Join-Path $env:LOCALAPPDATA 'ServiciosRadioBroadcaster/error.log'
    Wait-Until { (Test-Path -LiteralPath $log) -and ((Get-Content -LiteralPath $log -Tail 85) -match 'evento Synthetic bulletin: primer audio sonando') } 60 'bulletin audio at 11:00'
    Start-Sleep -Seconds 2
    if (!$p.CloseMainWindow() -or !$p.WaitForExit(16000) -or $p.ExitCode -ne 0) { throw 'Failed to close and finalize WAV' }
    & python $fixtures verify $root
    if ($LASTEXITCODE -ne 0) { throw 'Exact output PCM verification failed' }
} finally {
    if ($p -and !$p.HasExited) { Stop-Process -Id $p.Id -Force }
    if ($server -and !$server.HasExited) { Stop-Process -Id $server.Id -Force }
    if ($clockStdout -and (Test-Path -LiteralPath $clockStdout)) { Get-Content -LiteralPath $clockStdout }
    if ($clockStderr -and (Test-Path -LiteralPath $clockStderr)) { Get-Content -LiteralPath $clockStderr }
    if ($log -and (Test-Path -LiteralPath $log)) { Get-Content -LiteralPath $log -Tail 65 }
    Set-TimeZone -Id $zone
    Remove-NetFirewallRule -DisplayName $rule
}
