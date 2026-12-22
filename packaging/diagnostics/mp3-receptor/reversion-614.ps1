[CmdletBinding()]
param(
  [Parameter(Mandatory)][string] $Baseline,
  [Parameter(Mandatory)][string] $Candidate,
  [Parameter(Mandatory)][string] $CandidateVersion,
  [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string] $CandidateCommit
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or !$IsWindows) {
    throw 'Solo en un runner Windows efímero. No ejecutar en el equipo de emisión.'
}
$Baseline = (Resolve-Path -LiteralPath $Baseline).Path
$Candidate = (Resolve-Path -LiteralPath $Candidate).Path
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Baseline).Hash -ine '871cc2ffb5dbdef13d122da40c011ca7b479b4c4803d9dc33e88a34cddb53346') {
    throw 'El instalador de reversión no es la 614 exacta.'
}
Write-Host "SHA256 candidato: $((Get-FileHash -Algorithm SHA256 -LiteralPath $Candidate).Hash)"
$oldLocal = $env:LOCALAPPDATA
$oldRoaming = $env:APPDATA
$root = Join-Path $env:RUNNER_TEMP ('mp3-roundtrip-' + [Guid]::NewGuid().ToString('N'))
$bin = Join-Path $root 'app'
$env:LOCALAPPDATA = Join-Path $root 'local'
$env:APPDATA = Join-Path $root 'roaming'
$stateRoot = Join-Path $env:LOCALAPPDATA 'ServiciosRadioBroadcaster'
$profile = Join-Path $stateRoot 'perfiles\Mp3ReceiverTest'
$cfg = Join-Path $profile 'radio_config.json'
$exe = Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule = 'No outbound for ' + (Split-Path -Leaf $root)
$baselineVersion = '1.70.614-dev'
$baselineCommit = '45abf8934dd789e0737cbca9d1aa6c72fa2d45b1'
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
    $p = Start-Process -FilePath $exe -ArgumentList @('--profile','Mp3ReceiverTest') -WorkingDirectory $bin -PassThru
    try {
        $deadline = [DateTime]::UtcNow.AddSeconds(45)
        do {
            Start-Sleep -Milliseconds 250
            $p.Refresh()
            if ($p.HasExited) { throw "$label se cerró: $($p.ExitCode)" }
            if ($p.Responding -and $p.MainWindowTitle -match 'Mp3ReceiverTest') { break }
        } while ([DateTime]::UtcNow -lt $deadline)
        if (!$p.Responding -or $p.MainWindowTitle -notmatch 'Mp3ReceiverTest' -or (Test-Path -LiteralPath $fatal)) { throw "$label no abrió bien el perfil de prueba" }
        Write-Host "Abrió y respondió en perfil de laboratorio: $label"
    } finally {
        if (!$p.HasExited) { Stop-Process -Id $p.Id -Force; if (!$p.WaitForExit(10000)) { throw 'El proceso de prueba no terminó' } }
    }
}
try {
    New-Item -ItemType Directory -Path $bin,$profile,$env:APPDATA | Out-Null
    $state = @{remote_audio=@{receivers=@(@{name='MP3 antiguo de prueba'; bitrate=2001282; buffer_ms=200})};
               system=@{playlist_autoplay=$false;development_updates=$false}}
    $state | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
    $original = [IO.File]::ReadAllBytes($cfg)
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
    New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
    Install-Exact $Baseline $baselineVersion $baselineCommit
    Invoke-OffAir '614 antes del ensayo'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $hash) { throw 'La 614 alteró el perfil base' }
    Install-Exact $Candidate $CandidateVersion $CandidateCommit
    Invoke-OffAir 'candidato sin guardar cambios'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $hash) { throw 'El candidato alteró el perfil sin guardar' }
    # Emulate a saved fixed-rate code on the synthetic profile only. Never
    # ask the old build to connect using the new wire ID; restore the snapshot.
    $state.remote_audio.receivers[0].bitrate = 2101282
    $state | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
    Invoke-OffAir 'candidato con MP3 fijo guardado'
    [IO.File]::WriteAllBytes($cfg,$original)
    Install-Exact $Baseline $baselineVersion $baselineCommit
    Invoke-OffAir '614 tras restaurar el perfil original'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $hash) { throw 'No se recuperó el perfil original' }
    Write-Host 'PASS 614 -> candidato -> 614 y hash exacto del perfil anterior'
} finally {
    Remove-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
    $env:LOCALAPPDATA = $oldLocal
    $env:APPDATA = $oldRoaming
}
