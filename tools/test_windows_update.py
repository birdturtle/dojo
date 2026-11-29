#!/usr/bin/env python3
"""Exercise the packaged Windows Tk launcher and unchanged batch updater on loopback only.

Builds a disposable next-version launcher, downloads it through the existing update UI,
checks its window title and installed bytes, and verifies settings/save sentinels survive.
No disc, game build, official matchmaking or production release is used.
"""
import argparse
import ctypes
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from make_release import HERE, version, launcher_sdl


def windows_for(executable):
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                  ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    found = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    def callback(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if handle:
            try:
                path = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(path))
                if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                    if os.path.normcase(path.value) == os.path.normcase(str(executable)):
                        title = ctypes.create_unicode_buffer(1024)
                        user32.GetWindowTextW(hwnd, title, len(title))
                        found.append((pid.value, title.value))
            finally:
                kernel32.CloseHandle(handle)
        return True
    user32.EnumWindows(callback_type(callback), 0)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--launcher', type=Path)
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('Run this acceptance test on Windows')
    current = version()
    parts = current.split('.')
    parts[-1] = str(int(parts[-1]) + 1)
    newer = '.'.join(parts)
    launcher = (args.launcher or Path(HERE) / 'dist' / ('Dojo-' + current) / 'Dojo.exe').resolve()
    with tempfile.TemporaryDirectory(prefix='dojo windows update ü ') as tmp:
        root = Path(tmp)
        install, served = root / 'installation with spaces', root / 'server'
        install.mkdir()
        served.mkdir()
        target = install / 'Dojo.exe'
        shutil.copy2(launcher, target)
        (install / 'toolchain').mkdir()
        stamp = Path(HERE) / 'toolchain/TOOLCHAIN_VERSION'
        shutil.copy2(stamp, install / 'toolchain/TOOLCHAIN_VERSION')
        (install / 'saves').mkdir()
        sentinel = install / 'saves/acceptance-save'
        sentinel.write_text('preserve')
        (install / 'launcher.json').write_text(json.dumps({'version': 2, 'auto_update': True,
                                                         'disc': 'acceptance-disc-selection'}))
        (install / 'build').mkdir()
        (install / 'build/dojo.ini').write_text('volume = 37\nbind_start = 30001 0 10028 0\noffline = 1\n')
        source = root / 'launcher.pyw'
        code = (Path(HERE) / 'launcher.pyw').read_text(encoding='utf-8')
        code, count = re.subn(r'^DOJO_VERSION = "[^"]+"', 'DOJO_VERSION = "' + newer + '"', code, count=1, flags=re.M)
        assert count == 1
        source.write_text(code, encoding='utf-8')
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--windowed',
                        '--name', 'Dojo', '--paths', HERE, '--distpath', str(root / 'new'),
                        '--workpath', str(root / 'work'), '--specpath', str(root),
                        '--add-binary', launcher_sdl() + os.pathsep + '.', str(source)], check=True)
        replacement = root / 'new/Dojo.exe'
        expected = hashlib.sha256(replacement.read_bytes()).hexdigest()
        archive = served / 'update.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as stream:
            stream.write(replacement, 'Dojo.exe')
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
            functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(served)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = 'http://127.0.0.1:%d' % server.server_port
        package = {'url': base + '/update.zip', 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                   'size': archive.stat().st_size}
        (served / 'manifest.json').write_text(json.dumps({'version': newer, 'notes': '',
            'toolchain': stamp.read_text().strip(), 'update': package, 'full': package}))
        env = dict(os.environ, DOJO_UPDATE_URL=base + '/manifest.json', DOJO_SERVER='127.0.0.1:7777')
        env.pop('RECOMPLAUNCHER', None)
        process = None
        try:
            invalid = root / 'synthetic invalid disc.bin'
            invalid.write_bytes(b'')
            for arguments in (['--prepare', '--game', str(invalid)], ['--play', str(invalid)]):
                result = subprocess.run([str(target)] + arguments, cwd=root, env=env, capture_output=True,
                                        text=True, timeout=30)
                assert result.returncode == 1, (arguments, result.returncode)
                assert 'No CD file system found' in result.stdout, result.stdout + result.stderr
            print('PASS: packaged RecompLauncher --prepare/--play entry points reject invalid discs with console diagnostics')
            with (root / 'launcher.log').open('w') as log:
                process = subprocess.Popen([str(target)], cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
                deadline = time.monotonic() + args.timeout
                ready_since = None
                while time.monotonic() < deadline:
                    process.poll()
                    if any(title == 'Dojo ' + newer for pid, title in windows_for(target)):
                        if ready_since is None:
                            ready_since = time.monotonic()
                        if time.monotonic() - ready_since < 2:
                            time.sleep(.2)
                            continue
                        assert hashlib.sha256(target.read_bytes()).hexdigest() == expected
                        assert sentinel.read_text() == 'preserve'
                        settings = (install / 'build/dojo.ini').read_text()
                        assert 'volume = 37' in settings and 'bind_start = 30001' in settings
                        assert json.loads((install / 'launcher.json').read_text())['disc'] == 'acceptance-disc-selection'
                        print('PASS: packaged Windows launcher updated %s -> %s; settings, bindings, disc and save preserved' % (current, newer))
                        break
                    time.sleep(.2)
                else:
                    detail = (install / 'update.log').read_text(errors='replace') if (install / 'update.log').exists() else '(no updater log)'
                    raise TimeoutError('Windows updater did not relaunch new version:\n' + detail + '\n' + (root / 'launcher.log').read_text(errors='replace'))
        finally:
            for pid in {pid for pid, title in windows_for(target)}:
                subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True)
            if process is not None:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=15)
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()
