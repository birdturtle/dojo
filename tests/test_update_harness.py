import os
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
spec = importlib.util.spec_from_file_location('dojo_update_harness',
    Path(__file__).resolve().parent.parent / 'tools/test_linux_updates.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
test_processes, stop_test_processes = harness.test_processes, harness.stop_test_processes


@unittest.skipUnless(sys.platform.startswith('linux'), 'uses Linux procfs')
class HarnessCleanupTest(unittest.TestCase):
    def identity(self):
        return {'DOJO_UPDATE_TEST_ID': uuid.uuid4().hex, 'XDG_CACHE_HOME': '/tmp/isolated-test-cache',
                'DOJO_UPDATE_URL': 'http://127.0.0.1:12345/dojo-update.json'}

    def test_cleanup_requires_complete_identity(self):
        with self.assertRaises(ValueError):
            test_processes({})

    def test_process_matching_requires_all_identity_fields(self):
        env = self.identity()
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            for pid, values in ((99999991, env), (99999992, dict(env, XDG_CACHE_HOME='/other'))):
                folder = proc / str(pid)
                folder.mkdir()
                (folder / 'environ').write_bytes(b'\0'.join(('%s=%s' % item).encode() for item in values.items()))
            self.assertEqual(test_processes(env, proc), [99999991])

    def test_cleanup_reaches_separate_sessions_and_preserves_unrelated_process(self):
        env = self.identity()
        children = []
        try:
            for identity in (env, env, self.identity()):
                children.append(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                    env=dict(os.environ, **identity), start_new_session=True))
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and len(test_processes(env)) != 2:
                time.sleep(.01)
            self.assertEqual(set(test_processes(env)), {children[0].pid, children[1].pid})
            stop_test_processes(env)
            children[0].wait(timeout=5)
            children[1].wait(timeout=5)
            self.assertIsNone(children[2].poll())
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
                child.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
