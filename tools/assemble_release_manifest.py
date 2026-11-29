#!/usr/bin/env python3
"""Assemble the shared manifest only after all four platform artifacts exist and validate."""
import argparse
import json
from pathlib import Path
import re
import urllib.parse
from fetch_toolchain import LINUX_APPIMAGE_VERSION, sha256
from make_release import version


def validate(manifest, dist, ver):
    if manifest['version'] != ver:
        raise ValueError('Release version mismatch')
    packages = ((manifest['update'], 'update.zip'), (manifest['full'], 'windows.zip'),
                (manifest['linux']['x86_64'], 'linux-x86_64.AppImage'))
    if manifest['full'].get('prefix') != 'Dojo-%s/' % ver:
        raise ValueError('Invalid Windows full archive prefix')
    for package, suffix in packages:
        name = urllib.parse.unquote(urllib.parse.urlparse(package['url']).path.rsplit('/', 1)[1])
        if name != 'Dojo-%s-%s' % (ver, suffix):
            raise ValueError('Wrong artifact selected for platform: ' + name)
        path = dist / name
        if not path.is_file() or path.stat().st_size != package['size'] or sha256(str(path)) != package['sha256']:
            raise ValueError('Artifact size or SHA-256 mismatch: ' + name)
    linux = manifest['linux']['x86_64']
    if linux['format'] != 'appimage' or linux['toolchain'] != LINUX_APPIMAGE_VERSION:
        raise ValueError('Invalid Linux metadata')
    required = ['Dojo-%s-%s' % (ver, suffix) for suffix in
                ('windows.zip', 'update.zip', 'linux.tar.gz', 'linux-x86_64.AppImage')]
    for name in required:
        if not (dist / name).is_file():
            raise ValueError('Missing release artifact: ' + name)
    return required


def assemble(dist, ver, base_url=None):
    manifest = json.loads((dist / 'dojo-update.json').read_text())
    linux = json.loads((dist / 'dojo-linux.json').read_text())
    if linux['version'] != ver:
        raise ValueError('Linux and Windows release versions differ')
    manifest['linux'] = linux['linux']
    if base_url:
        for p in (manifest['update'], manifest['full'], manifest['linux']['x86_64']):
            name = p['url'].rsplit('/', 1)[1]
            p['url'] = base_url.rstrip('/') + '/' + name
    names = validate(manifest, dist, ver)
    (dist / 'dojo-update.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (dist / 'SHA256SUMS').write_text(''.join(sha256(str(dist / name)) + '  ' + name + '\n' for name in names))
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dist', type=Path, default=Path('dist'))
    parser.add_argument('--base-url')
    args = parser.parse_args()
    assemble(args.dist, version(), args.base_url)
