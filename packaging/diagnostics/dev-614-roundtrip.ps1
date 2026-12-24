[CmdletBinding()]
param(
  [Parameter(Mandatory)][string] $Baseline,
  [Parameter(Mandatory)][string] $Candidate,
  [Parameter(Mandatory)][string] $CandidateVersion,
  [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string] $CandidateCommit,
  [string] $BaselineVersion = '1.70.614-dev',
  [ValidatePattern('^[0-9a-f]{40}$')][string] $BaselineCommit = '45abf8934dd789e0737cbca9d1aa6c72fa2d45b1',
  [ValidatePattern('^[0-9a-f]{64}$')][string] $BaselineHash = '871cc2ffb5dbdef13d122da40c011ca7b479b4c4803d9dc33e88a34cddb53346'
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or !$IsWindows) {
    throw 'Solo en un runner Windows efímero. No ejecutar en el equipo de emisión.'
}
$Baseline = (Resolve-Path -LiteralPath $Baseline).Path
$Candidate = (Resolve-Path -LiteralPath $Candidate).Path
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Baseline).Hash -ine $BaselineHash) {
    throw "El instalador de reversión no es $BaselineVersion exacto."
}
Write-Host "SHA256 candidato: $((Get-FileHash -Algorithm SHA256 -LiteralPath $Candidate).Hash)"
$oldLocal = $env:LOCALAPPDATA
$oldRoaming = $env:APPDATA
$oldQtPlatform = $env:QT_QPA_PLATFORM
$root = Join-Path $env:RUNNER_TEMP ('fundidos-lego-roundtrip-' + [Guid]::NewGuid().ToString('N'))
$bin = Join-Path $root 'app'
$env:LOCALAPPDATA = Join-Path $root 'local'
$env:APPDATA = Join-Path $root 'roaming'
$stateRoot = Join-Path $env:LOCALAPPDATA 'ServiciosRadioBroadcaster'
$profile = Join-Path $stateRoot 'perfiles\DevProof614'
$cfg = Join-Path $profile 'radio_config.json'
$exe = Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule = 'No outbound for ' + (Split-Path -Leaf $root)
function Install-Exact([string] $path,[string] $version,[string] $commit) {
    $params = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/NORESTARTAPPLICATIONS',('/DIR="' + $bin + '"'))
    $p = Start-Process -FilePath $path -ArgumentList $params -PassThru
    if (!$p.WaitForExit(120000)) { taskkill /PID $p.Id /T /F; throw "Instalador de $version agotó el tiempo" }
    if ($p.ExitCode -ne 0) { throw "Error de instalación de ${version}: $($p.ExitCode)" }
    $build = Get-Content -LiteralPath (Join-Path $bin 'build_info.json') -Raw | ConvertFrom-Json
    if ($build.version -ne $version -or $build.commit -ne $commit) { throw 'Instalación de otra versión o revisión' }
    Write-Host "Instalado y verificado: $version $commit"
}
function Invoke-OffAir([string] $label) {
    $fatal = Join-Path $profile 'error_inicio.txt'
    $stages = Join-Path $profile 'tiempos_arranque.txt'
    $log = Join-Path $stateRoot 'error.log'
    foreach ($diag in @($fatal,$stages,$log)) {
        if (Test-Path -LiteralPath $diag) { Remove-Item -LiteralPath $diag -Force }
    }
    $p = Start-Process -FilePath $exe -ArgumentList @('--profile','DevProof614') -WorkingDirectory $bin -PassThru
    $ready = $false
    $entered = $false
    try {
        $deadline = [DateTime]::UtcNow.AddSeconds(45)
        do {
            Start-Sleep -Milliseconds 250
            $p.Refresh()
            if ($p.HasExited) { throw "$label se cerró: $($p.ExitCode)" }
            if (Test-Path -LiteralPath $fatal) { throw "$label registró un error de inicio" }
            if (!$entered -and (Test-Path -LiteralPath $log)) {
                try {
                    $entered = (Get-Content -LiteralPath $log -Raw) -match ('Arranque del programa: pid='+$p.Id+'\b')
                } catch [System.IO.IOException] {}
            }
            $ready = ($p.MainWindowHandle -ne 0 -and $p.Responding -and
                $p.MainWindowTitle -match 'DevProof614' -and $entered -and
                (Test-Path -LiteralPath $stages))
        } until ($ready -or [DateTime]::UtcNow -ge $deadline)
        if (!$ready) { throw "$label no abrió bien el perfil de prueba" }
        Write-Host "Abrió y respondió en perfil de laboratorio: $label"
    } catch {
        $p.Refresh()
        if (!$p.HasExited) {
            Write-Host "Diagnóstico sintético: plataforma=$env:QT_QPA_PLATFORM pid=$($p.Id) hwnd=$($p.MainWindowHandle) título=$($p.MainWindowTitle) responde=$($p.Responding) marca=$entered"
        }
        foreach ($diag in @($fatal,$stages,$log)) {
            if (Test-Path -LiteralPath $diag) {
                Write-Host (Split-Path -Leaf $diag)
                Get-Content -LiteralPath $diag -Tail 20 | ForEach-Object { Write-Host $_ }
            }
        }
        throw
    } finally {
        if (!$p.HasExited) { Stop-Process -Id $p.Id -Force; if (!$p.WaitForExit(10000)) { throw 'El proceso de prueba no terminó' } }
    }
}
try {
    # The workflow runs unrelated Qt checks offscreen. This check inspects a
    # native window, so do not inherit the workflow's offscreen backend.
    $env:QT_QPA_PLATFORM = 'windows'
    New-Item -ItemType Directory -Path $bin,$profile,$env:APPDATA | Out-Null
    $state = @{fades=@{enabled=$true;overlap=.10;'in'=0;'out'=0};
               folder_fades=@(@{name='Carpeta de prueba';folder=$profile;type='Música';recursive=$true;enabled=$true;overlap=.10;'in'=0;'out'=0});
               time_announcement=@{enabled=$false;fades=@{enabled=$true;overlap=.10;'in'=0;'out'=0};toks=@{enabled=$false;half=$true;hour=$true;volume=75}};
               remote_audio=@{receivers=@(@{name='Receptor sintético';bitrate=2001282;buffer_ms=200})};
               system=@{playlist_autoplay=$false;development_updates=$false;start_minimized=$false;
                        enlatados=@{enabled=$false;shows=@()}}}
    if ($BaselineVersion -in @('1.70.646-dev','1.70.655-dev')) {
        $state.folder_fades[0].overlap = .65
        $state.folder_fades[0].out = .65
        $state.system.publicidad_enabled = $false
        $state.time_announcement.minutes = @(0,30)
        $state.time_announcement.exclusions = @(@{days=@(2);schedules=@(@(20,30))},
                                                @{dates=@('2026-12-24');schedules=@(@(18,30))})
        $state.time_announcement.toks.generated = 1
        $state.time_announcement.toks.exclusions = @(@{days=@(2);schedules=@(@(20,29));mode='Reproducir en superposición'})
        $state.scheduler = @{paused=$true;events=@(
            @{name='Retransmisión sintética';kind='Normal';action='Iniciar retransmisión';param='http://127.0.0.1:9/original.wav';disabled=$true;dtmf_enabled=$true;dtmf_code='9';schedules=@(@{days=@(2);time='20:00:00'})},
            @{name='Vuelta sintética';kind='Normal';action='Iniciar retransmisión';param='http://127.0.0.1:9/return.wav';disabled=$true;schedules=@(@{days=@(2);time='20:30:01'})})}
    }
    $state | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
    $profileJson = Join-Path $profile 'server_config.json'
    [IO.File]::WriteAllText($profileJson, '{"default_bind_host":"127.0.0.1","default_max_listeners":7,"encoders":{},"tls":{},"distribution":{}}')
    $serverHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $profileJson).Hash
    function Assert-ServerUnchanged {
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $profileJson).Hash -ne $serverHash) { throw 'Cambió la configuración del servidor sintético' }
    }
    $adsJson = Join-Path $profile 'publicidad-borrador.json'
    $adsHash = $null
    if ($BaselineVersion -in @('1.70.646-dev','1.70.655-dev')) {
        # Existing advertising setup stays byte-for-byte unchanged; the profile
        # above keeps advertising disabled and the firewall blocks all emission.
        [IO.File]::WriteAllText($adsJson, '{"spots":[],"times":[{"name":"Pase sintético","days":"1,2,3,4,5,6,7","time":"19:25:00","immediate":true}],"block":{"actions":[{"kind":"MF","value":"11","after":1}],"exclusions":{"dates":["2026-12-27"],"days":[],"hours":[2]}},"fillers":[],"general":[]}')
        $adsHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $adsJson).Hash
    }
    function Assert-PublicidadUnchanged {
        if ($adsHash -and (Get-FileHash -Algorithm SHA256 -LiteralPath $adsJson).Hash -ne $adsHash) {
            throw 'Cambió la configuración preexistente de Publicidad'
        }
    }
    $original = [IO.File]::ReadAllBytes($cfg)
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
    New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
    Install-Exact $Baseline $baselineVersion $baselineCommit
    Invoke-OffAir "$BaselineVersion antes del ensayo"
    Assert-ServerUnchanged
    Assert-PublicidadUnchanged
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $hash) { throw "$BaselineVersion alteró el perfil base" }
    Install-Exact $Candidate $CandidateVersion $CandidateCommit
    Invoke-OffAir $CandidateVersion
    Assert-ServerUnchanged
    Assert-PublicidadUnchanged
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $hash) { throw 'El candidato alteró el perfil sin guardar' }
    [IO.File]::WriteAllBytes($cfg,$original)
    Install-Exact $Baseline $baselineVersion $baselineCommit
    Invoke-OffAir "$BaselineVersion tras restaurar el perfil original"
    Assert-ServerUnchanged
    Assert-PublicidadUnchanged
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $hash) { throw 'No se recuperó el perfil original' }
    Write-Host "PASS $BaselineVersion -> candidato -> $BaselineVersion y hash exacto del perfil anterior"
    if ($adsHash) {
        Write-Host "PASS Publicidad preexistente: SHA256 sin cambios ($adsHash)"
        Write-Host 'PASS perfil sintético: exclusiones de voz, modo de señal, detector, horario y vuelta programada sin cambios'
    }
} finally {
    Remove-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
    $env:LOCALAPPDATA = $oldLocal
    $env:APPDATA = $oldRoaming
    if ($null -eq $oldQtPlatform) { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue }
    else { $env:QT_QPA_PLATFORM = $oldQtPlatform }
}
