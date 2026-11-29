#!/usr/bin/env python3
"""Run two existing i686 game builds against a loopback-only local matchmaker.

Requires the player's original .bin disc, a working SDL display, and i686 execution.
Uses disposable settings/saves and the existing game's scripted online mode. It does
not build/distribute game assets, change protocols, or contact production matchmaking.
"""
import argparse
import asyncio
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dojo_paths import AppPaths


async def check(args, root):
    spec = importlib.util.spec_from_file_location('local_dojo_matchmaker',
        Path(__file__).resolve().parent.parent / 'server/matchmaker.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    loop = asyncio.get_running_loop()
    transport, matchmaker = await loop.create_datagram_endpoint(module.Matchmaker, local_addr=('127.0.0.1', 0))
    host, port = transport.get_extra_info('sockname')
    assert host == '127.0.0.1'
    processes, logs = [], []
    try:
        for player in range(2):
            work = root / ('player-%d' % player)
            work.mkdir()
            env = dict(os.environ, XDG_CONFIG_HOME=str(work / 'config'), XDG_DATA_HOME=str(work / 'data'),
                       XDG_CACHE_HOME=str(work / 'cache'))
            for key in ('APPIMAGE', 'APPDIR'):
                env.pop(key, None)
            paths = AppPaths(work, env=env, home=work)
            paths.initialize()
            paths.ini.write_text('offline = 0\nvolume = 0\nrumble = 0\n')
            env = paths.game_env(env)
            env.update(DOJO_SERVER='%s:%d' % (host, port), DOJO_HIDDEN='1', DOJO_FAST='1',
                       DOJO_RENDERER='software', DOJO_ONLINE='quick', DOJO_PRESS_TICKS=str(12345 + player),
                       DOJO_HASH_EVERY='60', DOJO_DUMP_DESYNC='1', DOJO_QUICK_MAX_PING='1000')
            for key in ('APPIMAGE', 'APPDIR', 'DOJO_EXIT_FIELD', 'DOJO_PRESS', 'DOJO_REPLAY', 'DOJO_KEEP_SETTINGS'):
                env.pop(key, None)
            log = (work / 'game.log').open('w')
            logs.append(log)
            processes.append(subprocess.Popen([str(args.game), str(args.disc)], cwd=paths.data, env=env,
                                               stdout=log, stderr=subprocess.STDOUT))
        deadline = time.monotonic() + args.timeout
        playing_since = None
        while time.monotonic() < deadline:
            texts = [(root / ('player-%d/game.log' % p)).read_text(errors='replace') for p in range(2)]
            if any('desync' in text.lower() or 'desynchron' in text.lower() for text in texts):
                raise RuntimeError('The game reported a desynchronization')
            if any(process.poll() is not None for process in processes):
                raise RuntimeError('A game exited before the multiplayer smoke test completed')
            if len(matchmaker.clients) == 2 and all('online: match ' in text for text in texts):
                playing_since = playing_since or time.monotonic()
                if time.monotonic() - playing_since >= 3:
                    print('PASS: both compiled games reached the loopback matchmaker through DOJO_SERVER')
                    print('PASS: both games started a Linux-to-Linux match; no desync reported during the smoke interval')
                    return
            await asyncio.sleep(.1)
        raise TimeoutError('The two games did not start a local match')
    except Exception:
        for player in range(2):
            path = root / ('player-%d/game.log' % player)
            if path.exists():
                print('Player %d last output:\n%s' % (player, '\n'.join(path.read_text(errors='replace').splitlines()[-40:])), file=sys.stderr)
        raise
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()
        transport.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--game', type=Path, required=True, help='Already-built i686 dojo executable')
    p.add_argument('--disc', type=Path, required=True, help='Original .bin disc image (not a .cue)')
    p.add_argument('--timeout', type=int, default=90)
    args = p.parse_args()
    args.game, args.disc = args.game.resolve(), args.disc.resolve()
    if not args.disc.is_file() or args.disc.suffix.lower() != '.bin':
        p.error('Supply the original .bin disc image')
    with args.game.open('rb') as f:
        if f.read(5) != b'\x7fELF\x01':
            p.error('Supply the existing native i686 game executable')
    with tempfile.TemporaryDirectory(prefix='dojo local multiplayer ü ') as tmp:
        asyncio.run(check(args, Path(tmp)))


if __name__ == '__main__':
    main()
