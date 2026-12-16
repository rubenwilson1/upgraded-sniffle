"""Verify the installed Windows GUI starts minimized without an after-launch command."""
import argparse
import ctypes
import os
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys
import time


def check(exe, *, require_minimized):
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    for name in ('IsWindowVisible', 'IsIconic'):
        fn = getattr(user32, name)
        fn.argtypes = [wintypes.HWND]
        fn.restype = wintypes.BOOL
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 1  # SW_SHOWNORMAL: intentionally conflict with the profile.
    with subprocess.Popen([str(exe)], cwd=exe.parent, startupinfo=startup) as proc:
        try:
            def find_main():
                found = []
                @callback
                def scan(hwnd, _):
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value == proc.pid and user32.IsWindowVisible(hwnd):
                        title = ctypes.create_unicode_buffer(256)
                        user32.GetWindowTextW(hwnd, title, len(title))
                        if title.value == 'Servicios Radio Broadcaster - Perfil: Principal':
                            found.append(hwnd)
                    return True
                user32.EnumWindows(scan, 0)
                return found[0] if found else None
            log_path = Path(os.environ.get('LOCALAPPDATA', '')) / 'ServiciosRadioBroadcaster' / 'error.log'
            tray_marker = 'arranca en la bandeja del sistema'
            tray_seen_at = None

            def tray_logged():
                try:
                    return tray_marker in log_path.read_text(encoding='utf-8', errors='replace')
                except OSError:
                    return False

            end = time.monotonic() + 45
            while time.monotonic() < end:
                if proc.poll() is not None:
                    raise AssertionError(f'Broadcaster exited ({proc.returncode})')
                hwnd = find_main()
                if not hwnd and tray_logged():
                    # Directo a la bandeja: no debe haber ninguna ventana visible entre las demás.
                    tray_seen_at = tray_seen_at or time.monotonic()
                    if time.monotonic() - tray_seen_at >= 5:
                        if proc.poll() is not None:
                            raise AssertionError('Broadcaster exited while in the tray')
                        print('Installed startup from launcher SW_SHOWNORMAL: started directly in the notification area, no visible window', flush=True)
                        if not require_minimized:
                            return
                        return
                    time.sleep(.15)
                    continue
                if hwnd:
                    time.sleep(.15)  # allow the initial native notification to settle
                    first = bool(user32.IsIconic(hwnd))
                    time.sleep(3)
                    current = bool(user32.IsIconic(hwnd))
                    if proc.poll() is not None or not user32.IsWindowVisible(hwnd):
                        raise AssertionError('The main window did not stay open')
                    print(f'Installed startup from launcher SW_SHOWNORMAL: minimized initially={first}, after 3s={current}', flush=True)
                    if require_minimized and not (first and current):
                        raise AssertionError('Saved startup minimization was not honored')
                    return
                time.sleep(.15)
            raise AssertionError('No visible principal window from installed Broadcaster')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('--observe-only', action='store_true')
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('Windows is required')
    check(args.exe.resolve(strict=True), require_minimized=not args.observe_only)
