#!/usr/bin/env python3
"""Exercise two real AppImage updates on disposable copies and isolated XDG directories.

Supply three separately packaged versions, oldest first. Requires a working X11/XWayland display
(or xvfb-run), i686 execution support, and loopback networking. No game disc is needed.
"""
import argparse
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dojo_update import atomic_json, validate_appimage
from fetch_toolchain import LINUX_APPIMAGE_VERSION, sha256


def test_processes(env, proc=Path('/proc')):
    """Identify only processes launched with this harness's unique test environment."""
    keys = ('DOJO_UPDATE_TEST_ID', 'XDG_CACHE_HOME', 'DOJO_UPDATE_URL')
    if not all(env.get(key) for key in keys):
        raise ValueError('Refusing cleanup without a complete isolated test identity')
    expected = {('%s=%s' % (key, env[key])).encode() for key in keys}
    found = []
    for entry in proc.iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            if expected.issubset(set((entry / 'environ').read_bytes().split(b'\0'))):
                found.append(int(entry.name))
        except OSError:
            continue
    return found


def stop_test_processes(env):
    # AppImage runtimes can move children into another process group. Match the
    # unique test identity instead of assuming a runtime PID is the GUI's PGID.
    for pid in test_processes(env):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not test_processes(env):
            return
        time.sleep(.05)
    for pid in test_processes(env):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifacts', nargs=3, type=Path)
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args()
    versions = []
    for artifact in args.artifacts:
        validate_appimage(artifact)
        match = re.fullmatch(r'Dojo-(\d+\.\d+\.\d+)-linux-x86_64.AppImage', artifact.name)
        if not match:
            parser.error('Use the packager\'s versioned filenames')
        versions.append(match[1])
    if any(tuple(map(int, a.split('.'))) >= tuple(map(int, b.split('.'))) for a, b in zip(versions, versions[1:])):
        parser.error('Supply three strictly increasing application versions')
    with tempfile.TemporaryDirectory(prefix='dojo update test ü ') as tmp:
        root = Path(tmp)
        served = root / 'server'
        served.mkdir()
        for artifact in args.artifacts[1:]:
            shutil.copy2(artifact, served / artifact.name)
        target = root / 'disposable Dojo.AppImage'
        shutil.copy2(args.artifacts[0], target)
        target.chmod(0o755)
        config, data, cache = (root / name for name in ('config', 'data', 'cache'))
        (data / 'dojo/saves').mkdir(parents=True)
        (data / 'dojo/saves/persistence-test').write_text('preserve me')
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0),
            functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(served)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = 'http://127.0.0.1:%d' % server.server_port
        env = dict(os.environ, DOJO_UPDATE_TEST_ID=uuid.uuid4().hex,
                   DOJO_UPDATE_URL=base + '/dojo-update.json', DOJO_SERVER='127.0.0.1:7777',
                   XDG_CONFIG_HOME=str(config), XDG_DATA_HOME=str(data), XDG_CACHE_HOME=str(cache))
        for name in ('APPIMAGE', 'APPDIR', 'ARGV0', 'OWD'):
            env.pop(name, None)
        job_path = cache / 'dojo/updates' / ('transaction-' + hashlib.sha256(str(target).encode()).hexdigest() + '.json')
        processes = []
        try:
            with (root / 'launcher.log').open('w') as log:
                for artifact, version in zip(args.artifacts[1:], versions[1:]):
                    expected = sha256(str(artifact))
                    atomic_json(served / 'dojo-update.json', {'version': version, 'notes': '', 'linux': {'x86_64': {
                        'format': 'appimage', 'toolchain': LINUX_APPIMAGE_VERSION,
                        'url': base + '/' + artifact.name, 'sha256': expected, 'size': artifact.stat().st_size}}})
                    process = subprocess.Popen([str(target)], env=env, stdout=log, stderr=subprocess.STDOUT,
                                               start_new_session=True)
                    processes.append(process)
                    deadline = time.monotonic() + args.timeout
                    last_state = None
                    while time.monotonic() < deadline:
                        # Reap the old launcher while its updater waits for it to exit.
                        # kill(pid, 0) still succeeds for an unreaped zombie process.
                        process.poll()
                        if job_path.exists():
                            job = json.loads(job_path.read_text())
                            if job['manifest']['sha256'] == expected and job['state'] != last_state:
                                last_state = job['state']
                                print('Dojo %s update: %s' % (version, last_state), flush=True)
                            if job['manifest']['sha256'] == expected and job['state'] == 'accepted':
                                assert sha256(str(target)) == expected
                                assert (data / 'dojo/saves/persistence-test').read_text() == 'preserve me'
                                stop_test_processes(env)
                                process.wait(timeout=10)
                                print('PASS: replaced, relaunched and acknowledged Dojo ' + version)
                                break
                            if job['manifest']['sha256'] == expected and job['state'] in ('failed', 'rolled-back'):
                                raise RuntimeError(job.get('error', 'Update failed'))
                        time.sleep(.2)
                    else:
                        helper_log = cache / 'dojo/logs/update.log'
                        detail = helper_log.read_text(errors='replace') if helper_log.exists() else '(no helper log)'
                        raise TimeoutError('Update to %s timed out (state %s). Launcher log:\n%s\nHelper log:\n%s' %
                                           (version, last_state, (root / 'launcher.log').read_text(), detail))
        finally:
            stop_test_processes(env)
            for process in processes:
                process.wait(timeout=10)
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()
