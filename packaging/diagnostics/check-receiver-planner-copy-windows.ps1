param([Parameter(Mandatory)][string]$CopyLine)
$ErrorActionPreference='Stop'
if($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $PSVersionTable.PSVersion.Major -ne 5){throw 'Disposable PowerShell 5.1 fixture only'}
$root=Join-Path $env:RUNNER_TEMP ('srb-planner-copy-'+[guid]::NewGuid().ToString('N'))
$r=Join-Path $root 'ServiciosRadioBroadcaster\principal'
New-Item -ItemType Directory -Path $r -Force | Out-Null
$env:LOCALAPPDATA=$root
$out=$null
try {
  @{credentials='DO NOT COLLECT'; scheduler=@{paused=$true;events=@(
    @{name='Receiver example'; action=('Activar recepci'+[char]0x00F3+'n remota'); param='1'; immediate=$false; disabled=$true; connection_enabled=$true; dtmf_enabled=$false; connection_code='DO NOT COLLECT'; wait_minutes=4;wait_seconds=7;schedules=@(@{time='02:30:01'; days=@(0,6)});emission_dates=@('2026-12-21')},
    @{name='First relay'; action=('Iniciar retransmisi'+[char]0x00F3+'n'); param='https://private.example/path';times=@('03:00');days=@(0)},
    @{name='Outside scope'; action='Other'; param='DO NOT COLLECT'})}} | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $r 'radio_config.json') -Encoding UTF8
  $runner=[ScriptBlock]::Create((Get-Content -LiteralPath $CopyLine -Raw -Encoding UTF8))
  $result=& $runner | Where-Object { $_ -like 'Informe creado: *' } | Select-Object -Last 1
  if(!$result){throw 'No output path'}
  $out=$result.Substring('Informe creado: '.Length)
  $raw=Get-Content -LiteralPath $out -Raw -Encoding UTF8
  $export=$raw | ConvertFrom-Json
  if((Split-Path $out -Parent) -ne [Environment]::GetFolderPath('Desktop')){throw 'Expected Desktop report'}
  if($raw -match 'DO NOT COLLECT|private\.example|Outside scope'){throw 'Unexpected disclosure'}
  if(!$export.pausado -or $export.eventos.Count -ne 2){throw 'Unexpected count/status'}
  $e=$export.eventos[0]
  if($e.receptor -ne 1 -or $e.inmediato -or !$e.desactivado -or !$e.tono_conexion -or $e.tono_desconexion -or $e.espera_minutos -ne 4 -or $e.espera_segundos -ne 7 -or $e.fechas[0] -ne '2026-12-21' -or $e.horarios[0].hora -ne '02:30:01' -or ($e.horarios[0].dias -join ',') -ne '0,6'){throw 'Current rule mismatch'}
  if($export.eventos[1].horarios[0].hora -ne '03:00' -or $export.eventos[1].receptor){throw 'Legacy/relay mismatch'}
  Write-Host 'SRB-RECEIVER-PLANNER PASS PowerShell 5.1 exact command: current and legacy schedules, allowed fields only.'
} finally {
  if($out -and (Test-Path -LiteralPath $out)){Remove-Item -LiteralPath $out -Force}
  Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
