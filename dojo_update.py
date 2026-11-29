"""Verified AppImage downloads and recoverable same-filesystem replacement.

The worker is run with the cached Python, never an interpreter inside the old mount.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import uuid


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def select_package(manifest, *, windows, appimage, toolchain=None):
    if windows:
        return manifest['update'] if manifest.get('toolchain') == toolchain else manifest['full']
    if not appimage:
        return None  # A source checkout or tarball must never fetch a Windows archive.
    package = manifest.get('linux', {}).get('x86_64')
    if not package or package.get('format') != 'appimage':
        return None
    if not isinstance(package.get('size'), int) or isinstance(package['size'], bool) or package['size'] <= 0:
        raise ValueError('The Linux update manifest has an invalid size')
    if not re.fullmatch('[a-fA-F0-9]{64}', package.get('sha256', '')):
        raise ValueError('The Linux update manifest has an invalid SHA-256')
    if urllib.parse.urlparse(package.get('url', '')).scheme not in ('https', 'http'):
        raise ValueError('The Linux update URL must use HTTP or HTTPS')
    return package


def validate_appimage(path):
    with open(path, 'rb') as f:
        h = f.read(64)
    if (len(h) != 64 or h[:6] != b'\x7fELF\x02\x01' or h[8:11] != b'AI\x02'
            or int.from_bytes(h[18:20], 'little') != 62):
        raise ValueError('The download is not an x86_64 type-2 AppImage')


def download(package, destination, progress=lambda done, total: None, manifest_url=None):
    """A partial download is never published; size and digest are mandatory on Linux."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # A local test manifest cannot accidentally redirect the test to production artifacts.
    if manifest_url and urllib.parse.urlparse(manifest_url).hostname in ('127.0.0.1', 'localhost', '::1'):
        if urllib.parse.urlparse(package['url']).hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('A local test manifest must use local artifact URLs')
    fd, part = tempfile.mkstemp(prefix='.download-', dir=destination.parent)
    try:
        digest = hashlib.sha256()
        done = 0
        with os.fdopen(fd, 'wb') as out, urllib.request.urlopen(package['url'], timeout=30) as response:
            if manifest_url and urllib.parse.urlparse(manifest_url).hostname in ('127.0.0.1', 'localhost', '::1'):
                if urllib.parse.urlparse(response.url).hostname not in ('127.0.0.1', 'localhost', '::1'):
                    raise ValueError('Local update redirected outside the test server')
            while True:
                chunk = response.read(1 << 18)
                if not chunk:
                    break
                done += len(chunk)
                if done > package['size']:
                    raise ValueError('The update exceeds its expected size')
                out.write(chunk)
                digest.update(chunk)
                progress(done, package['size'])
            out.flush()
            os.fsync(out.fileno())
        if done != package['size'] or digest.hexdigest().lower() != package['sha256'].lower():
            raise ValueError('The update is damaged or incomplete (size or SHA-256 mismatch)')
        validate_appimage(part)
        os.chmod(part, 0o755)
        os.replace(part, destination)
    finally:
        if os.path.exists(part):
            os.unlink(part)


def atomic_json(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('x', encoding='utf-8') as f:
            json.dump(value, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stage_replacement(verified, target, cache, expected):
    """Make the final staging file on the installation filesystem before closing the GUI."""
    target = Path(target).absolute()
    if target.is_symlink() or not target.is_file():
        raise OSError('The original AppImage is no longer a regular file')
    # Directory write access alone is insufficient for intentionally read-only installations.
    if target.stat().st_mode & 0o222 == 0 or target.parent.stat().st_mode & 0o222 == 0:
        raise PermissionError('The AppImage or its directory is read-only')
    if not os.access(target, os.W_OK) or not os.access(target.parent, os.W_OK):
        raise PermissionError('The AppImage or its directory is not writable')
    stage = Path(tempfile.mkdtemp(prefix='.dojo-update-', dir=target.parent))
    try:
        fresh = stage / 'new.AppImage'
        digest = hashlib.sha256()
        with open(verified, 'rb') as src, fresh.open('xb') as out:
            for chunk in iter(lambda: src.read(1 << 20), b''):
                out.write(chunk)
                digest.update(chunk)
            out.flush()
            os.fsync(out.fileno())
        if fresh.stat().st_size != expected['size'] or digest.hexdigest().lower() != expected['sha256'].lower():
            raise ValueError('The verified update changed before installation')
        validate_appimage(fresh)
        fresh.chmod(0o755)
        stat = target.stat()
        job = {'target': str(target), 'fresh': str(fresh), 'backup': str(stage / 'previous.AppImage'),
               'ack': str(stage / 'started'), 'token': uuid.uuid4().hex,
               'original': [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns],
               'manifest': expected, 'state': 'staged'}
        job_path = Path(cache) / ('transaction-' + hashlib.sha256(str(target).encode()).hexdigest() + '.json')
        if job_path.exists():
            old = json.loads(job_path.read_text())
            if old['state'] not in ('accepted', 'rolled-back', 'failed'):
                raise OSError('A previous update needs recovery; restart the launcher before updating again')
        atomic_json(job_path, job)
        return job_path
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def acknowledge(target, cache):
    """Called only after the new Tk launcher has initialized and reached the event loop."""
    job_path = Path(cache) / ('transaction-' + hashlib.sha256(str(Path(target).resolve()).encode()).hexdigest() + '.json')
    if not job_path.exists():
        return
    job = json.loads(job_path.read_text())
    if job['state'] == 'replaced' and file_sha256(target).lower() == job['manifest']['sha256'].lower():
        atomic_json(Path(job['ack']), {'token': job['token']})


def clean_environment(original=None):
    env = dict(os.environ if original is None else original)
    for key in ('APPIMAGE', 'APPDIR', 'ARGV0', 'OWD', 'LD_LIBRARY_PATH', 'LD_PRELOAD',
                'PYTHONHOME', 'PYTHONPATH', 'TCL_LIBRARY', 'TK_LIBRARY', 'DOJO_UPDATE_TRANSACTION_ID'):
        env.pop(key, None)
    # Preserve DOJO_UPDATE_URL, DOJO_SERVER, XDG settings, and RECOMPLAUNCHER.
    return env


def _launched_processes(token):
    """Find this replacement's children even if the AppImage runtime changed their session."""
    if not re.fullmatch('[0-9a-f]{32}', token):
        raise ValueError('Invalid update transaction identity')
    marker = ('DOJO_UPDATE_TRANSACTION_ID=' + token).encode()
    found = []
    try:
        entries = list(Path('/proc').iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            if entry.stat().st_uid == os.getuid() and marker in (entry / 'environ').read_bytes().split(b'\0'):
                found.append(int(entry.name))
        except OSError:
            pass
    return found


def _terminate_launch(process, token):
    for pid in _launched_processes(token):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if process is not None and process.poll() is None:
        process.terminate()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if not _launched_processes(token):
            break
        time.sleep(.05)
    for pid in _launched_processes(token):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process is not None:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run_transaction(job_path, *, relaunch=True, timeout=45):
    job_path = Path(job_path)
    job = json.loads(job_path.read_text())
    target, fresh, backup = map(Path, (job['target'], job['fresh'], job['backup']))
    process = None
    replaced = False
    try:
        stat = target.stat()
        if [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns] != job['original']:
            raise OSError('The installed AppImage changed while the update was staged')
        # Recheck after the GUI exits, before executing any downloaded bytes.
        validate_appimage(fresh)
        if file_sha256(fresh).lower() != job['manifest']['sha256'].lower():
            raise ValueError('The staged update changed')
        os.link(target, backup)
        sync_dir(backup.parent)
        job['state'] = 'replaced'
        atomic_json(job_path, job)  # Journal before rename, so an interruption is recoverable.
        os.replace(fresh, target)
        replaced = True
        sync_dir(target.parent)
        env = dict(clean_environment(), DOJO_UPDATE_TRANSACTION_ID=job['token'])
        if not relaunch:
            # Check the new runtime but retain the backup until an interactive startup acknowledges it.
            subprocess.run([str(target), '--self-test'], env=env, check=True, timeout=timeout)
            return
        process = subprocess.Popen([str(target)], env=env, start_new_session=True)
        job['launcher_pid'] = process.pid
        atomic_json(job_path, job)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if json.loads(Path(job['ack']).read_text())['token'] == job['token']:
                    job['state'] = 'accepted'
                    atomic_json(job_path, job)
                    # Keep the previous AppImage for manual recovery; never touch user data.
                    return process
            except (OSError, ValueError, KeyError):
                pass
            if process.poll() is not None:
                break
            time.sleep(.1)
        raise OSError('The new launcher did not acknowledge a successful startup')
    except Exception as e:
        if replaced:
            _terminate_launch(process, job['token'])
            os.replace(backup, target)
            sync_dir(target.parent)
        job.update(state='rolled-back' if replaced else 'failed', error=str(e))
        atomic_json(job_path, job)
        if replaced and relaunch:
            subprocess.Popen([str(target)], env=dict(clean_environment(), DOJO_UPDATE_ROLLBACK='1'), start_new_session=True)
        raise


def recover(target, cache):
    """Recover a journal left by power loss before doing another update."""
    job_path = Path(cache) / ('transaction-' + hashlib.sha256(str(Path(target).resolve()).encode()).hexdigest() + '.json')
    if not job_path.exists():
        return None
    job = json.loads(job_path.read_text())
    if job['state'] == 'replaced':
        target_path, backup = Path(job['target']), Path(job['backup'])
        ack = Path(job['ack'])
        if ack.exists() and json.loads(ack.read_text()).get('token') == job['token']:
            job['state'] = 'accepted'
        elif backup.exists():
            # If rename never happened, the original inode still exists at target; leave it alone.
            stat = target_path.stat() if target_path.exists() else None
            original = stat and [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns] == job['original']
            if original:
                job.update(state='failed', error='Interrupted before replacement; original AppImage preserved')
            else:
                os.replace(backup, target_path)
                sync_dir(target_path.parent)
                job.update(state='rolled-back', error='Recovered an unacknowledged replacement')
        atomic_json(job_path, job)
    elif job['state'] == 'staged':
        job.update(state='failed', error='Interrupted before replacement; original AppImage preserved')
        atomic_json(job_path, job)
    return job


def process_exited(pid):
    """An unreaped zombie has exited and no longer holds game/build resources."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        stat = (Path('/proc') / str(pid) / 'stat').read_text()
        return stat.rsplit(')', 1)[1].split()[0] in ('Z', 'X')
    except (OSError, IndexError):
        # Without procfs visibility, retain the conservative kill(pid, 0) check.
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('job', type=Path)
    parser.add_argument('--pid', type=int, required=True)
    parser.add_argument('--lock', type=Path, required=True)
    parser.add_argument('--no-relaunch', action='store_true')
    args = parser.parse_args()
    job = json.loads(args.job.read_text())
    job['worker_pid'] = os.getpid()
    atomic_json(args.job, job)
    deadline = time.monotonic() + 120
    while not process_exited(args.pid):
        if time.monotonic() >= deadline:
            raise SystemExit('Launcher did not exit; original AppImage left intact')
        time.sleep(.1)
    # Every launcher build and game process shares this lock. Replacement waits for all of them.
    import fcntl
    with args.lock.open('a') as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise SystemExit('Another game or build is active; original AppImage left intact')
                time.sleep(.1)
        run_transaction(args.job, relaunch=not args.no_relaunch)


if __name__ == '__main__':
    main()
