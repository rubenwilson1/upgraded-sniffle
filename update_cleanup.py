"""Close and remove only the current updater's own downloaded installer on Windows."""
import os
import re
import stat
import subprocess
import tempfile

UPDATE_PREFIX = 'RadioBroadcasterUpdate-'
WINDOWS_ASSETS = frozenset({'ServiciosRadioBroadcaster_Setup.exe', 'ServiciosRadioBroadcaster_Setup_DEV.exe'})


def owned_update_file(path, temp_root=None):
    """Reject files outside the exact format of our immediate temp child."""
    path = os.path.abspath(path)
    folder, asset = os.path.split(path)
    root = os.path.abspath(temp_root if temp_root is not None else tempfile.gettempdir())
    return (asset in WINDOWS_ASSETS and os.path.normcase(os.path.dirname(folder)) == os.path.normcase(root)
            and re.fullmatch(re.escape(UPDATE_PREFIX) + r'[a-z0-9_]{8}', os.path.basename(folder)) is not None)


def cleanup_download(path, temp_root=None):
    if not owned_update_file(path, temp_root):
        return False
    folder = os.path.dirname(os.path.abspath(path))
    try:
        mode = os.lstat(folder)
        if not stat.S_ISDIR(mode.st_mode) or getattr(mode, 'st_file_attributes', 0) & 0x400:
            return False
        filename = os.lstat(path)
        if not stat.S_ISREG(filename.st_mode) or getattr(filename, 'st_file_attributes', 0) & 0x400:
            return False
        os.unlink(path)
        os.rmdir(folder)  # no recursion, even if another file appeared
        return True
    except OSError:
        return False


def windows_update_script(path, base, app_pid, temp_root=None):
    if not owned_update_file(path, temp_root):
        raise ValueError('El instalador no está en la carpeta temporal de la actualización')
    path = os.path.abspath(path)
    folder = os.path.dirname(path)

    def literal(value):
        return "'" + value.replace("'", "''") + "'"

    args = subprocess.list2cmdline(['/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
                                   '/NOCLOSEAPPLICATIONS', '/RELANZAR', '/DIR=' + base])
    return f'''$installer = {literal(path)}
$folder = {literal(folder)}
function Is-PlainItem($item) {{
    return $null -ne $item -and (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0)
}}
try {{
    Wait-Process -Id {int(app_pid)} -ErrorAction SilentlyContinue
    $dirInfo = Get-Item -LiteralPath $folder -Force -ErrorAction Stop
    $fileInfo = Get-Item -LiteralPath $installer -Force -ErrorAction Stop
    if (!(Is-PlainItem $dirInfo) -or !$dirInfo.PSIsContainer -or !(Is-PlainItem $fileInfo) -or $fileInfo.PSIsContainer) {{
        throw 'Unexpected update path'
    }}
    $setup = Start-Process -FilePath $installer -ArgumentList {literal(args)} -PassThru -ErrorAction Stop
    $setup.WaitForExit()
}} finally {{
    for ($i = 0; $i -lt 20; $i++) {{
        try {{
            $dirInfo = Get-Item -LiteralPath $folder -Force -ErrorAction SilentlyContinue
            if (!(Is-PlainItem $dirInfo) -or !$dirInfo.PSIsContainer) {{ break }}
            $fileInfo = Get-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
            if ($fileInfo) {{
                if (!(Is-PlainItem $fileInfo) -or $fileInfo.PSIsContainer) {{ break }}
                [IO.File]::Delete($installer)
            }}
            if ([IO.Directory]::GetFileSystemEntries($folder).Count -eq 0) {{
                [IO.Directory]::Delete($folder, $false)
            }}
            break
        }} catch {{ Start-Sleep -Milliseconds 250 }}
    }}
}}'''
