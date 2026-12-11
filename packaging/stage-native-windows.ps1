param(
  [Parameter(Mandatory)] [string]$VerifiedBuild,
  [Parameter(Mandatory)] [string]$Output
)
$ErrorActionPreference = 'Stop'
$src = (Resolve-Path -LiteralPath $VerifiedBuild).Path
$dst = [IO.Path]::GetFullPath($Output)
if (Test-Path -LiteralPath $dst) { throw 'Use a new staging directory' }
$null = New-Item -ItemType Directory -Path $dst
Set-Content -Encoding ascii -LiteralPath (Join-Path $dst 'native-trial.marker') -Value 'SRB isolated trial distribution'
function Copy-Required([string]$InputName, [string]$OutputName = $InputName) {
  $from = Join-Path $src $InputName
  if (!(Test-Path -LiteralPath $from)) { throw "Missing native dependency: $InputName" }
  Copy-Item -LiteralPath $from -Destination (Join-Path $dst $OutputName) -Recurse
}
foreach ($name in @('srb_shell.exe','srb_audio.dll','Qt6Core.dll','Qt6Gui.dll','Qt6Widgets.dll','Qt6Network.dll',
                   'libssl-3-x64.dll','libcrypto-3-x64.dll','VSTBridge32.exe','VSTBridge64.exe','libmp3lame.dll',
                   'libmpg123-0.dll','LAME-licenses','lego.exe','version.txt','platforms','tls','third_party')) {
  Copy-Required $name
}
foreach ($name in @('D3Dcompiler_47.dll','opengl32sw.dll','iconengines','imageformats','styles','networkinformation','VCRUNTIME140.dll','VCRUNTIME140_1.dll','MSVCP140.dll','MSVCP140_1.dll','MSVCP140_2.dll')) {
  if (Test-Path -LiteralPath (Join-Path $src $name)) { Copy-Required $name }
}
Copy-Required '_internal/ffmpeg.exe' 'ffmpeg.exe'
Copy-Required '_internal/accessible_output2/lib/nvdaControllerClient64.dll' 'nvdaControllerClient64.dll'
Copy-Required '_internal/_sounddevice_data/portaudio-binaries/libportaudio64bit.dll' 'portaudio_x64.dll'
# Runtime roots plus the PE import closure for the Windows wheel used by CI.
# Do not redistribute the whole wheel: unrelated video libraries are not used
# by the native shell. A changed wheel needs a fresh import audit and smoke test.
$codecStems = @('libopus-', 'swresample-', 'avutil-', 'libvpl-',
                'libwinpthread-', 'libgcc_s_seh-', 'libstdc++-')
$codecSource = Join-Path $src '_internal/av.libs'
$null = New-Item -ItemType Directory -Path (Join-Path $dst 'av.libs')
foreach ($stem in $codecStems) {
  $selected = @(Get-ChildItem -LiteralPath $codecSource -File | Where-Object Name -Like "$stem*.dll")
  if ($selected.Count -ne 1) { throw "Expected exactly one native codec dependency: $stem" }
  Copy-Required ("_internal/av.libs/" + $selected[0].Name) ("av.libs/" + $selected[0].Name)
}
foreach ($crt in @('VCRUNTIME140.dll','VCRUNTIME140_1.dll','MSVCP140.dll','MSVCP140_1.dll','MSVCP140_2.dll')) {
  if (Test-Path -LiteralPath (Join-Path $dst $crt)) { continue }
  foreach ($candidate in @("_internal/$crt", "_internal/shiboken6/$crt")) {
    if (Test-Path -LiteralPath (Join-Path $src $candidate)) { Copy-Required $candidate $crt; break }
  }
}
$licenseMap = @{ accessible_output2 = 'nvda-client'; sounddevice = 'portaudio'; av = 'pyav-wrapper-license-only' }
foreach ($producer in $licenseMap.Keys) {
  $metadata = Get-ChildItem -LiteralPath (Join-Path $src '_internal') -Directory | Where-Object Name -Like "$producer-*.dist-info" | Select-Object -First 1
  if (!$metadata) { throw "Missing license metadata: $producer" }
  $licenseOutput = Join-Path $dst ('third_party/' + $licenseMap[$producer])
  $null = New-Item -ItemType Directory -Path $licenseOutput -Force
  $licenseFiles = @(Get-ChildItem -LiteralPath $metadata.FullName -File -Recurse | Where-Object Name -Match '^(LICENSE|COPYING|NOTICE)')
  if (!$licenseFiles) { throw "Missing license text: $producer" }
  foreach ($lic in $licenseFiles) { Copy-Item -LiteralPath $lic.FullName -Destination $licenseOutput }
}

$extras = Get-ChildItem -LiteralPath $dst -File -Recurse | Where-Object {
  $_.Name -match '^(python.*\.(dll|exe|zip)|.*\.(pyd|py|pyc)|ServiciosRadioBroadcaster.exe|radio_config.json|remote-key.pem)$'
}
if ($extras) { throw 'Unexpected Python runtime or profile material in native staging' }
Get-ChildItem -LiteralPath $dst -File -Recurse | Sort-Object FullName | ForEach-Object {
  $relative = [IO.Path]::GetRelativePath($dst, $_.FullName)
  "$( (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() )  $relative"
} | Set-Content -Encoding utf8 (Join-Path $dst 'native-manifest.sha256')

# Verify the launch guard without creating a session or touching a real profile.
function Assert-ProfileGuard([string]$Detail, [string]$Arguments, [int]$ExitCode) {
  $p = Start-Process -FilePath (Join-Path $dst 'srb_shell.exe') -ArgumentList $Arguments -WorkingDirectory $dst -Wait -PassThru -NoNewWindow
  if ($p.ExitCode -ne $ExitCode) { throw "Native profile guard: $Detail, exit $($p.ExitCode), expected $ExitCode" }
}
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('srb trial guard ' + [Guid]::NewGuid())
$null = New-Item -ItemType Directory -Path $fixture
try {
  Assert-ProfileGuard 'no explicit folder' '--trial-profile-check' 2
  Assert-ProfileGuard 'named profile' '--trial-profile-check --profile NeverOpen' 2
  $guard = '--trial-profile-check --data-dir "' + $fixture + '"'
  Assert-ProfileGuard 'unmarked folder' $guard 2
  Set-Content -Encoding ascii -LiteralPath (Join-Path $fixture 'trial-profile.marker') -Value 'Synthetic CI profile'
  Assert-ProfileGuard 'isolated folder with spaces' $guard 0
  Assert-ProfileGuard 'marked folder plus named profile' ($guard + ' --profile NeverOpen') 2
  if (@(Get-ChildItem -LiteralPath $fixture -Force).Count -ne 1) { throw 'Native profile guard wrote data' }
  Write-Host 'Native profile guard: no profile, named profile, unmarked folder, and marked trial folder OK'
} finally {
  Remove-Item -LiteralPath $fixture -Recurse -Force
}
