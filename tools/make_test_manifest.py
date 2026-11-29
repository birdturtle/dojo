#!/usr/bin/env python3
"""Make a local-only Linux update manifest; never derive artifact URLs from upstream."""
import argparse
import json
from pathlib import Path
import sys
import urllib.parse
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dojo_update import validate_appimage
from fetch_toolchain import LINUX_APPIMAGE_VERSION, sha256


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('artifact', type=Path)
    p.add_argument('--version', required=True, help='Must match the version compiled into the test AppImage')
    p.add_argument('--base-url', default='http://127.0.0.1:8080')
    p.add_argument('--output', type=Path, default=Path('dist/dojo-update.json'))
    args = p.parse_args()
    if urllib.parse.urlparse(args.base_url).hostname not in ('127.0.0.1', 'localhost', '::1'):
        p.error('Use a loopback test server URL')
    validate_appimage(args.artifact)
    package = {'format': 'appimage', 'toolchain': LINUX_APPIMAGE_VERSION,
               'url': args.base_url.rstrip('/') + '/' + urllib.parse.quote(args.artifact.name),
               'sha256': sha256(str(args.artifact)), 'size': args.artifact.stat().st_size}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'version': args.version, 'notes': '', 'linux': {'x86_64': package}}, indent=2) + '\n')


if __name__ == '__main__':
    main()
