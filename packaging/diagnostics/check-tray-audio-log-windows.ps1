param([Parameter(Mandatory)][string]$CopyLine)
$ErrorActionPreference='Stop'
if($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $PSVersionTable.PSVersion.Major -ne 5){throw 'Disposable PowerShell 5.1 CI only'}
$root=Join-Path $env:RUNNER_TEMP ('srb-tray-log-'+[guid]::NewGuid().ToString('N'))
$r=Join-Path $root 'ServiciosRadioBroadcaster'
New-Item -ItemType Directory -Path $r -Force | Out-Null
$env:LOCALAPPDATA=$root
$out=$null
try {
  $good='ocurrencia=2026-12-21T00:48:19.012345+00:00 tipo=playback_queue_empty canal=principal dato1=512 dato2=1024'
  $earlier='ocurrencia=2026-12-21T00:41:59.012345+00:00 tipo=playback_driver_underflow canal=principal dato1=7 dato2=1024'
  $extra='ocurrencia=2026-12-21T00:47:00.012345+00:00 tipo=receive_buffer_empty canal=INTERNAL_ENDPOINT dato1=512 dato2=1024'
  @($good,$earlier,$extra,'DO NOT COLLECT CREDENTIAL') | Set-Content -LiteralPath (Join-Path $r 'audio-diagnostics.log') -Encoding utf8
  'ocurrencia=2026-12-21T00:49:10.812345+00:00 tipo=mp3_gap_at_delivery canal=1 dato1=57000 dato2=24000' | Set-Content -LiteralPath (Join-Path $r 'audio-diagnostics.log.1') -Encoding utf8
  'DO NOT COLLECT CONFIGURATION' | Set-Content -LiteralPath (Join-Path $r 'radio_config.json') -Encoding utf8
  $runner=[ScriptBlock]::Create((Get-Content -LiteralPath $CopyLine -Raw -Encoding UTF8))
  $result=& $runner | Where-Object { $_ -like 'Informe creado: *' } | Select-Object -Last 1
  if(!$result){throw 'No output path spoken/displayed'}
  $out=$result.Substring('Informe creado: '.Length)
  $lines=@(Get-Content -LiteralPath $out -Encoding UTF8)
  if($lines.Count -ne 5 -or $lines[1] -ne 'Archivos de diagnostico encontrados: 2' -or $lines[2] -ne 'Eventos de audio coincidentes: 2' -or
     $lines[3] -ne '2026-12-21T00:48:19.012345+00:00; playback_queue_empty; principal; 512; 1024' -or
     $lines[4] -ne '2026-12-21T00:49:10.812345+00:00; mp3_gap_at_delivery; 1; 57000; 24000') {throw 'Wrong report scope'}
  if((Split-Path $out -Parent) -ne [Environment]::GetFolderPath('Desktop')){throw 'Expected Desktop report'}
  Remove-Item -LiteralPath $out -Force;$out=$null
  Remove-Item -LiteralPath (Join-Path $r 'audio-diagnostics.log'),(Join-Path $r 'audio-diagnostics.log.1') -Force
  $result=& $runner | Where-Object { $_ -like 'Informe creado: *' } | Select-Object -Last 1
  $out=$result.Substring('Informe creado: '.Length)
  $lines=@(Get-Content -LiteralPath $out -Encoding UTF8)
  if($lines.Count -ne 3 -or $lines[1] -ne 'Archivos de diagnostico encontrados: 0' -or $lines[2] -ne 'Eventos de audio coincidentes: 0'){throw 'Empty case not useful'}
  Write-Host 'SRB-TRAY-LOG PASS PowerShell 5.1 exact command: datetime scope, rotate, allowlist, Desktop, empty case.'
} finally {
  if($out -and (Test-Path -LiteralPath $out)){Remove-Item -LiteralPath $out -Force}
  Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
