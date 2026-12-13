[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Baseline,
    [Parameter(Mandatory)][string] $Candidate,
    [Parameter(Mandatory)][string] $CandidateVersion
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Disposable hosted Windows runner only' }
$baselineHash = 'e35ea77a3afad74b23c5712871a33c13c8f7567f7ac10c8e0fadcdc420b01eed'
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Baseline).Hash -ine $baselineHash) { throw 'Wrong 466 installer bytes' }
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
$state = @{
    playlist = @('[SILENCIO: 7]');
    system = @{ playlist_autoplay = $false; development_updates = $false; seek_seconds = 17 };
    scheduler = @{ events = @(@{ name = 'Disposable event'; disabled = $true; action = 'Reproducir Archivo de Audio...' }) }
}
$state | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath $cfg -Encoding utf8NoBOM
$cfgHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash
$exe = Join-Path $bin 'ServiciosRadioBroadcaster.exe'
$rule = 'SRB disposable upgrade no network ' + [Guid]::NewGuid().ToString('N')
New-NetFirewallRule -DisplayName $rule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
try {
    Install-Srb $baseFile '1.70.466-dev'
    Start-VerifySrb '466 with disposable existing profile'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw '466 changed synthetic profile before upgrade' }
    Install-Srb $nextFile $CandidateVersion
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate installer changed synthetic profile' }
    Start-VerifySrb 'Candidate after over-install'
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $cfg).Hash -ne $cfgHash) { throw 'Candidate startup changed synthetic profile' }
    Write-Host 'Synthetic profile file preserved byte-for-byte across startup and upgrade.'
} finally {
    Remove-NetFirewallRule -DisplayName $rule
}
