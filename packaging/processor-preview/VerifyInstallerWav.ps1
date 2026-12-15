# This runs a real setup and uninstaller in a disposable Windows test runner only.
param([Parameter(Mandatory)][string]$Installer)
$ErrorActionPreference = 'Stop'
if ($env:SRB_PROC_DISPOSABLE -ne '1') { throw 'Solo Windows desechable; no probar en el equipo de antena.' }
$setup = (Resolve-Path -LiteralPath $Installer).Path
$root = Join-Path ([System.IO.Path]::GetTempPath()) ('SRB_PROC_SETUP_' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root | Out-Null
$dest = Join-Path $root 'instalación de prueba'
$fake497 = Join-Path $root 'ServiciosRadioBroadcaster'
$profile = Join-Path $root 'perfil de Broadcaster'
New-Item -ItemType Directory -Path $fake497,$profile | Out-Null
$oldLocal = $env:SRB_MAIN_DATA_DIR
$env:SRB_MAIN_DATA_DIR = $profile
$markers = @((Join-Path $fake497 'version.txt'),(Join-Path $profile 'radio_config.json'))
Set-Content -LiteralPath $markers[0] -Encoding ascii -Value '1.70.497-dev fixture'
Set-Content -LiteralPath $markers[1] -Encoding ascii -Value '{"srb_synthetic_profile":true}'
$before = @($markers | ForEach-Object { (Get-FileHash -LiteralPath $_).Hash })
$firewallRule = 'Procesor WAV offline validation ' + [guid]::NewGuid()
$blockCreated = $false
$uninstallSucceeded = $false
function Run-Bounded($file, [string[]]$argsList) {
    $p = Start-Process -FilePath $file -ArgumentList $argsList -PassThru
    if (!$p.WaitForExit(90000)) { $p.Kill(); throw 'El instalador o desinstalador agotó su plazo' }
    if ($p.ExitCode -ne 0) { throw "Falló el instalador o desinstalador: $($p.ExitCode)" }
}
try {
    Run-Bounded $setup @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/NOCLOSEAPPLICATIONS','/NORESTARTAPPLICATIONS',('/DIR="' + $dest + '"'))
    $exe = Join-Path $dest 'ProcesorPruebaWav.exe'
    $uninstaller = Join-Path $dest 'unins000.exe'
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'No se instaló la prueba WAV' }
    if (Test-Path -LiteralPath (Join-Path $dest 'ServiciosRadioBroadcaster.exe')) { throw 'Se instaló Broadcaster por error' }
    New-NetFirewallRule -DisplayName $firewallRule -Direction Outbound -Program $exe -Action Block -Profile Any | Out-Null
    $blockCreated = $true
    & (Join-Path $PSScriptRoot 'VerifyFrozenWav.ps1') -FrozenExe $exe
    Run-Bounded $uninstaller @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
    $uninstallSucceeded = $true
    if (Test-Path -LiteralPath $exe) { throw 'La desinstalación dejó la prueba WAV' }
    for ($i=0; $i -lt $markers.Length; $i++) {
        if ((Get-FileHash -LiteralPath $markers[$i]).Hash -ne $before[$i]) { throw 'Cambió un marcador del perfil desechable' }
    }
    if ((Get-ChildItem -LiteralPath $profile -Recurse -File).Count -ne 1) { throw 'La prueba escribió en el perfil desechable de Broadcaster' }
} finally {
    if ($blockCreated) { Remove-NetFirewallRule -DisplayName $firewallRule }
    if ($null -eq $oldLocal) { Remove-Item Env:SRB_MAIN_DATA_DIR -ErrorAction SilentlyContinue } else { $env:SRB_MAIN_DATA_DIR = $oldLocal }
    if (!$uninstallSucceeded -and $dest -and (Test-Path -LiteralPath (Join-Path $dest 'unins000.exe'))) {
        try { Run-Bounded (Join-Path $dest 'unins000.exe') @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART') } catch { Write-Warning $_ }
    }
    # Inno's detached cleanup can still be removing its directory after the launcher exits.
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        if (!(Test-Path -LiteralPath $root)) { break }
        try { Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction Stop } catch {
            if (Test-Path -LiteralPath $root) { Start-Sleep -Milliseconds 250 }
        }
    }
    if (Test-Path -LiteralPath $root) { throw 'No se pudo limpiar la carpeta temporal de la prueba' }
}
Write-Host 'PASS instalación y desinstalación separadas; copia WAV con salida saliente bloqueada.'
