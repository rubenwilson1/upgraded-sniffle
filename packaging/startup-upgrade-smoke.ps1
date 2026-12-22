[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Baseline,
    [Parameter(Mandatory)][string] $Candidate,
    [Parameter(Mandatory)][string] $CandidateVersion
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Disposable hosted Windows runner only' }
# Keep the timezone/PCM proof independent of installation and rollback.
$private = $env:GITHUB_REF_NAME -eq 'validar-1.71-privada-compat-614'
$official = $private -or $env:GITHUB_REF_NAME -eq 'validar-oficial-1.71-final'
$expectedAdjustment = 'export-tab-focus+pending-mouse-controls+no-list-window-duplicates'
if ($private) { $expectedAdjustment += '+enlatados-subcarpetas-614+marca-pcm-frio+drenaje-boletin' }
$transportFile = (Resolve-Path -LiteralPath $Candidate).Path
if ($official) {
    $Candidate = & (Join-Path $PSScriptRoot 'official-1.71-prepare.ps1')
    $CandidateVersion = '1.71.0'
}
$baselines = @(
    @{ Version = '1.70.503-dev'; Sha256 = '1948a3a09e4d7297cf7b19cc082a0477f7de83745f8dbc7d23fb8eb5f56f9495' },
    @{ Version = '1.70.505-dev'; Sha256 = '769e487cf15f104f9e742b73fe646f04c035c683f38e532fdfe4e9b9e4d90d8a' },
    @{ Version = '1.70.517-dev'; Sha256 = '091309d46b5ad91d827967f7abcb7477f046da92be60848856ef44534bd9e2fd' },
    @{ Version = '1.70.532-dev'; Sha256 = '7dafd348b9a5afad9c74ae2fef3adcfbb43f278651e2b02bcfaefd946a58604c' },
    @{ Version = '1.70.534-dev'; Sha256 = '3254b5f4c6aff758496cc0d4bb8a5cb7f65affaa233c727913012f42a7268819' },
    @{ Version = '1.70.536-dev'; Sha256 = '2288ac8363ea76f7b6c19825898878b03fed270385197fe54ac9d61552f0e25a' },
    @{ Version = '1.70.541-dev'; Sha256 = '9b080612b79e09269243f820fe61e21c58a69708b1a3cc734993fd19f39e2bab' },
    @{ Version = '1.70.546-dev'; Sha256 = '6efd54ee4b0d9473b6f03a03d11361f5db3bcc80ced3fec01602f4597fd0437b' },
    @{ Version = '1.70.549-dev'; Sha256 = '8e5c830a59db2936c9cfd337fec755b63845ccb6ca604a6129ca5b95fa38c148' },
    @{ Version = '1.70.551-dev'; Sha256 = '0f5f1083073b959add3d649bbd178e2b52e7d0454ee13da3a4b1228af06eb067' },
    @{ Version = '1.70.552-dev'; Sha256 = 'ba48c6e7be71700a60c37b554958bf46424bf0483b0d239ba1ea1a44cd30fb95' },
    @{ Version = '1.70.556-dev'; Sha256 = 'e3bc823e6b2a0144ccf99463d2d195188de91fef1bc9fe8c973a714bb1c2556e' },
    @{ Version = '1.70.559-dev'; Sha256 = '996461ac23a319bf16107059d47c701a7e0165dba4b2c461881782873f5daedf' },
    @{ Version = '1.70.562-dev'; Sha256 = '5c77cff40602225811ffd1edfc4ca5777e9fd487100f9e387178b52958298223' },
    @{ Version = '1.70.563-dev'; Sha256 = 'df0bfa4fa2b267ad8e7c18894eefbc19412e4216d48a9d2f6a92e0f7ec74e440' },
    @{ Version = '1.70.567-dev'; Sha256 = '2665af552f5ab6d08f26a051bdd70b853f9e8a774cf9db52a636db77654f58f0' },
    @{ Version = '1.70.570-dev'; Sha256 = 'c2e45c3092a4efc674e35ae666efb84bda42e8bb5e5ad33bfd947b483ce2f9e1' },
    @{ Version = '1.70.572-dev'; Sha256 = '962d405fb589cf81e50679f53512a2833c387759c494f16340944a6e76e2be3b' },
    @{ Version = '1.70.583-dev'; Sha256 = '386eeeb9037827edbbe4adf812e74fa5d731dadec424056ae94676f96c7da0e4' },
    @{ Version = '1.70.585-dev'; Sha256 = '8e503b899568543824c05aa15f14babdc85f0bb5485a8be8aed3fb38749b6dad' },
    @{ Version = '1.70.588-dev'; Sha256 = '3d1cc424290da24e18750139c74cb4a9d9f5ece4ae4275498bf29c30ea5e3910' },
    @{ Version = '1.70.589-dev'; Sha256 = 'f3253054bc3af6a5236389540723cde7aa86957609615753ab55859994499442' },
    @{ Version = '1.70.593-dev'; Sha256 = 'ef13dab3b4136405e9444672f20a3e70ae9d82def7c605d796eb4c7d69b43037' },
    @{ Version = '1.70.597-dev'; Sha256 = '6208ce074734a8be77579a1c7d4e54d453381d01a859aeb0415e0aa9d9f16e74' }
)
if ($official) {
    # Start the migration at the current stable and the exact dev build users may already have.
    $baselines = @(
        @{ Version = '1.70.156'; Sha256 = 'f9d1e03b3eb5de32227c1ff0876956baa5dbd1bf0c69a4db82c583edecdde7ab'; Asset = 'ServiciosRadioBroadcaster_Setup.exe'; Commit = '4f88e1993ed4ad9ae7c38b3fe2362793f404baa3' },
        @{ Version = '1.70.600-dev'; Sha256 = '9cb383dfb48e4b4cf0c175a65f163732c2ad1248e24d39f4e4e43efeb275e6aa'; Asset = 'ServiciosRadioBroadcaster_Setup_DEV.exe'; Commit = 'a46269935611445930f049dc8a8b4811cd809a19' }
    ) + $baselines
    if ($private) {
        # Intentional matrix: the three exact starting builds under review.
        $baselines = @($baselines[0], $baselines[1], @{
            Version = '1.70.614-dev'; Sha256 = '871cc2ffb5dbdef13d122da40c011ca7b479b4c4803d9dc33e88a34cddb53346'
            Asset = 'ServiciosRadioBroadcaster_Setup_DEV.exe'; Commit = '45abf8934dd789e0737cbca9d1aa6c72fa2d45b1'
        })
        $baselines[0].Size = 274350715
        $baselines[1].Size = 287748531
        $baselines[2].Size = 287730632
    }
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
        if ($official -and (Get-Content -LiteralPath (Join-Path $bin 'version.txt') -Raw).Trim() -ne $version) {
            throw 'Installed updater version.txt differs from the real build'
        }
        if ($official -and $version -eq '1.71.0' -and ($info.product_source -ne 'a46269935611445930f049dc8a8b4811cd809a19' -or $info.product_adjustment -ne $expectedAdjustment)) {
            throw 'Official installer does not report the audited 600-dev product source'
        }
        Write-Host "PASS INSTALL $($info.version) from $($info.commit)"
    } finally {
        if (Test-Path -LiteralPath $setupLog) { Get-Content -LiteralPath $setupLog -Tail 15 }
    }
}
function Start-VerifySrb($label, $editorAction = $null) {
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
        if ($editorAction) {
            & (Join-Path $PSScriptRoot 'diagnostics/windows-enlatados-614-migration.ps1') -AppProcessId $p.Id -Profile $cfg -Action $editorAction
        }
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

function New-NestedProgramme {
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
    return @{
        id='lab-nested-614'; name='SRB compat 614'; enabled=$false; folder=$folder
        folder_mode='ordered'; folder_order=$files
        schedule_groups=@(@{weekdays=@(1,2,3); hours='18'; minutes='00'; seconds='00'})
        dated_schedule_groups=@(@{date='12-26'; hours='19'; minutes='00'; seconds='00'; folder=$folder; folder_file=$files[1]})
        next_folder_file=@{folder=$folder; token='srb-nested-614-unspent'; file=$files[0]}
    }
}
function Test-NestedProgramme($cfgPath,$original,[switch]$EditedPasses) {
    $saved = @( (Get-Content -LiteralPath $cfgPath -Raw | ConvertFrom-Json).system.enlatados.programmes )
    if ($saved.Count -ne 1 -or $saved[0].id -ne $original.id -or $saved[0].name -ne 'SRB compat 614 editado' -or $saved[0].enabled -ne $false) { throw 'Wrong programme after saved edit' }
    $s = $saved[0]
    $wantedOrder = if ($EditedPasses) { @($original.folder_order[1],$original.folder_order[0],$original.folder_order[2]) } else { $original.folder_order }
    if (($s.folder_order -join '|') -cne ($wantedOrder -join '|') -or $s.folder -cne $original.folder -or $s.folder_mode -cne 'ordered') { throw 'Wrong weekly folder order after saved edit' }
    if ($s.schedule_groups.Count -ne 1 -or ($s.schedule_groups[0].weekdays -join ',') -ne '1,2,3' -or $s.schedule_groups[0].hours -cne '18' -or $s.schedule_groups[0].minutes -cne '00' -or $s.schedule_groups[0].seconds -cne '00') { throw 'Wrong weekly schedule after saved edit' }
    if ($s.dated_schedule_groups.Count -ne 1) { throw 'Lost dated Enlatados slot' }
    foreach ($key in @('date','hours','minutes','seconds','folder','folder_file')) {
        if ($s.dated_schedule_groups[0].$key -cne $original.dated_schedule_groups[0][$key]) { throw "Changed dated Enlatados field $key" }
    }
    if ($EditedPasses) {
        if ($s.next_folder_file.folder -cne $original.folder -or $s.next_folder_file.file -cne $original.folder_order[1] -or
            $s.next_folder_file.token -notmatch '^[0-9a-f]{32}$' -or $s.next_folder_file.token -ceq $original.next_folder_file.token) { throw 'Explicit edited selection was not saved as a fresh one-shot' }
    } else {
        foreach ($key in @('folder','token','file')) {
            if ($s.next_folder_file.$key -cne $original.next_folder_file[$key]) { throw "Changed one-shot Enlatados field $key" }
        }
    }
    if (Test-Path -LiteralPath (Join-Path $data 'enlatados-proximo-usado.json')) { throw 'The isolated editor consumed a one-shot selection' }
    Write-Host 'PASS ENLATADOS PROFILE: weekly schedule and order, dated file and unused one-shot retained.'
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
        $assetName = if ($entry.Asset) { $entry.Asset } else { 'ServiciosRadioBroadcaster_Setup_DEV.exe' }
        $nested = $null
        if ($private -and $baselineVersion -eq '1.70.614-dev') {
            $nested = New-NestedProgramme
            $state.system.enlatados = @{programmes=@($nested); exclusions=@{}}
            $state | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
            $cfgHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
        }
        $baselineUrl = "https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v$baselineVersion/$assetName"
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
        if ($baselineVersion -in @('1.70.572-dev','1.70.583-dev','1.70.585-dev','1.70.588-dev','1.70.589-dev','1.70.593-dev','1.70.597-dev','1.70.156','1.70.600-dev','1.70.614-dev')) {
            $encoderProfile = Join-Path $data 'encoders_config.json'
            $serverProfile = Join-Path $data 'server_config.json'
            [System.IO.File]::WriteAllText($encoderProfile, '[{"id":"synthetic-encoder-1","name":"Disposable encoder","server_type":"Icecast Externo","host":"127.0.0.1","port":61999,"mount":"/proof","sc_listen_port":true,"auto_connect":false,"processed":false,"procesor":true,"agc":true}]')
            [System.IO.File]::WriteAllText($serverProfile, '{"default_bind_host":"127.0.0.1","default_max_listeners":7,"encoders":{},"tls":{},"distribution":{}}')
            $audioHashes['encoders_config.json'] = (Get-FileHash -Algorithm SHA256 -LiteralPath $encoderProfile).Hash
            $audioHashes['server_config.json'] = (Get-FileHash -Algorithm SHA256 -LiteralPath $serverProfile).Hash
        }
        Install-Srb $baseFile $baselineVersion $entry.Commit
        Start-VerifySrb "$baselineVersion with disposable existing presenter profile"
        if ($baselineVersion -in @('1.70.572-dev','1.70.583-dev','1.70.585-dev','1.70.588-dev','1.70.589-dev','1.70.593-dev','1.70.597-dev','1.70.156','1.70.600-dev','1.70.614-dev')) { Verify-AudioProfiles "before $baselineVersion upgrade" }
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw "$baselineVersion changed synthetic profile before upgrade" }
        Install-Srb $nextFile $CandidateVersion $env:GITHUB_SHA
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate installer changed synthetic profile' }
        Start-VerifySrb "$CandidateVersion after over-install from $baselineVersion"
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate startup changed synthetic profile' }
        Verify-AudioProfiles "after upgrade from $baselineVersion"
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
        if ($baselineVersion -in @('1.70.572-dev','1.70.583-dev','1.70.585-dev','1.70.588-dev','1.70.589-dev','1.70.593-dev','1.70.597-dev','1.70.156','1.70.600-dev','1.70.614-dev')) {
            Write-Host "PASS ENCODER PROFILE: $baselineVersion upgrade and rollback kept both encoder and server configuration files byte-for-byte; autoconnect stayed disabled."
        }
        if ($nested) {
            # Do not reuse the boot-only result as proof of editor compatibility.
            $beforeEdit = [System.IO.File]::ReadAllBytes($cfg)
            try {
                Install-Srb $nextFile $CandidateVersion $env:GITHUB_SHA
                Start-VerifySrb "$CandidateVersion installed editor and save from $baselineVersion" 'rename'
                Test-NestedProgramme $cfg $nested
                Start-VerifySrb "$CandidateVersion explicitly edit weekly order and next-only selection" 'edit-passes'
                Test-NestedProgramme $cfg $nested -EditedPasses
                $editedHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
                Install-Srb $baseFile $baselineVersion $entry.Commit
                Start-VerifySrb "$baselineVersion installed editor after rollback" 'verify'
                if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $editedHash) { throw 'Rollback changed the edited Enlatados profile' }
                Test-NestedProgramme $cfg $nested -EditedPasses
                Write-Host "PASS ENLATADOS EDIT/ROLLBACK $baselineVersion -> $CandidateVersion -> $baselineVersion"
            } finally { [System.IO.File]::WriteAllBytes($cfg, $beforeEdit) }
        }
        Write-Host "PASS UPGRADE/ROLLBACK $baselineVersion -> $CandidateVersion -> $baselineVersion`: synthetic profile preserved byte-for-byte."
    }
    if ($clockFailure) { throw "Clock/PCM did not pass: $clockFailure" }
    if ($official) {
        # The existing workflow hands off its single encrypted artifact using a fixed
        # internal transport path. The delivered payload is the verified official EXE.
        Copy-Item -LiteralPath $nextFile -Destination $transportFile -Force
        $delivery = (Get-FileHash -LiteralPath $transportFile -Algorithm SHA256).Hash
        if ($delivery -ne $nextHash) { throw 'Transport payload differs from the proven official installer' }
        Write-Host "PASS OFFICIAL TRANSPORT: 1.71.0 SHA256 $delivery"
    }
} finally {
    Remove-NetFirewallRule -DisplayName $rule
}
