# Run only in a disposable Windows validation environment after packaging.
param([Parameter(Mandatory)][string]$FrozenExe)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $FrozenExe).Path
$root = Join-Path ([System.IO.Path]::GetTempPath()) ('SRB_WAV_TEST_' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root | Out-Null
try {
    $fixture = @'
from pathlib import Path
import math, struct, wave
for name,rate,ch in [('entrada-mono',48000,1),('entrada-estereo',44100,2)]:
    with wave.open(name+'.wav','wb') as f:
        f.setparams((ch,2,rate,0,'NONE','none'))
        f.writeframes(b''.join(struct.pack('<h',round(15000*math.sin(2*math.pi*357*j/rate)))*ch for j in range(2049)))
'@
    Push-Location $root
    try {
        $fixture | python -
        if ($LASTEXITCODE -ne 0) { throw 'No se creó la prueba sintética' }
        foreach ($mode in 'mono','estereo') {
            $src = "entrada-$mode.wav"
            $dst = "procesado-$mode.wav"
            $before = (Get-FileHash -LiteralPath $src).Hash
            $p = Start-Process -FilePath $exe -ArgumentList @('--input',$src,'--output',$dst) -PassThru
            if (!$p.WaitForExit(45000)) { $p.Kill(); throw 'El Procesor agotó su plazo' }
            if ($p.ExitCode -ne 0 -or !(Test-Path -LiteralPath $dst)) { throw 'No se creó la copia WAV' }
            if ((Get-FileHash -LiteralPath $src).Hash -ne $before) { throw 'Cambió el original' }
            $after = (Get-FileHash -LiteralPath $dst).Hash
            $p = Start-Process -FilePath $exe -ArgumentList @('--input',$src,'--output',$dst) -PassThru
            if (!$p.WaitForExit(45000)) { $p.Kill(); throw 'El ensayo de destino existente agotó su plazo' }
            if ($p.ExitCode -eq 0 -or (Get-FileHash -LiteralPath $dst).Hash -ne $after) { throw 'Se aceptó o cambió un destino existente' }
        }
        @'
import wave
for name,rate in [('mono',48000),('estereo',44100)]:
    with wave.open('procesado-'+name+'.wav','rb') as w:
        assert (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes()) == (2,2,rate,2049)
        assert any(w.readframes(2049))
print('PASS frozen WAV mono/estereo, cola parcial y original intacto')
'@ | python -
        if ($LASTEXITCODE -ne 0) { throw 'El PCM de la copia no cumple el contrato' }
    } finally { Pop-Location }
} finally { Remove-Item -LiteralPath $root -Recurse -Force }
