[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Baseline,
    [Parameter(Mandatory)][string] $Candidate,
    [Parameter(Mandatory)][string] $CandidateVersion
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Disposable hosted Windows runner only' }
# Keep the timezone/PCM proof independent of installation and rollback.
$ads614 = $env:GITHUB_REF_NAME -eq 'dev-publicidad-cruces-614'
$baselines = @(
    @{ Version = '1.70.600-dev'; Sha256 = '9cb383dfb48e4b4cf0c175a65f163732c2ad1248e24d39f4e4e43efeb275e6aa' },
    @{ Version = '1.70.610-dev'; Sha256 = '981e702db35ee77eb8c11922fd732e76d185a756f4ada9ccd09cb6d27375d1e7' }
)
if ($ads614) {
    $baselines += @(@{ Version = '1.70.614-dev'; Sha256 = '871cc2ffb5dbdef13d122da40c011ca7b479b4c4803d9dc33e88a34cddb53346';
        Size = 287730632; Commit = '45abf8934dd789e0737cbca9d1aa6c72fa2d45b1' })
}
$nextFile = (Resolve-Path -LiteralPath $Candidate).Path
& (Join-Path $PSScriptRoot 'diagnostics/startup-packaged-ab.ps1') -Candidate $nextFile -CandidateVersion $CandidateVersion
$nextHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $nextFile).Hash
Write-Host "Candidate SHA256: $nextHash"
$root = Join-Path $env:RUNNER_TEMP ('srb_upgrade_' + [Guid]::NewGuid().ToString('N'))
$bin = Join-Path $root 'app'
$local = Join-Path $root 'local'
$roaming = Join-Path $root 'roaming'
$logs = Join-Path $local 'ServiciosRadioBroadcaster'
$data = Join-Path $logs 'principal'
New-Item -ItemType Directory -Path $bin,$data,$roaming | Out-Null
function Install-Srb($path, $version, $commit = $null) {
    Write-Host "BEGIN INSTALL $version"
    $setupLog = Join-Path $root ("setup-" + $version + "-" + [Guid]::NewGuid().ToString('N') + ".log")
    $p = Start-Process -FilePath $path -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/NORESTARTAPPLICATIONS',('/DIR="' + $bin + '"'),('/LOG="' + $setupLog + '"')) -PassThru
    try {
        if (-not $p.WaitForExit(90000)) {
            taskkill /PID $p.Id /T /F
            throw "Setup timed out after 90s: $version"
        }
        if ($p.ExitCode -ne 0) { throw "Inno Setup failed: $($p.ExitCode)" }
        $info = Get-Content -Raw -LiteralPath (Join-Path $bin 'build_info.json') | ConvertFrom-Json
        if ($info.version -ne $version -or ($commit -and $info.commit -ne $commit)) { throw "Wrong installed build: $($info.version) $($info.commit)" }
        if ($ads614 -and (Get-Content -LiteralPath (Join-Path $bin 'version.txt') -Raw).Trim() -ne $version) { throw 'Wrong installed updater version' }
        Write-Host "PASS INSTALL $($info.version) from $($info.commit)"
    } finally {
        if (Test-Path -LiteralPath $setupLog) { Get-Content -LiteralPath $setupLog -Tail 15 }
    }
}
function Start-VerifySrb($label) {
    Write-Host "BEGIN STARTUP $label"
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
        if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; if (-not $p.WaitForExit(10000)) { throw "Startup process failed to stop" } }
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 20 }
    }
}
$env:LOCALAPPDATA = $local
$env:APPDATA = $roaming
$cfg = Join-Path $data 'radio_config.json'
$backupPath = Join-Path $root 'previous voice'
$localVoice = Join-Path $root 'local voice'
New-Item -ItemType Directory -Path $backupPath,$localVoice | Out-Null
$scopedExclusions = @{
    days = @(4); dates = @('2026-12-25'); hours = @();
    scoped_v1 = @{
        legacy = @{ days = @(); dates = @(); hours = @() };
        rules = @(@{ days = @(4); hours = @(10); reason = 'Prueba sin emisión' },
                  @{ dates = @('2026-12-25'); hours = @(11); reason = 'Prueba de reversión' });
    };
}
$state = @{
    informativo_exclusions = $scopedExclusions;
    podcast_fades = @(@{ name = 'Regla sintética'; url = 'https://example.invalid/rss'; enabled = $true; 'in' = 0.1; 'out' = 0.2; curve = 'linear' });
    presenters = @{ rules = @(@{ interactive = @{ every = 7; level = 24; random = $false }; pause_call = @{ minute = 30; level = 39 }; name = 'Voz de prueba'; enabled = $true;
        schedules = @(@{ days = @(0,1,2,3,4,5,6); start = '00:00'; end = '23:59'; profile = @{
            sections = @{songs = @{ own_folders = @($localVoice); no_background = $true }};
            controls = @{ songs = @{ exclude_music_events = $false } };
            pause_call_minute = 25; pause_call_minutes = @(25,55)
        } }); content_defaults = @{ sections = @{ songs = @{ own_folders = @($backupPath) } } } }); pisadores = @() };
    playlist = @('[SILENCIO: 7]');
    folder_fades = @(
        @{ folder = "$root/fixtures/jingles"; type = 'Indicativo'; recursive = $false; enabled = $true; 'in' = 0.11; 'out' = 0.22; overlap = 0.26; curve = 'linear' },
        @{ folder = "$root/fixtures/cunas"; type = 'Publicidad'; recursive = $false; enabled = $true; 'in' = 0.19; 'out' = 0.33; overlap = 0; curve = 'linear' }
    );
    remote_audio = @{ receivers = @(@{ name = 'Receptor MP3 de prueba'; bitrate = 2001282 }, @{ name = 'Receptor PCM anterior de prueba'; bitrate = 1536000 }) };
    system = @{ playlist_autoplay = $false; development_updates = $false; seek_seconds = 17; promos = @{ enabled = $false; items = @(); schedules = @(); exclusions = $scopedExclusions } };
    audio = @{
        audio_buffer_ms = 200; local_latency_v2 = $true; performance_profile = "low";
        monitor_effect_only = @{ monitor = @{ mic_1 = $true }; monitor2 = @{ mic_1 = $true } };
        output_routes = @{ monitor = @{ mic_1 = $false }; monitor2 = @{ mic_1 = $false } };
        output_effects = @{ monitor = @{ delay = $true }; monitor2 = @{ delay = $true } };
    };
    scheduler = @{ immediate_music_handoff_seconds = 0.4; events = @(@{ name = 'Disposable remote event'; disabled = $true; action = 'Activar recepción remota'; param = '2'; remote_silence_mode = 'on'; remote_silence_db = -37; remote_silence_seconds = 0.3; remote_fade_in = 0.5 }) }
}
$state | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
$cfgHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
$audioProfiles = [ordered]@{
    'procesor-preescucha.json' = '{"bands":[4,1,2,-1],"gain":2,"protect":true}'
    'procesor-techo.json' = '{"ceiling_db":-2,"compressor":[[-32,4],[-16,2.5],[-7,2],[0,1]]}'
    'procesor-techo-ecualizador.json' = '{"enabled":true,"bands":[[100,-8,3,-2],[850,-10,7,4],[8000,-12,12,0]]}'
    'agc.json' = '{"enabled":true,"target_db":-6,"max_boost_db":12}'
    'agc-respuesta.json' = '{"response_seconds":4,"target_db":0}'
    'publicidad-borrador.json' = '{"spots":[],"times":[],"block":{"opening":"synthetic-legacy-start.wav","opening2":"synthetic-legacy-second.wav","actions":[],"jingles":[],"duration_seconds":312,"exclusions":{"days":[4],"dates":["2026-12-25"],"hours":[],"scoped_v1":{"legacy":{"days":[],"dates":[],"hours":[]},"rules":[{"days":[4],"hours":[10]},{"dates":["2026-12-25"],"hours":[11]}]}}},"fillers":[],"general":[]}'
}
$audioHashes = @{}
foreach ($name in $audioProfiles.Keys) {
    $profilePath = Join-Path $data $name
    [System.IO.File]::WriteAllText($profilePath, $audioProfiles[$name])
    $audioHashes[$name] = (Get-FileHash -Algorithm SHA256 -LiteralPath $profilePath).Hash
}
function Verify-AudioProfiles([string] $phase) {
    foreach ($name in $audioHashes.Keys) {
        $profilePath = Join-Path $data $name
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $profilePath).Hash -ne $audioHashes[$name]) {
            throw "$phase changed disposable audio settings: $name"
        }
    }
    Write-Host "PASS AUDIO SETTINGS $phase`: compressor, EQ, AGC and legacy settings preserved byte-for-byte."
}

function Set-614UpgradeFixture {
    $folder = Join-Path $root 'nested enlatados'
    $files = @('alfa\episodio.wav','beta\episodio.wav','raiz.wav')
    foreach ($item in $files) {
        $wave = Join-Path $folder $item
        New-Item -ItemType Directory -Path (Split-Path $wave) -Force | Out-Null
        $stream = [System.IO.BinaryWriter]::new([System.IO.File]::Create($wave))
        try {
            $ascii = [Text.Encoding]::ASCII
            $stream.Write($ascii.GetBytes('RIFF')); $stream.Write([int]88236)
            $stream.Write($ascii.GetBytes('WAVEfmt ')); $stream.Write([int]16)
            $stream.Write([int16]1); $stream.Write([int16]1); $stream.Write([int]44100)
            $stream.Write([int]88200); $stream.Write([int16]2); $stream.Write([int16]16)
            $stream.Write($ascii.GetBytes('data')); $stream.Write([int]88200)
            $stream.Write([byte[]]::new(88200))
        } finally { $stream.Dispose() }
    }
    $state.system.enlatados = @{programmes=@(@{
        id='lab-614-ads'; name='Subcarpetas (ensayo)'; enabled=$false; folder=$folder
        folder_mode='ordered'; folder_order=$files
        schedule_groups=@(@{weekdays=@(1,2,3); hours='18'; minutes='00'; seconds='00'})
        dated_schedule_groups=@(@{date='12-26'; hours='19'; minutes='00'; seconds='00'; folder=$folder; folder_file=$files[1]})
        next_folder_file=@{folder=$folder; token='lab-614-unspent'; file=$files[0]}
    }); exclusions=@{}}
    $state | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
}
function Invoke-InstalledFixture([string]$scenario) {
    $out = Join-Path $root "packaged-$scenario.out"
    $err = Join-Path $root "packaged-$scenario.err"
    $cmd = @('-u','-X','faulthandler','packaging/diagnostics/installed-broadcaster-fixture.py',('"' + $exe + '"'), $scenario)
    $check = Start-Process -FilePath (Get-Command python).Source -ArgumentList $cmd -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
    try {
        if (!$check.WaitForExit(90000)) { taskkill /PID $check.Id /T /F; throw "Installed $scenario test timed out" }
        if ($check.ExitCode -ne 0) { throw "Installed $scenario test failed: $($check.ExitCode)" }
        if ((Get-Content -LiteralPath $out -Raw) -notmatch ('PASS INSTALLED MODULES ' + $scenario + ' ')) { throw "No packaged-code proof: $scenario" }
    } finally { Get-Content -LiteralPath $out,$err }
}

$exe = Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule = 'SRB disposable upgrade no network ' + [Guid]::NewGuid().ToString('N')
New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
try {
    Write-Host 'BEGIN CLOCK/PCM (source only, independent of installer)'
    $clockFailure = $null
    $zone = (Get-TimeZone).Id
    try {
        Set-TimeZone -Id 'Central America Standard Time'
        foreach ($trial in @('normal','coincident')) {
            $stdout = Join-Path $root "zone-$trial.out"
            $stderr = Join-Path $root "zone-$trial.err"
            $argsZone = @('-u','-X','faulthandler','packaging/diagnostics/system-zone-pcm.py','--profile',"tz-$trial")
            if ($trial -eq 'coincident') { $argsZone += '--coincident' }
            Write-Host "BEGIN CLOCK/PCM $trial"
            $p = Start-Process -FilePath (Get-Command python).Source -ArgumentList $argsZone -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
            try {
                if (-not $p.WaitForExit(45000)) { taskkill /PID $p.Id /T /F; throw "Clock/PCM timed out after 45s: $trial" }
                if ($p.ExitCode -ne 0) { throw "Clock/PCM failed: $trial $($p.ExitCode)" }
            } finally { Get-Content -LiteralPath $stdout,$stderr }
            Write-Host "PASS CLOCK/PCM $trial"
        }
    } catch {
        $clockFailure = $_
        Write-Warning "Clock/PCM phase failed: $_"
    } finally { Set-TimeZone -Id $zone }
    foreach ($entry in $baselines) {
        $baselineVersion = $entry.Version
        if ($ads614 -and $baselineVersion -eq '1.70.614-dev') {
            Set-614UpgradeFixture
            $cfgHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
        }
        $baselineUrl = "https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v$baselineVersion/ServiciosRadioBroadcaster_Setup_DEV.exe"
        $baseFile = "$Baseline.$baselineVersion.exe"
        Write-Host "BEGIN UPGRADE/ROLLBACK $baselineVersion -> $CandidateVersion -> $baselineVersion (installer only)"
        for ($attempt = 1; $attempt -le 3; $attempt++) {
            try {
                Write-Host "Downloading $baselineVersion from GitHub (attempt $attempt/3)"
                Invoke-WebRequest -Uri $baselineUrl -OutFile $baseFile -TimeoutSec 180
                break
            } catch {
                if (Test-Path -LiteralPath $baseFile) { Remove-Item -LiteralPath $baseFile -Force }
                if ($attempt -eq 3) { throw }
                Write-Warning "Download interrupted for $baselineVersion`: $($_.Exception.Message)"
                Start-Sleep -Seconds (5 * $attempt)
            }
        }
        if ($entry.Size -and (Get-Item -LiteralPath $baseFile).Length -ne $entry.Size) { throw "Wrong installer size: $baselineVersion" }
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $baseFile).Hash -ine $entry.Sha256) { throw "Wrong installer bytes: $baselineVersion" }
        if ($baselineVersion -in @('1.70.600-dev','1.70.610-dev','1.70.614-dev')) {
            $encoderProfile = Join-Path $data 'encoders_config.json'
            $serverProfile = Join-Path $data 'server_config.json'
            [System.IO.File]::WriteAllText($encoderProfile, '[{"id":"synthetic-encoder-1","name":"Disposable encoder","server_type":"Icecast Externo","host":"127.0.0.1","port":61999,"mount":"/proof","sc_listen_port":true,"auto_connect":false,"processed":false,"procesor":true,"agc":true}]')
            [System.IO.File]::WriteAllText($serverProfile, '{"default_bind_host":"127.0.0.1","default_max_listeners":7,"encoders":{},"tls":{},"distribution":{}}')
            $audioHashes['encoders_config.json'] = (Get-FileHash -Algorithm SHA256 -LiteralPath $encoderProfile).Hash
            $audioHashes['server_config.json'] = (Get-FileHash -Algorithm SHA256 -LiteralPath $serverProfile).Hash
        }
        Install-Srb $baseFile $baselineVersion $entry.Commit
        Start-VerifySrb "$baselineVersion with disposable existing presenter profile"
        if ($baselineVersion -in @('1.70.600-dev','1.70.610-dev','1.70.614-dev')) { Verify-AudioProfiles "before $baselineVersion upgrade" }
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw "$baselineVersion changed synthetic profile before upgrade" }
        Install-Srb $nextFile $CandidateVersion $env:GITHUB_SHA
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate installer changed synthetic profile' }
        Start-VerifySrb "$CandidateVersion after over-install from $baselineVersion"
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate startup changed synthetic profile' }
        Verify-AudioProfiles "after upgrade from $baselineVersion"
        if ($ads614 -and $baselineVersion -eq '1.70.614-dev') {
            $env:QT_QPA_PLATFORM='offscreen'
            try {
                foreach ($scenario in @('fundidos-encadenados','fundidos-encadenados-tarde','jingles-tonos-prioridad','enlatados')) {
                    Invoke-InstalledFixture $scenario
                }
            } finally { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue }
            if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Packaged fixtures changed the upgrade profile' }
        }
        if ($baselineVersion -eq '1.70.505-dev') {
            $original = [System.IO.File]::ReadAllBytes($cfg)
            try {
                $state.system.start_minimized = $true
                $state | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
                $minimizedHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
                Write-Host "BEGIN START MINIMIZED: $CandidateVersion, profile start_minimized=true"
                python packaging/diagnostics/windows-start-minimized.py $exe
                if ($LASTEXITCODE -ne 0) { throw 'Installed candidate did not start minimized' }
                if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $minimizedHash) { throw 'Minimized startup changed synthetic profile' }
                Write-Host "PASS START MINIMIZED: $CandidateVersion honored saved setting under SW_SHOWNORMAL"
            } finally {
                [System.IO.File]::WriteAllBytes($cfg, $original)
                $state.system.Remove('start_minimized')
            }
        }
        Install-Srb $baseFile $baselineVersion $entry.Commit
        Start-VerifySrb "$baselineVersion after rollback"
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Rollback changed synthetic profile' }
        Verify-AudioProfiles "after rollback to $baselineVersion"
        if ($ads614 -and $baselineVersion -eq '1.70.614-dev') {
            $env:QT_QPA_PLATFORM='offscreen'
            try { Invoke-InstalledFixture 'enlatados' }
            finally { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue }
            if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Enlatados fixture changed the rollback profile' }
        }
        if ($baselineVersion -in @('1.70.600-dev','1.70.610-dev','1.70.614-dev')) {
            Write-Host "PASS ENCODER PROFILE: $baselineVersion upgrade and rollback kept both encoder and server configuration files byte-for-byte; autoconnect stayed disabled."
        }
        Write-Host "PASS UPGRADE/ROLLBACK $baselineVersion -> $CandidateVersion -> $baselineVersion`: synthetic profile preserved byte-for-byte."
    }
    if ($clockFailure) { throw "Clock/PCM did not pass: $clockFailure" }
} finally {
    Remove-NetFirewallRule -DisplayName $rule
}
