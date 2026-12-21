[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:GITHUB_REF_NAME -ne 'validar-oficial-1.71-tab') {
    throw 'Isolated official Windows build only'
}
$sourceCommit = 'a46269935611445930f049dc8a8b4811cd809a19'
$changes = @(git diff --name-only $sourceCommit HEAD)
if ($LASTEXITCODE -ne 0 -or (git rev-parse HEAD) -ne $env:GITHUB_SHA) { throw 'Cannot verify the source revision' }
$permitted = @('packaging/official-1.71-prepare.ps1', 'packaging/startup-upgrade-smoke.ps1', 'main_app.py', 'native_audio/test_playlist_export.py')
if ($changes.Count -ne $permitted.Count -or @($changes | Where-Object { $_ -notin $permitted }).Count -ne 0) {
    throw ('Product or workflow changes found against the exact 600-dev source: ' + ($changes -join ', '))
}
if ((git rev-parse HEAD:main_app.py) -ne '981861b79effaf4271b3e225a475ce110716f9de') { throw 'Application source differs from the audited 600 plus Export Tab focus correction' }
$dist = 'dist/ServiciosRadioBroadcaster'
$versionFile = Join-Path $dist 'version.txt'
$buildFile = Join-Path $dist 'build_info.json'
$oldInfo = Get-Content -LiteralPath $buildFile -Raw | ConvertFrom-Json
if ($oldInfo.commit -ne $env:GITHUB_SHA -or $oldInfo.branch -ne $env:GITHUB_REF_NAME -or $oldInfo.version -ne $env:SRB_VERSION) {
    throw 'Wrong pre-existing staging metadata'
}
Set-Content -LiteralPath $versionFile -Encoding ascii '1.71.0'
@{version='1.71.0'; branch=$env:GITHUB_REF_NAME; commit=$env:GITHUB_SHA; product_source=$sourceCommit; product_adjustment='export-tab-focus'} |
    ConvertTo-Json | Set-Content -LiteralPath $buildFile -Encoding utf8
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path -LiteralPath $iscc)) { throw 'Inno Setup is not available' }
& $iscc '/DAppVersion=1.71.0' '/DSetupName=ServiciosRadioBroadcaster_Setup' installer.iss | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'Building the official installer failed' }
$path = (Resolve-Path -LiteralPath 'installer-output/ServiciosRadioBroadcaster_Setup.exe').Path
$metadata = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($path)
if ($metadata.ProductVersion -ne '1.71.0' -or (Get-Item -LiteralPath $path).Length -lt 200MB) {
    throw "Wrong official installer metadata: $($metadata.ProductVersion)"
}
Write-Host "PASS OFFICIAL SOURCE: 1.71.0 from exact 600-dev product $sourceCommit; plus Export Tab focus only."
$path
