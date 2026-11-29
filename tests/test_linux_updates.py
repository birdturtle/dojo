import hashlib
import io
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

import dojo_update as update


def image_bytes(payload=b'content'):
    header = bytearray(64)
    header[:6] = b'\x7fELF\x02\x01'
    header[8:11] = b'AI\x02'
    header[18:20] = (62).to_bytes(2, 'little')
    return bytes(header) + payload


def package(data):
    return {'format': 'appimage', 'toolchain': 'linux-test', 'url': 'http://127.0.0.1:8080/Dojo.AppImage',
            'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}


class Response(io.BytesIO):
    url = 'http://127.0.0.1:8080/Dojo.AppImage'


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='dojo update ü ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cache = self.root / 'cache'
        self.cache.mkdir()
        self.target = self.root / 'Dojo original.AppImage'
        self.target.write_bytes(image_bytes(b'old'))
        self.target.chmod(0o755)

    def test_selection_keeps_windows_fields_and_linux_never_uses_zip(self):
        m = {'version': '1.0.0', 'toolchain': '2', 'update': {'url': 'windows-update'}, 'full': {'url': 'windows-full'}}
        self.assertEqual(update.select_package(m, windows=True, appimage=False, toolchain='2'), m['update'])
        self.assertEqual(update.select_package(m, windows=True, appimage=False, toolchain='1'), m['full'])
        self.assertIsNone(update.select_package(m, windows=False, appimage=True))
        m['linux'] = {'x86_64': package(image_bytes())}
        self.assertEqual(update.select_package(m, windows=False, appimage=True), m['linux']['x86_64'])
        self.assertIsNone(update.select_package(m, windows=False, appimage=False))
        m['linux']['x86_64']['size'] = 0
        with self.assertRaises(ValueError):
            update.select_package(m, windows=False, appimage=True)

    def test_download_verifies_and_publishes_executable(self):
        data = image_bytes()
        dest = self.cache / 'new.AppImage'
        with patch('urllib.request.urlopen', return_value=Response(data)):
            update.download(package(data), dest)
        self.assertEqual(dest.read_bytes(), data)
        self.assertTrue(dest.stat().st_mode & 0o111)
        self.assertEqual(list(self.cache.iterdir()), [dest])

    def test_corrupt_truncated_oversized_and_non_appimage_rejected(self):
        good = image_bytes()
        for bad in (good + b'extra', good[:-1], good[:-1] + b'x', b'zip file'):
            with self.subTest(bad=bad[-10:]), patch('urllib.request.urlopen', return_value=Response(bad)):
                with self.assertRaises(ValueError):
                    update.download(package(good), self.cache / 'new.AppImage')
            self.assertEqual(list(self.cache.iterdir()), [])
        with patch('urllib.request.urlopen', return_value=Response(b'not ELF')):
            with self.assertRaises(ValueError):
                update.download(package(b'not ELF'), self.cache / 'new.AppImage')

    def test_network_errors_and_disk_full_leave_original(self):
        old = self.target.read_bytes()
        for error in (OSError('interrupted connection'), OSError(28, 'No space left on device')):
            with patch('urllib.request.urlopen', side_effect=error):
                with self.assertRaises(OSError):
                    update.download(package(image_bytes()), self.cache / 'new.AppImage')
            self.assertEqual(self.target.read_bytes(), old)
            self.assertEqual(list(self.cache.iterdir()), [])

    def test_local_manifest_cannot_fetch_production(self):
        p = package(image_bytes())
        p['url'] = 'https://github.com/tisquantum/dojo/releases/download/production'
        with patch('urllib.request.urlopen') as request:
            with self.assertRaises(ValueError):
                update.download(p, self.cache / 'new.AppImage', manifest_url='http://127.0.0.1:8080/dojo-update.json')
            request.assert_not_called()

    def stage(self, data=None):
        data = data or image_bytes(b'new')
        verified = self.cache / 'verified.AppImage'
        verified.write_bytes(data)
        return update.stage_replacement(verified, self.target, self.cache, package(data))

    def test_read_only_installation_keeps_verified_download(self):
        self.target.chmod(0o555)
        with self.assertRaises(PermissionError):
            self.stage()
        self.assertTrue((self.cache / 'verified.AppImage').exists())
        self.assertFalse(list(self.root.glob('.dojo-update-*')))

    def test_failed_replacement_preserves_original_and_records_error(self):
        job = self.stage()
        old = self.target.read_bytes()
        actual = os.replace
        def fail_fresh(src, dst):
            if Path(src).name == 'new.AppImage':
                raise OSError('rename failed')
            return actual(src, dst)
        with patch('os.replace', side_effect=fail_fresh):
            with self.assertRaises(OSError):
                update.run_transaction(job, relaunch=False)
        self.assertEqual(self.target.read_bytes(), old)
        self.assertEqual(json.loads(job.read_text())['state'], 'failed')

    def test_failed_new_runtime_rolls_back(self):
        job = self.stage()
        old = self.target.read_bytes()
        with patch('subprocess.run', side_effect=OSError('cannot start')):
            with self.assertRaises(OSError):
                update.run_transaction(job, relaunch=False)
        self.assertEqual(self.target.read_bytes(), old)
        self.assertEqual(json.loads(job.read_text())['state'], 'rolled-back')

    def test_stage_on_install_filesystem_and_reject_changed_payload(self):
        job = self.stage()
        data = json.loads(job.read_text())
        fresh = Path(data['fresh'])
        self.assertEqual(fresh.stat().st_dev, self.target.stat().st_dev)
        fresh.write_bytes(image_bytes(b'tampered'))
        with self.assertRaises(ValueError):
            update.run_transaction(job, relaunch=False)
        self.assertEqual(self.target.read_bytes(), image_bytes(b'old'))

    @unittest.skipUnless(shutil.which('gcc'), 'requires gcc for a synthetic executable fixture')
    def test_two_sequential_versions_replace_relaunch_and_acknowledge(self):
        # These are executable ELF fixtures with the AppImage magic, not full SquashFS AppImages.
        # They validate the actual filesystem/process transaction without copyrighted assets.
        for version in (1, 2):
            source = self.root / 'fixture.c'
            source.write_text('#include <unistd.h>\nint main(void){sleep(2);return 0;}\n')
            binary = self.root / 'fixture'
            subprocess.run(['gcc', str(source), '-o', str(binary)], check=True)
            data = bytearray(binary.read_bytes())
            data[8:11] = b'AI\x02'
            data.extend(str(version).encode())
            job = self.stage(bytes(data))
            def ack():
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if json.loads(job.read_text())['state'] == 'replaced':
                        if self.target.read_bytes() == bytes(data):
                            update.acknowledge(self.target, self.cache)
                            return
                    time.sleep(.01)
            thread = threading.Thread(target=ack)
            thread.start()
            process = update.run_transaction(job, timeout=3)
            thread.join()
            process.wait(timeout=5)
            self.assertEqual(self.target.read_bytes(), bytes(data))
            info = json.loads(job.read_text())
            self.assertEqual(info['state'], 'accepted')
            self.assertTrue(Path(info['backup']).exists())

    def test_old_launcher_cannot_acknowledge_interrupted_rename(self):
        job = self.stage()
        info = json.loads(job.read_text())
        os.link(self.target, info['backup'])
        info['state'] = 'replaced'
        update.atomic_json(job, info)
        update.acknowledge(self.target, self.cache)
        self.assertFalse(Path(info['ack']).exists())
        recovered = update.recover(self.target, self.cache)
        self.assertEqual(recovered['state'], 'failed')
        self.assertEqual(self.target.read_bytes(), image_bytes(b'old'))

    def test_recover_unacknowledged_replacement(self):
        job = self.stage()
        info = json.loads(job.read_text())
        os.link(self.target, info['backup'])
        info['state'] = 'replaced'
        update.atomic_json(job, info)
        os.replace(info['fresh'], self.target)
        recovered = update.recover(self.target, self.cache)
        self.assertEqual(recovered['state'], 'rolled-back')
        self.assertEqual(self.target.read_bytes(), image_bytes(b'old'))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux procfs')
    def test_zombie_launcher_counts_as_exited_before_parent_reaps_it(self):
        self.assertFalse(update.process_exited(os.getpid()))
        process = subprocess.Popen([sys.executable, '-c', 'pass'])
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                stat = (Path('/proc') / str(process.pid) / 'stat').read_text()
                if stat.rsplit(')', 1)[1].split()[0] == 'Z':
                    break
                time.sleep(.01)
            else:
                self.fail('Child did not become a zombie')
            os.kill(process.pid, 0)  # This old check incorrectly reports the process as present.
            self.assertTrue(update.process_exited(process.pid))
        finally:
            process.wait(timeout=5)
        self.assertTrue(update.process_exited(process.pid))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux procfs')
    def test_rollback_cleanup_reaches_detached_children_only_from_its_transaction(self):
        import uuid
        token, other = uuid.uuid4().hex, uuid.uuid4().hex
        children = []
        try:
            for value in (token, token, other):
                children.append(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                    env=dict(os.environ, DOJO_UPDATE_TRANSACTION_ID=value), start_new_session=True))
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and len(update._launched_processes(token)) != 2:
                time.sleep(.01)
            self.assertEqual(set(update._launched_processes(token)), {children[0].pid, children[1].pid})
            update._terminate_launch(children[0], token)
            children[1].wait(timeout=5)
            self.assertIsNone(children[2].poll())
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
                child.wait(timeout=5)

    def test_preserve_overrides_when_relaunching(self):
        env = update.clean_environment({'DOJO_SERVER': '127.0.0.1:7777', 'DOJO_UPDATE_URL': 'http://localhost/test',
                                        'APPIMAGE': '/old', 'LD_LIBRARY_PATH': '/old/lib', 'RECOMPLAUNCHER': '1',
                                        'DOJO_UPDATE_TRANSACTION_ID': 'stale'})
        self.assertNotIn('APPIMAGE', env)
        self.assertNotIn('DOJO_UPDATE_TRANSACTION_ID', env)
        self.assertNotIn('LD_LIBRARY_PATH', env)
        self.assertEqual(env['DOJO_SERVER'], '127.0.0.1:7777')
        self.assertEqual(env['DOJO_UPDATE_URL'], 'http://localhost/test')
        self.assertEqual(env['RECOMPLAUNCHER'], '1')


if __name__ == '__main__':
    unittest.main()
