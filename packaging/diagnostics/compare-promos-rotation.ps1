param(
    [Parameter(Mandatory)][string]$Repo,
    [Parameter(Mandatory)][string]$NativeDirectory,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$Output,
    [ValidateRange(2,15)][int]$Repetitions = 6
)
$ErrorActionPreference = 'Stop'
$base = 'eeeb3f58eee109cbf9e5e630a8b0b25a343427b9'
$candidate = '02f58e2f1a5e2440f9a184213b3d44de7da11c89'
$paths = @('packaging/diagnostics/promos-lab.py','native_audio/test_promos_windows.py','promos.py','native_mixer.py')
& git -C $Repo diff --exit-code $base $candidate -- @paths
if ($LASTEXITCODE -ne 0) { throw 'Promos or fixture differs; do not mix variables' }
$root = Join-Path $env:RUNNER_TEMP ('promos-AB-' + [Guid]::NewGuid().ToString('n'))
$null = New-Item -ItemType Directory -Path $root, $Output -Force
$dlls = @('srb_audio.dll','libssl-3-x64.dll','libcrypto-3-x64.dll')
Get-FileHash -Algorithm SHA256 (Join-Path $NativeDirectory 'srb_audio.dll') | Format-List | Out-Host
$trees = @{}
$record = @()
try {
    foreach ($entry in @(@{name='base';sha=$base},@{name='candidate';sha=$candidate})) {
        $tree = Join-Path $root $entry.name
        & git -C $Repo worktree add --detach $tree $entry.sha
        if ($LASTEXITCODE -ne 0) { throw ('Could not create worktree ' + $entry.name) }
        $trees[$entry.name] = $tree
        $actual = (& git -C $tree rev-parse HEAD).Trim()
        if ($LASTEXITCODE -ne 0 -or $actual -ne $entry.sha) { throw 'Commit does not match' }
        foreach ($dll in $dlls) { Copy-Item -LiteralPath (Join-Path $NativeDirectory $dll) -Destination $tree }
    }
    for ($i=1; $i -le $Repetitions; $i++) {
        $order = if ($i % 2) { @('base','candidate') } else { @('candidate','base') }
        foreach ($key in $order) {
            $tree = $trees[$key]
            $log = Join-Path $Output ('{0}-{1}.log' -f $key, $i)
            $watch = [Diagnostics.Stopwatch]::StartNew()
            Push-Location $tree
            try {
                # Each invocation constructs its own temporary profile. Use the original strict assertions.
                $proc = Start-Process -FilePath $Python -ArgumentList @('-u','packaging/diagnostics/promos-lab.py','rotacion') -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
                if (!$proc.WaitForExit(45000)) { Stop-Process -Id $proc.Id -ErrorAction SilentlyContinue; $result = 'timeout' }
                else { $result = [string]$proc.ExitCode }
            } finally { Pop-Location }
            $stdout = Get-Content -LiteralPath $log -Raw
            $stderr = Get-Content -LiteralPath "$log.err" -Raw
            $record += [pscustomobject]@{branch=$key; round=$i; code=$result; seconds=$watch.Elapsed.TotalSeconds; strict_pass=($result -eq '0' -and $stdout -match 'PASS Promos rotacion')}
            Write-Host "PROMOS-WITNESS $key/$i code=$result"
            Write-Host $stdout
            Write-Host $stderr
        }
    }
    $record | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Output 'summary.json')
    $record | Format-Table | Out-Host
    if ($record | Where-Object { !$_.strict_pass }) { exit 1 }
} finally {
    foreach ($tree in $trees.Values) { & git -C $Repo worktree remove --force $tree }
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
