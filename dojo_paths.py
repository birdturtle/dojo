"""Application resources and user-owned paths. No GUI or environment mutation on import."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile


class AppPaths:
    def __init__(self, resources, *, windows=False, env=None, home=None):
        self.resources = Path(resources).absolute()
        self.windows = windows
        self.env = dict(os.environ if env is None else env)
        self.home = Path(home or Path.home())
        # APPIMAGE is the runtime's original file, never APPDIR or /proc/self/exe.
        self.appimage = Path(self.env['APPIMAGE']).absolute() if not windows and self.env.get('APPIMAGE') else None
        self.config = self.resources if windows else self.xdg('XDG_CONFIG_HOME', '.config') / 'dojo'
        self.data = self.resources if windows else self.xdg('XDG_DATA_HOME', '.local/share') / 'dojo'
        self.cache = self.resources if windows else self.xdg('XDG_CACHE_HOME', '.cache') / 'dojo'
        self.logs = self.resources if windows else self.cache / 'logs'
        self.updates = self.resources if windows else self.cache / 'updates'
        self.launcher_json = self.config / 'launcher.json'
        self.ini = (self.resources / 'build' if windows else self.config) / 'dojo.ini'
        self.saves = self.data / 'saves'
        self.source = self.resources
        self.toolchain = self.resources / 'toolchain'
        self.decomp = self.resources / 'decomp'
        self.build = self.resources / 'build'

    def xdg(self, name, default):
        value = self.env.get(name, '')
        # The XDG specification requires absolute paths; ignore relative values.
        return Path(value) if os.path.isabs(value) else self.home / default

    def initialize(self):
        if self.windows:
            return
        for folder in (self.config, self.data, self.logs, self.updates,
                       self.cache / 'downloads', self.cache / 'builds', self.cache / 'workspaces'):
            folder.mkdir(parents=True, exist_ok=True)
        self.migrate(self.resources)
        if self.appimage:
            self.migrate(self.appimage.parent)
            # Package contents determine workspace identity; changing a mount point does not.
            self.source_key = source_digest(self.resources)
            self.source = self.cache / 'workspaces' / self.source_key
            materialize(self.resources, self.source, ('CMakeLists.txt', 'linux.ld', 'src', 'sdk', 'shaders', 'tools', 'decomp'))
            stamp = (self.toolchain / 'TOOLCHAIN_VERSION').read_text().strip()
            if not stamp or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._' for c in stamp):
                raise ValueError('Invalid packaged toolchain version')
            cached = self.data / 'toolchains' / stamp
            materialize(self.toolchain, cached, None)
            self.toolchain = cached
            self.decomp = self.source / 'decomp'
            self.source_key = hashlib.sha256((self.source_key + stamp).encode()).hexdigest()
            self.build = self.cache / 'builds' / self.source_key

    def migrate(self, old):
        """Copy legacy files once, without overwriting a destination or removing an original."""
        old = Path(old)
        for src, dest in ((old / 'launcher.json', self.launcher_json),
                          (old / 'build/dojo.ini', self.ini), (old / 'dojo.ini', self.ini)):
            if src.is_file() and not dest.exists():
                try:
                    with dest.open('xb') as out, src.open('rb') as inp:
                        shutil.copyfileobj(inp, out)
                except FileExistsError:
                    pass
        for name in ('saves', 'replays'):
            source, target = old / name, self.data / name
            if source.is_dir():
                for src in source.rglob('*'):
                    if src.is_file() and not src.is_symlink():
                        dest = target / src.relative_to(source)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            with dest.open('xb') as out, src.open('rb') as inp:
                                shutil.copyfileobj(inp, out)
                        except FileExistsError:
                            pass

    def decomp_path(self, chosen):
        if self.appimage and chosen:
            path = Path(chosen)
            if (not path.is_dir() or path.is_relative_to(self.cache / 'workspaces') or
                    str(path).startswith('/tmp/.mount_') or (path / '.dojo-decomp').is_file()):
                return str(self.decomp)
        return chosen or str(self.decomp)

    def select_build(self, disc, build_type, decomp):
        if self.appimage:
            disc = Path(disc).resolve()
            stat = disc.stat()
            # Include ctime as well as mtime, size and inode to catch replacements and edits.
            identity = (str(disc), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
            key = hashlib.sha256(json.dumps((self.source_key, identity, build_type,
                                 source_digest(Path(decomp))), sort_keys=True).encode()).hexdigest()
            self.build = self.cache / 'builds' / key
        self.build.mkdir(parents=True, exist_ok=True)
        return self.build

    def game_env(self, original=None):
        env = dict(os.environ if original is None else original)
        if not self.windows:
            for name in ('LD_LIBRARY_PATH', 'LD_PRELOAD', 'PYTHONHOME', 'PYTHONPATH', 'TCL_LIBRARY', 'TK_LIBRARY'):
                env.pop(name, None)
            # SDL is found through the game's $ORIGIN rpath, never the launcher's x86_64 library path.
            env['DOJO_CONFIG_FILE'] = str(self.ini)
            env['SDL_APP_ID'] = 'dojo'
            env['SDL_VIDEO_X11_WMCLASS'] = 'dojo'
            if (self.resources / 'dojo.bmp').is_file():
                env['DOJO_ICON'] = str(self.resources / 'dojo.bmp')
        return env


def source_digest(root):
    digest = hashlib.sha256()
    for name in sorted(os.listdir(root)):
        if name.startswith('.') or name in ('__pycache__', 'build', 'dist', 'toolchain', 'toolchain-appimage', 'game_files'):
            continue
        path = root / name
        paths = sorted(path.rglob('*')) if path.is_dir() else [path]
        for file in paths:
            if file.is_file() and not any(p in ('__pycache__', 'game_files', 'saves', '.git') for p in file.relative_to(root).parts) and file.suffix not in ('.pyc', '.bin', '.iso', '.cue'):
                digest.update(str(file.relative_to(root)).encode('utf-8'))
                digest.update(file.read_bytes())
    return digest.hexdigest()


def materialize(source, target, names):
    """Publish a complete stable copy atomically. Existing versions are never deleted."""
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.dojo-', dir=target.parent))
    try:
        for name in names if names is not None else os.listdir(source):
            if name in ('_downloads', '__pycache__'):
                continue
            src, dest = source / name, stage / name
            if src.is_dir():
                shutil.copytree(src, dest, symlinks=True, ignore=shutil.ignore_patterns('game_files', 'saves', 'replays', '__pycache__', '.git', 'build'))
            else:
                shutil.copy2(src, dest)
        try:
            stage.rename(target)
        except OSError:
            if not target.is_dir():
                raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
