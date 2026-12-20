param([Parameter(Mandatory)][string]$CopyLine)
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Hosted Windows test only' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$root=Join-Path $env:RUNNER_TEMP ('srb-peak-copy-'+[guid]::NewGuid().ToString('N'))
$cfg=Join-Path $root 'ServiciosRadioBroadcaster/principal'
New-Item -ItemType Directory -Path $cfg -Force | Out-Null
$env:LOCALAPPDATA=$root
'{"time_announcement":{"toks":{"volume":37,"file":"DO NOT COLLECT"}},"streaming_credentials":"DO NOT COLLECT"}' | Set-Content -LiteralPath (Join-Path $cfg 'radio_config.json') -Encoding utf8
'{"bands":[1,2,3,4],"gain":2,"protect":false}' | Set-Content -LiteralPath (Join-Path $cfg 'procesor-preescucha.json') -Encoding ascii
'{"ceiling_db":-1}' | Set-Content -LiteralPath (Join-Path $cfg 'procesor-techo.json') -Encoding ascii
'not for sharing' | Set-Content -LiteralPath (Join-Path $cfg 'remote-token.txt') -Encoding ascii
$encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes((Get-Content -LiteralPath $CopyLine -Raw -Encoding utf8)))
$std=Join-Path $root 'stdout';$err=Join-Path $root 'stderr'
$exe=(Get-Command powershell.exe -ErrorAction Stop).Source
$p=$null;$zip=$null
try {
    $p=Start-Process -FilePath $exe -ArgumentList '-NoProfile','-NoLogo','-STA','-EncodedCommand',$encoded -RedirectStandardOutput $std -RedirectStandardError $err -PassThru
    if(!$p.WaitForExit(20000)){throw 'The one-liner did not finish'}
    if($p.ExitCode -ne 0){throw ('Failed PowerShell: '+(Get-Content -LiteralPath $err -Raw))}
    $output=Get-Content -LiteralPath $std -Encoding utf8 | Where-Object { $_ -like 'Copia creada: *' } | Select-Object -Last 1
    if(!$output){throw 'The one-liner did not report a created archive'}
    $zip=$output.Substring('Copia creada: '.Length)
    if((Split-Path -LiteralPath $zip) -ne [Environment]::GetFolderPath('Desktop')){throw 'Not saved to the selected user Desktop'}
    $archive=[IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $names=@($archive.Entries | ForEach-Object Name | Sort-Object)
        if(Compare-Object @('procesor-preescucha.json','procesor-techo.json','senales-nivel.json') $names){throw 'Unexpected file set in the archive'}
        $reader=[IO.StreamReader]::new($archive.GetEntry('senales-nivel.json').Open())
        try {$volume=$reader.ReadToEnd() | ConvertFrom-Json} finally {$reader.Dispose()}
        if($volume.volumen_guardado -ne 37 -or $volume.volumen_efectivo -ne 37){throw 'Read incorrect or inferred volume'}
    } finally {$archive.Dispose()}
    Write-Host 'SRB-PEAK-COPY-PASS Windows PowerShell 5.1 actual one-line command, user Desktop, whitelist and exact volume.'
} finally {
    if($p -and !$p.HasExited){Stop-Process -Id $p.Id -Force}
    if($zip -and (Test-Path -LiteralPath $zip)){Remove-Item -LiteralPath $zip -Force}
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
