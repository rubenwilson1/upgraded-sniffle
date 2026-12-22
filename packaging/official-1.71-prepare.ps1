[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$private = $env:GITHUB_REF_NAME -eq 'validar-1.71-privada-compat-614'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or (!$private -and $env:GITHUB_REF_NAME -ne 'validar-oficial-1.71-final')) {
    throw 'Isolated official Windows build only'
}
$sourceCommit = 'a46269935611445930f049dc8a8b4811cd809a19'
$changes = @(git diff --name-only $sourceCommit HEAD)
if ($LASTEXITCODE -ne 0 -or (git rev-parse HEAD) -ne $env:GITHUB_SHA) { throw 'Cannot verify the source revision' }
$permitted = @('packaging/official-1.71-prepare.ps1', 'packaging/startup-upgrade-smoke.ps1', 'main_app.py', 'native_audio/test_playlist_export.py', 'native_audio/test_event_recording_windows.py', 'packaging/diagnostics/enlatado-alt-p.py', 'native_audio/test_window_visibility_commands.py', 'tests/test_hide_shortcut.py')
$adjustment = 'export-tab-focus+pending-mouse-controls+no-list-window-duplicates'
$mainBlob = 'a111ab5cbe1ecfb75dc811acab9808d10c7bdfd4'
if ($private) {
    $component = @{
        'enlatados.py' = '7b3ef00bc4b000274826b726b89c5bc20b85d025'
        'enlatados_folder_state.py' = '2086b423dba0eb37582ec3eccf4cba3ecde4fa6b'
        'enlatados_ui.py' = 'b3e186dee8b7efc044f0ffe6111ea61e5ad6644e'
    }
    foreach ($file in $component.Keys) {
        if ((git rev-parse "HEAD:$file") -ne $component[$file]) { throw "Wrong 614 Enlatados blob: $file" }
    }
    $permitted += @($component.Keys) + @('native_audio/test_enlatados_pcm.py', 'tests/test_enlatados_folder_state.py',
        'packaging/diagnostics/enlatados-ui.py', 'packaging/diagnostics/enlatados-614-compat.py',
        'packaging/diagnostics/windows-enlatados-614-migration.ps1', 'native_audio/test_informativo_windows.py',
        'packaging/diagnostics/informativo-hourly-pcm.py', 'packaging/diagnostics/pcm_cold_spectral_guard.py',
        'packaging/diagnostics/pcm_cold_spectral_witness.py')
    $mainBlob = 'a5dc106b7e3b004487b98be71f26d98f0112b468'
    $adjustment += '+enlatados-subcarpetas-614+marca-pcm-frio+drenaje-boletin'
}
if ($changes.Count -ne $permitted.Count -or @($changes | Where-Object { $_ -notin $permitted }).Count -ne 0) {
    throw ('Product or workflow changes found against the exact 600-dev source: ' + ($changes -join ', '))
}
if ((git rev-parse HEAD:main_app.py) -ne $mainBlob) { throw 'Application source differs from the audited 600 plus the approved accessibility changes' }
$dist = 'dist/ServiciosRadioBroadcaster'
$versionFile = Join-Path $dist 'version.txt'
$buildFile = Join-Path $dist 'build_info.json'
$oldInfo = Get-Content -LiteralPath $buildFile -Raw | ConvertFrom-Json
if ($oldInfo.commit -ne $env:GITHUB_SHA -or $oldInfo.branch -ne $env:GITHUB_REF_NAME -or $oldInfo.version -ne $env:SRB_VERSION) {
    throw 'Wrong pre-existing staging metadata'
}
Set-Content -LiteralPath $versionFile -Encoding ascii '1.71.0'
@{version='1.71.0'; branch=$env:GITHUB_REF_NAME; commit=$env:GITHUB_SHA; product_source=$sourceCommit; product_adjustment=$adjustment} |
    ConvertTo-Json | Set-Content -LiteralPath $buildFile -Encoding utf8
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path -LiteralPath $iscc)) { throw 'Inno Setup is not available' }
& $iscc '/DAppVersion=1.71.0' '/DSetupName=ServiciosRadioBroadcaster_Setup' installer.iss | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'Building the official installer failed' }
$path = (Resolve-Path -LiteralPath 'installer-output/ServiciosRadioBroadcaster_Setup.exe').Path
$metadata = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($path)
$resourceVersion = [string]$metadata.ProductVersion
if ($private) {
    # Inno Setup pads the text version resource with ASCII spaces. Compare
    # the exact revision after stripping only that fixed resource padding.
    $resourceVersion = $resourceVersion.TrimEnd([char]0x20)
}
$size = (Get-Item -LiteralPath $path).Length
if ($resourceVersion -cne '1.71.0') {
    throw "Wrong official installer version: [$resourceVersion] from resource [$($metadata.ProductVersion)]"
}
if ($size -lt 200MB) { throw "Official installer too small: $size bytes" }
Write-Host "PASS INSTALLER RESOURCE: version [$resourceVersion], $size bytes."
Write-Host "PASS OFFICIAL SOURCE: 1.71.0 from exact 600-dev product $sourceCommit; adjustments: $adjustment."
$path
