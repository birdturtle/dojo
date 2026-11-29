"""Preserve publisher notices omitted from trimmed/install-only runtime distributions."""
import os
from pathlib import Path
import shutil
import sys
import tarfile
import zipfile
from fetch_toolchain import LINUX_PACKAGES, PACKAGES, LINUX_RELEASE_NOTICES, download, sha256


def collect_cmake_notices(toolchain, destination, cache):
    package = next(p for p in (PACKAGES if sys.platform == 'win32' else LINUX_PACKAGES) if p[0] == 'CMake')
    _, url, expected, _, top = package
    destination, cache = Path(destination), Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    archive = Path(toolchain) / '_downloads' / url.rsplit('/', 1)[-1]
    if not archive.is_file() or sha256(str(archive)) != expected:
        archive = cache / url.rsplit('/', 1)[-1]
        download(url, str(archive), expected)
    def keep(name, data):
        prefix = top + '/doc/cmake/'
        if name.startswith(prefix) and name.rsplit('/', 1)[-1] in ('Copyright.txt', 'COPYING', 'LICENSE'):
            relative = Path(name[len(prefix):])
            if '..' in relative.parts:
                raise ValueError('Invalid path in CMake notices')
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data())
    if str(archive).endswith('.zip'):
        with zipfile.ZipFile(archive) as stream:
            for info in stream.infolist():
                if not info.is_dir():
                    keep(info.filename, lambda: stream.read(info))
    else:
        with tarfile.open(archive) as stream:
            for info in stream:
                if info.isfile():
                    keep(info.name, lambda: stream.extractfile(info).read())
    if not (destination / 'Copyright.txt').is_file():
        raise ValueError('The pinned CMake archive has no project copyright notice')


def collect_linux_notices(destination, cache):
    destination, cache = Path(destination), Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    for name, url, expected in LINUX_RELEASE_NOTICES:
        downloaded = cache / (expected + '-' + url.rsplit('/', 1)[-1])
        download(url, str(downloaded), expected)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(downloaded, target)
