import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from dojo_paths import AppPaths
from dojo_runtime import Activity


@unittest.skipIf(sys.platform == 'win32', 'Linux advisory locks')
class ActivityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = AppPaths(Path(self.tmp.name), env={}, home=Path(self.tmp.name))
        self.paths.initialize()
        self.activity = Activity(self.paths)
        self.addCleanup(self.activity.release)

    def test_exclusive_update_blocks_new_game_and_build_leases(self):
        import fcntl
        with self.activity.path.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(OSError):
                self.activity.acquire()
        self.activity.acquire()
        with self.activity.path.open('a') as lock:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_game_child_keeps_lease_after_launcher_releases_it(self):
        import fcntl
        process = self.activity.spawn([sys.executable, '-c', 'import time; time.sleep(.3)'])
        try:
            self.activity.release()
            with self.activity.path.open('a') as lock:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                process.wait(timeout=5)
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


if __name__ == '__main__':
    unittest.main()
