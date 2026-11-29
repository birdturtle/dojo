"""Linux process isolation and activity leases shared with the update helper."""
import os
from pathlib import Path
import subprocess


class Activity:
    def __init__(self, paths):
        self.path = paths.cache / 'activity.lock'
        self.enabled = not paths.windows
        self.file = None

    def acquire(self):
        if not self.enabled or self.file is not None:
            return
        import fcntl
        file = self.path.open('a')
        try:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            file.close()
            raise OSError('An application update is being installed. Please try again in a moment.')
        self.file = file

    def release(self):
        if self.file is not None:
            self.file.close()
            self.file = None

    def spawn(self, command, **kwargs):
        """The child retains a shared lease even if its launcher closes unexpectedly."""
        self.acquire()
        if self.enabled:
            kwargs['pass_fds'] = (self.file.fileno(),)
        return subprocess.Popen(command, **kwargs)


def preflight(paths):
    if not paths.appimage:
        return
    probe = paths.toolchain / 'probe-i686'
    try:
        result = subprocess.run([str(probe)], env=paths.game_env(), capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired as e:
        raise OSError("The 32-bit dependency check timed out. Please try again.") from e
    except OSError as e:
        raise OSError('Cannot execute the 32-bit game. Enable i686 execution and install the host 32-bit glibc loader. ' + str(e)) from e
    if result.returncode:
        raise OSError(result.stderr.strip() + '\nSee docs/linux-distribution.md for multilib display dependencies.')
