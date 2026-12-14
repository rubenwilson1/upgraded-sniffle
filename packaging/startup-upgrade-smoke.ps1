[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Baseline,
    [Parameter(Mandatory)][string] $Candidate,
    [Parameter(Mandatory)][string] $CandidateVersion
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Disposable hosted Windows runner only' }
python -m unittest discover -s native_audio -p test_presenter_content_ui.py -v
if ($LASTEXITCODE -ne 0) { throw "Presenter Windows tests failed" }
# Comprobar exactamente el instalador dev que usan como punto de partida.
$baselineVersion = '1.70.487-dev'
$Baseline = Join-Path $env:RUNNER_TEMP 'baseline487_d7f8804e.exe'
$baselineUrl = "https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v$baselineVersion/ServiciosRadioBroadcaster_Setup_DEV.exe"
Invoke-WebRequest -Uri $baselineUrl -OutFile $Baseline -TimeoutSec 180
$baselineHash = 'd7f8804ea0efcaae9f80f6bc1d5755eca55799be0ad1b8bb9abf8bf9d4b95a57'
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Baseline).Hash -ine $baselineHash) { throw 'Wrong 487 installer bytes' }
$baseFile = (Resolve-Path -LiteralPath $Baseline).Path
$nextFile = (Resolve-Path -LiteralPath $Candidate).Path
$nextHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $nextFile).Hash
Write-Host "Candidate SHA256: $nextHash"
$root = Join-Path $env:RUNNER_TEMP ('srb_upgrade_' + [Guid]::NewGuid().ToString('N'))
$bin = Join-Path $root 'app'
$local = Join-Path $root 'local'
$roaming = Join-Path $root 'roaming'
$logs = Join-Path $local 'ServiciosRadioBroadcaster'
$data = Join-Path $logs 'principal'
New-Item -ItemType Directory -Path $bin,$data,$roaming | Out-Null
function Install-Srb($path, $version) {
    $p = Start-Process -FilePath $path -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS',('/DIR="' + $bin + '"')) -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Inno Setup failed: $($p.ExitCode)" }
    $info = Get-Content -Raw -LiteralPath (Join-Path $bin 'build_info.json') | ConvertFrom-Json
    if ($info.version -ne $version) { throw "Wrong installed build: $($info.version)" }
    Write-Host "Installed $($info.version) from $($info.commit)"
}
function Start-VerifySrb($label) {
    $fatal = Join-Path $data 'error_inicio.txt'
    if (Test-Path -LiteralPath $fatal) { throw 'Startup error predates the requested launch' }
    $log = Join-Path $logs 'error.log'
    $p = Start-Process -FilePath $exe -WorkingDirectory $bin -PassThru
    try {
        $ready = $false
        $until = [DateTime]::UtcNow.AddSeconds(45)
        while ([DateTime]::UtcNow -lt $until) {
            Start-Sleep -Milliseconds 250
            $p.Refresh()
            if ($p.HasExited) { throw "$label exited: $($p.ExitCode)" }
            if ($p.Responding -and $p.MainWindowTitle -eq 'Servicios Radio Broadcaster - Perfil: Principal') {
                $ready = $true
                break
            }
        }
        if (-not $ready) { throw "$label failed to open a responsive principal window; title: $($p.MainWindowTitle)" }
        Start-Sleep -Seconds 2
        $p.Refresh()
        if ($p.HasExited -or -not $p.Responding -or $p.MainWindowTitle -ne 'Servicios Radio Broadcaster - Perfil: Principal') { throw "$label did not stay ready" }
        if (Test-Path -LiteralPath $fatal) { Get-Content -LiteralPath $fatal -Tail 45; throw "$label recorded a fatal startup error" }
        Write-Host "$label startup passed"
    } finally {
        if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; $p.WaitForExit() }
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 20 }
    }
}
$env:LOCALAPPDATA = $local
$env:APPDATA = $roaming
$cfg = Join-Path $data 'radio_config.json'
$backupPath = Join-Path $root 'previous voice'
$localVoice = Join-Path $root 'local voice'
New-Item -ItemType Directory -Path $backupPath,$localVoice | Out-Null
$state = @{
    presenters = @{ rules = @(@{ interactive = @{ every = 7; level = 24; random = $false }; pause_call = @{ minute = 30; level = 39 }; name = 'Voz de prueba'; enabled = $true;
        schedules = @(@{ days = @(0,1,2,3,4,5,6); start = '00:00'; end = '23:59'; profile = @{
            sections = @{songs = @{ own_folders = @($localVoice); no_background = $true }}
        } }); content_defaults = @{ sections = @{ songs = @{ own_folders = @($backupPath) } } } }); pisadores = @() };
    playlist = @('[SILENCIO: 7]');
    system = @{ playlist_autoplay = $false; development_updates = $false; seek_seconds = 17 };
    audio = @{
        audio_buffer_ms = 200; local_latency_v2 = $true; performance_profile = "low";
        monitor_effect_only = @{ monitor = @{ mic_1 = $true }; monitor2 = @{ mic_1 = $true } };
        output_routes = @{ monitor = @{ mic_1 = $false }; monitor2 = @{ mic_1 = $false } };
        output_effects = @{ monitor = @{ delay = $true }; monitor2 = @{ delay = $true } };
    };
    scheduler = @{ events = @(@{ name = 'Disposable event'; disabled = $true; action = 'Reproducir Archivo de Audio...' }) }
}
$state | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
$cfgHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
$exe = Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule = 'SRB disposable upgrade no network ' + [Guid]::NewGuid().ToString('N')
New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
try {
    python packaging/diagnostics/presenter-pause-return-pcm.py --profile test-midnight --midnight
    if ($LASTEXITCODE -ne 0) { throw 'Midnight mix and programme queue check failed' }
    Write-Host 'Starting bounded Publicidad DTMF and PCM diagnostic'
    $adStdout = Join-Path $root 'publicidad.stdout'
    $adStderr = Join-Path $root 'publicidad.stderr'
    $ad = Start-Process -FilePath (Get-Command python).Source -ArgumentList @('-u','-X','faulthandler','packaging/diagnostics/publicidad-detector-pcm.py','--profile','test-publicidad-detector') -RedirectStandardOutput $adStdout -RedirectStandardError $adStderr -PassThru
    try {
        if (-not $ad.WaitForExit(45000)) { Stop-Process -Id $ad.Id -Force; $ad.WaitForExit(); throw 'Publicidad diagnostic exceeded 45 seconds' }
        if ($ad.ExitCode -ne 0) { throw "Publicidad diagnostic exit: $($ad.ExitCode)" }
    } finally {
        Get-Content -LiteralPath $adStdout,$adStderr
    }

    Install-Srb $baseFile $baselineVersion
    Start-VerifySrb '487 with disposable existing presenter profile'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw '487 changed synthetic profile before upgrade' }
    Install-Srb $nextFile $CandidateVersion
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate installer changed synthetic profile' }
    Start-VerifySrb 'Candidate after over-install'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate startup changed synthetic profile' }
    # Save the same edit-path used by the candidate Qt dialog against a copy
    # after proving the installers themselves did not touch the original bytes.
    python packaging/diagnostics/presenter-upgrade-profile.py $cfg
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic presenter save failed' }
    $cfgHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
    Install-Srb $baseFile $baselineVersion
    Start-VerifySrb '487 rollback after candidate save'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Rollback changed synthetic profile' }
    Write-Host 'Synthetic profile file preserved byte-for-byte across startup and upgrade.'
} finally {
    Remove-NetFirewallRule -DisplayName $rule
}
