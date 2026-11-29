#!/usr/bin/env python3
"""Acceptance checks with a real AppImage and loopback server; no disc or production services.

Run under xvfb-run (or a desktop display). Kernel ENOSPC is injected through /dev/full,
never by filling the user's disk. Build/game deferral uses the actual activity lease,
with a harmless child process standing in for a build or game.
"""
import argparse
import errno
import functools
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dojo_update as update
from dojo_paths import AppPaths
from dojo_runtime import Activity
from test_linux_updates import stop_test_processes

ARTIFACT = None


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/unavailable':
            self.send_error(503)
            return
        size = self.server.payload.stat().st_size
        self.send_response(200)
        self.send_header('Content-Length', str(size))
        self.end_headers()
        with self.server.payload.open('rb') as src:
            try:
                if self.path == '/interrupted':
                    self.wfile.write(src.read(4096))
                    self.wfile.flush()
                    self.close_connection = True
                else:
                    shutil.copyfileobj(src, self.wfile)
            except (BrokenPipeError, ConnectionResetError):
                pass


class RealAppImageFailures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='dojo acceptance ü ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cache = self.root / 'cache/dojo/updates'
        self.cache.mkdir(parents=True)
        self.target = self.root / 'installed Dojo.AppImage'
        shutil.copy2(ARTIFACT, self.target)
        self.target.chmod(0o755)
        # A distinct, still executable AppImage payload without rebuilding/altering game source.
        self.payload = self.root / 'new.AppImage'
        shutil.copy2(ARTIFACT, self.payload)
        with self.payload.open('ab') as out:
            out.write(b'\nDojo disposable update acceptance fixture\n')
        self.original_hash = update.file_sha256(self.target)
        self.new_hash = update.file_sha256(self.payload)
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.payload = self.payload
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = 'http://127.0.0.1:%d' % self.server.server_port
        self.package = {'url': self.url + '/payload', 'sha256': self.new_hash,
                        'size': self.payload.stat().st_size, 'format': 'appimage', 'toolchain': 'acceptance'}
        self.env = dict(os.environ, DOJO_UPDATE_TEST_ID=uuid.uuid4().hex, RECOMPLAUNCHER='1',
                        DOJO_UPDATE_URL=self.url + '/manifest', DOJO_SERVER='127.0.0.1:7777',
                        XDG_CONFIG_HOME=str(self.root / 'config'), XDG_DATA_HOME=str(self.root / 'data'),
                        XDG_CACHE_HOME=str(self.root / 'cache'), APPIMAGE_EXTRACT_AND_RUN='1')
        for name in ('APPIMAGE', 'APPDIR', 'ARGV0', 'OWD'):
            self.env.pop(name, None)
        self.addCleanup(stop_test_processes, self.env)
        self.save = self.root / 'data/dojo/saves/sentinel'
        self.save.parent.mkdir(parents=True)
        self.save.write_text('preserve')

    def unchanged(self):
        self.assertEqual(update.file_sha256(self.target), self.original_hash)
        self.assertEqual(self.save.read_text(), 'preserve')
        self.assertFalse(list(self.cache.glob('.download-*')))

    def test_corrupt_download(self):
        with self.assertRaises(ValueError):
            update.download(dict(self.package, sha256='0' * 64), self.cache / 'download', manifest_url=self.url)
        self.unchanged()

    def test_interrupted_download(self):
        with self.assertRaises((OSError, ValueError)):
            update.download(dict(self.package, url=self.url + '/interrupted'), self.cache / 'download', manifest_url=self.url)
        self.unchanged()

    def test_unavailable_server(self):
        with self.assertRaises(OSError):
            update.download(dict(self.package, url=self.url + '/unavailable'), self.cache / 'download', manifest_url=self.url)
        self.unchanged()

    def test_kernel_disk_full(self):
        original_mkstemp = tempfile.mkstemp
        def full_fd(*args, **kwargs):
            fd, name = original_mkstemp(*args, **kwargs)
            os.close(fd)
            # Keep the disposable filename for cleanup; only the output fd targets /dev/full.
            return os.open('/dev/full', os.O_WRONLY), name
        with patch.object(update.tempfile, 'mkstemp', side_effect=full_fd):
            with self.assertRaises(OSError) as result:
                update.download(self.package, self.cache / 'download', manifest_url=self.url)
        self.assertEqual(result.exception.errno, errno.ENOSPC)
        self.unchanged()

    def test_read_only_installation(self):
        self.target.parent.chmod(0o555)
        try:
            with self.assertRaises(PermissionError):
                update.stage_replacement(self.payload, self.target, self.cache, self.package)
        finally:
            self.target.parent.chmod(0o755)
        self.unchanged()

    def test_failed_execution_rolls_back_and_old_runtime_still_starts(self):
        job = update.stage_replacement(self.payload, self.target, self.cache, self.package)
        data = json.loads(job.read_text())
        Path(data['fresh']).chmod(0o644)
        with patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(PermissionError):
                update.run_transaction(job, relaunch=False)
        self.assertEqual(json.loads(job.read_text())['state'], 'rolled-back')
        self.unchanged()
        subprocess.run([str(self.target), '--self-test'], env=self.env, check=True, timeout=60)

    def test_startup_timeout_rolls_back(self):
        job = update.stage_replacement(self.payload, self.target, self.cache, self.package)
        with patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(OSError):
                update.run_transaction(job, timeout=0)
        self.assertEqual(json.loads(job.read_text())['state'], 'rolled-back')
        self.unchanged()

    def test_real_launcher_relaunch_and_acknowledgement(self):
        job = update.stage_replacement(self.payload, self.target, self.cache, self.package)
        with patch.dict(os.environ, self.env, clear=True):
            process = update.run_transaction(job, timeout=60)
        try:
            self.assertEqual(json.loads(job.read_text())['state'], 'accepted')
            self.assertEqual(update.file_sha256(self.target), self.new_hash)
            self.assertEqual(self.save.read_text(), 'preserve')
        finally:
            stop_test_processes(self.env)
            process.wait(timeout=10)

    def test_helper_waits_for_build_and_game_leases(self):
        for label in ('build', 'game'):
            with self.subTest(activity=label):
                job = update.stage_replacement(self.payload, self.target, self.cache, self.package)
                paths = AppPaths(self.root, home=self.root, env=self.env)
                paths.initialize()
                lease = Activity(paths)
                child = lease.spawn([sys.executable, '-c', 'import time; time.sleep(30)'], env=self.env)
                # This PID is known to have exited, so only the shared lease delays installation.
                old = subprocess.Popen([sys.executable, '-c', 'pass'])
                old.wait(timeout=10)
                helper = subprocess.Popen([sys.executable, str(Path(update.__file__)), str(job),
                    '--pid', str(old.pid), '--lock', str(lease.path), '--no-relaunch'], env=self.env)
                try:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        if json.loads(job.read_text()).get('worker_pid'):
                            break
                        time.sleep(.05)
                    else:
                        self.fail('Helper did not start')
                    time.sleep(.3)
                    self.assertIsNone(helper.poll())
                    self.unchanged()
                    child.terminate()
                    child.wait(timeout=10)
                    lease.release()
                    self.assertEqual(helper.wait(timeout=60), 0)
                    self.assertEqual(update.file_sha256(self.target), self.new_hash)
                    # Reset only this disposable installation for the next lease scenario.
                    update.acknowledge(self.target, self.cache)
                    update.recover(self.target, self.cache)
                    shutil.copy2(ARTIFACT, self.target)
                    self.target.chmod(0o755)
                finally:
                    if child.poll() is None:
                        child.terminate()
                        child.wait(timeout=10)
                    lease.release()
                    if helper.poll() is None:
                        helper.terminate()
                        helper.wait(timeout=10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('appimage', type=Path)
    args = parser.parse_args()
    ARTIFACT = args.appimage.resolve()
    update.validate_appimage(ARTIFACT)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
