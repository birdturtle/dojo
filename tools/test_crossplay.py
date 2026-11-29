#!/usr/bin/env python3
"""Private multiplayer evidence collector. Requires real, independently built games.

Only same-platform validation is expected before the determinism/compatibility gates.
No game, disc or state dump is uploaded. Every run retains its private diagnostics.
"""
import argparse
import asyncio
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parent.parent
BASELINE = '314c121f5cd48bf8754e84ab3182d6e5b18fdc92'
HASH = re.compile(r'^netplay: settled field (\d+) hash ([0-9a-f]{16})$', re.M)
CHECKPOINT = re.compile(r'^netplay: checkpoint field (\d+) state (\d+) winner (-?\d+) rollbacks (\d+) rolled (\d+)$', re.M)
MATCH = re.compile(r'^online: match (\d+) against (\S+), (direct|relayed), (\d+) ticks a frame, rules (\d+)$', re.M)


class EvidenceError(RuntimeError):
    pass


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@dataclass
class Client:
    platform: str
    game: Path
    disc: Path
    runner: tuple = ()
    wine_prefix: Path | None = None

    def validate(self):
        self.game = self.game.expanduser().resolve()
        self.disc = self.disc.expanduser().resolve()
        if self.platform not in ('linux', 'windows') or not self.game.is_file():
            raise ValueError('Each client needs a linux/windows platform and an existing executable')
        if not self.disc.is_file() or self.disc.suffix.lower() != '.bin':
            raise ValueError('Each client needs its original .bin disc image')
        with self.game.open('rb') as stream:
            header = stream.read(64)
            if self.platform == 'linux':
                valid = header[:6] == b'\x7fELF\x01\x01' and header[18:20] == b'\x03\x00'
            else:
                valid = header[:2] == b'MZ' and len(header) == 64
                if valid:
                    stream.seek(int.from_bytes(header[60:64], 'little'))
                    valid = stream.read(6) == b'PE\x00\x00\x4c\x01'
        if not valid:
            raise ValueError('Expected an i686 ' + self.platform + ' executable: ' + str(self.game))
        if not isinstance(self.runner, (tuple, list)) or not all(isinstance(v, str) for v in self.runner):
            raise ValueError('runner must be an argument array, not a shell command')
        if self.platform == 'windows' and os.name != 'nt' and not self.runner:
            raise ValueError('Windows on a non-Windows host needs an explicit runner (for example --windows-runner wine)')


def environment(work, name, server, *, lag=0, loss=0, relay=False, dump=None, seed=12345):
    # An inherited replay, DOJO_NET, update or debugging flag must not redirect this run.
    env = {key: value for key, value in os.environ.items() if not key.startswith('DOJO_')}
    for key in ('APPDIR', 'APPIMAGE', 'LD_LIBRARY_PATH', 'LD_PRELOAD', 'PYTHONHOME', 'PYTHONPATH',
                'TCL_LIBRARY', 'TK_LIBRARY'):
        env.pop(key, None)
    env.update(XDG_CONFIG_HOME=str(work / 'config'), XDG_DATA_HOME=str(work / 'data'),
               XDG_CACHE_HOME=str(work / 'cache'), DOJO_CONFIG_FILE=str(work / 'config/dojo.ini'),
               DOJO_SERVER=server, DOJO_ONLINE='quick', DOJO_HIDDEN='1', DOJO_FAST='1',
               DOJO_KEEP_SETTINGS='1', DOJO_RENDERER='software', DOJO_FPS='60', DOJO_RULES='0', DOJO_FIRST_TO='0',
               DOJO_HASH_EVERY='30', DOJO_CROSSPLAY_TRACE='1', DOJO_DUMP_DESYNC='1',
               DOJO_QUICK_MAX_PING='1000', DOJO_NET_LAG=str(lag), DOJO_NET_LOSS=str(loss),
               DOJO_PRESS_TICKS=str(seed), USER=name, USERNAME=name)
    # Character/weapon selection needs X; the existing tick generator never presses it.
    env['DOJO_PRESS'] = ','.join('%d:x' % field for field in range(0, 40000, 60))
    if relay:
        env['DOJO_NO_DIRECT'] = '1'
    if dump:
        env['DOJO_DUMP_SETTLED'] = dump
    return env


def records(text):
    if re.search(r'\bdesync\b|\bdesynchron\w*', text, re.I):
        raise EvidenceError('A client reported desynchronization')
    hashes = {}
    for field, value in HASH.findall(text):
        field = int(field)
        if field in hashes and hashes[field] != value:
            raise EvidenceError('A client reported conflicting hashes for one field')
        hashes[field] = value
    points = {int(f): (int(state), int(winner), int(rollbacks), int(rolled))
              for f, state, winner, rollbacks, rolled in CHECKPOINT.findall(text)}
    matches = MATCH.findall(text)
    if len({m[0] for m in matches}) > 1:
        raise EvidenceError('Unexpected replacement match: fields cannot be mixed between sessions')
    return hashes, points, matches


def assess(texts, *, min_fields=6000, min_hashes=20, combat_samples=10, require_rollback=False,
           require_bout=True, relay=False):
    """None means incomplete, never a pass. Compare only identical settled boundaries."""
    parsed = [records(text) for text in texts]
    if any(not matches for _, _, matches in parsed):
        return None
    matches = [item[2][-1] for item in parsed]
    if matches[0][0] != matches[1][0] or matches[0][3:] != matches[1][3:]:
        raise EvidenceError('Clients disagree on match identity or negotiated settings')
    if relay and any(m[2] != 'relayed' for m in matches):
        raise EvidenceError('Forced-relay test used a direct connection')
    shared = sorted(set(parsed[0][0]) & set(parsed[1][0]))
    for field in shared:
        if parsed[0][0][field] != parsed[1][0][field]:
            raise EvidenceError('Settled-state hashes differ at field %d' % field)
    if len(shared) < min_hashes or shared[-1] < min_fields:
        return None
    combat = []
    winners = []
    for field in shared:
        points = [p[1].get(field) for p in parsed]
        if any(p is None for p in points):
            continue
        if points[0][:2] != points[1][:2]:
            raise EvidenceError('Settled gameplay/outcome differs at field %d' % field)
        if points[0][0] == 2:  # GAME_STATE_UPDATE_COMBAT, also used in NetplayFilterButtons.
            combat.append(field)
        if any(point[2] > 0 and point[3] == 0 for point in points):
            raise EvidenceError('Invalid rollback diagnostics')
        # A winner is meaningful only in post-combat replay/results, not selection/loading.
        if points[0][1] in (0, 1) and points[0][0] >= 17 and combat:
            winners.append((field, points[0][1]))
    if len(combat) < combat_samples or (require_bout and not winners):
        return None
    rollback_counts = [max((point[2] for point in points.values()), default=0) for _, points, _ in parsed]
    if require_rollback and not any(rollback_counts):
        return None
    return {'match': matches[0][0], 'shared_hashes': len(shared), 'last_shared_field': shared[-1],
            'combat_samples': len(combat), 'bout_results': winners, 'rollbacks': rollback_counts,
            'hash_kind': 'native', 'crossplay_verified': False}


def windows_path(path, client, env):
    if client.platform != 'windows' or os.name == 'nt':
        return str(path)
    # This adapter handles Wine; native Windows needs no path translation. Remote machines
    # need a future explicit transport/tunnel adapter, not an SSH command pointed at localhost.
    return subprocess.check_output(['winepath', '-w', str(path)], env=env, text=True, timeout=30).strip()


def stop(processes, identity):
    for process in processes:
        if os.name == 'nt':
            if process.poll() is None:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, timeout=15)
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    # Wine/runtime helpers may detach. Only terminate our UID's uniquely tagged descendants.
    def tagged_signal(which):
        if os.name == 'nt' or not Path('/proc').is_dir():
            return
        marker = ('DOJO_CROSSPLAY_RUN=' + identity).encode()
        for folder in Path('/proc').iterdir():
            if not folder.name.isdigit():
                continue
            try:
                if folder.stat().st_uid == os.getuid() and marker in (folder / 'environ').read_bytes().split(b'\0'):
                    os.kill(int(folder.name), which)
            except (OSError, ProcessLookupError):
                pass
    tagged_signal(signal.SIGTERM)
    for process in processes:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            if os.name == 'nt':
                process.kill()
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            process.wait(timeout=5)
    if os.name != 'nt':
        tagged_signal(signal.SIGKILL)


async def check(clients, args, root):
    spec = importlib.util.spec_from_file_location('dojo_private_matchmaker', ROOT / 'server/matchmaker.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    audit = (root / 'server.jsonl').open('w', encoding='utf-8')

    class PrivateMatchmaker(module.Matchmaker):
        def datagram_received(self, data, addr):
            if addr[0] != '127.0.0.1':
                return
            if data.startswith(b'BBMM HELLO '):
                audit.write(json.dumps({'event': 'hello', 'address': addr, 'message': data.decode(errors='replace')}) + '\n')
                audit.flush()
            super().datagram_received(data, addr)

    transport = None
    processes, streams = [], []
    names = ['dojo_%s_%d' % (uuid.uuid4().hex[:8], i) for i in range(2)]
    identity = uuid.uuid4().hex
    try:
        transport, server = await asyncio.get_running_loop().create_datagram_endpoint(
            PrivateMatchmaker, local_addr=('127.0.0.1', 0))
        address = '127.0.0.1:%d' % transport.get_extra_info('sockname')[1]
        manifest = {'baseline': BASELINE, 'source': subprocess.check_output(
            ['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(), 'server': address,
            'settings': vars(args), 'clients': []}
        for i, client in enumerate(clients):
            work = root / ('client-%d' % i)
            for name in ('config', 'data', 'cache'):
                (work / name).mkdir(parents=True)
            env = environment(work, names[i], address, lag=args.lag, loss=args.loss,
                              relay=args.relay, dump=args.dump_settled, seed=12345 + i)
            env['DOJO_CROSSPLAY_RUN'] = identity
            if client.wine_prefix:
                env['WINEPREFIX'] = str(Path(client.wine_prefix).expanduser().resolve())
                env['WINEARCH'] = 'win64'
            config = work / 'config/dojo.ini'
            config.write_text('name = %s\nserver = %s\naspect = 16:9\noffline = 0\nvolume = 0\nrumble = 0\n'
                              'dualsense_haptics = 0\nonline_delay = 0\n' % (names[i], address))
            env['DOJO_CONFIG_FILE'] = windows_path(config, client, env)
            command = [*client.runner, str(client.game), windows_path(client.disc, client, env)]
            manifest['clients'].append({'platform': client.platform, 'executable': str(client.game),
                'sha256': sha256(client.game), 'runner': list(client.runner), 'disc_sha256': sha256(client.disc),
                'name': names[i], 'environment': {k: v for k, v in env.items() if k.startswith('DOJO_') or k.startswith('XDG_')}})
            (root / 'run.json').write_text(json.dumps(manifest, indent=2, default=str) + '\n')
            stream = (work / 'game.log').open('w', encoding='utf-8')
            streams.append(stream)
            processes.append(subprocess.Popen(command, cwd=work / 'data', env=env, stdout=stream,
                stderr=subprocess.STDOUT, start_new_session=os.name != 'nt',
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0))
        (root / 'run.json').write_text(json.dumps(manifest, indent=2, default=str) + '\n')
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            texts = [(root / ('client-%d/game.log' % i)).read_text(errors='replace') for i in range(2)]
            evidence = assess(texts, min_fields=args.fields, require_rollback=args.require_rollback,
                              require_bout=not args.allow_incomplete_bout, relay=args.relay)
            if any(p.poll() is not None for p in processes):
                raise EvidenceError('A client exited before the evidence requirements were met')
            if evidence:
                observed = {c.name for c in server.clients.values()}
                if observed != set(names):
                    raise EvidenceError('Private server did not register exactly the configured clients')
                if any(m[0][1] != names[1 - i] for i, (_, _, m) in enumerate([records(t) for t in texts])):
                    raise EvidenceError('A client matched an unexpected peer')
                return evidence
            await asyncio.sleep(.1)
        raise TimeoutError('No passing settled-hash/combat/bout evidence before timeout; inspect retained logs')
    finally:
        stop(processes, identity)
        for stream in streams:
            stream.close()
        if transport:
            transport.close()
        audit.close()


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--linux-game', type=Path)
    p.add_argument('--windows-game', type=Path)
    p.add_argument('--windows-runner', nargs='+', default=[])
    p.add_argument('--disc', type=Path)
    p.add_argument('--clients', type=Path, help='JSON array of two {platform,game,disc,runner:[]} clients')
    p.add_argument('--output', type=Path, help='New directory for retained diagnostics (default build/crossplay/run-*)')
    p.add_argument('--timeout', type=float, default=240)
    p.add_argument('--fields', type=int, default=6000)
    p.add_argument('--lag', type=int, default=0)
    p.add_argument('--loss', type=int, default=0)
    p.add_argument('--relay', action='store_true')
    p.add_argument('--require-rollback', action='store_true')
    p.add_argument('--dump-settled', help='Existing DOJO_DUMP_SETTLED selector, e.g. all or 300')
    p.add_argument('--allow-incomplete-bout', action='store_true', help='Investigation only; result is not a completed-match pass')
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if args.timeout <= 0 or args.fields < 600 or args.lag < 0 or not 0 <= args.loss <= 100:
        p.error('Require positive timeout, >=600 fields, nonnegative lag and 0..100 loss')
    if args.clients:
        if args.linux_game or args.windows_game or args.disc or args.windows_runner:
            p.error('--clients cannot be combined with shorthand client options')
        if not args.clients.is_file():
            p.error('Client configuration not found: %s. Run tools/prepare_crossplay_builds.py and wait '
                    'for its Ready message before starting the test. If preparation stopped, inspect '
                    'build/crossplay/build-windows.log or build-linux.log.' % args.clients)
        clients = [Client(v['platform'], Path(v['game']), Path(v['disc']), v.get('runner', []), v.get('wine_prefix'))
                   for v in json.loads(args.clients.read_text())]
    else:
        if not args.disc or not (args.linux_game or args.windows_game):
            p.error('Supply --disc and at least one game, or --clients')
        clients = []
        if args.linux_game:
            clients.append(Client('linux', args.linux_game, args.disc))
        if args.windows_game:
            clients.append(Client('windows', args.windows_game, args.disc, args.windows_runner))
        if len(clients) == 1:
            clients.append(Client(clients[0].platform, clients[0].game, clients[0].disc, clients[0].runner))
    if len(clients) != 2:
        p.error('Exactly two clients are required')
    for client in clients:
        client.validate()
    if args.output:
        root = args.output.expanduser().resolve()
        root.mkdir(parents=True, exist_ok=False)
    else:
        parent = ROOT / 'build/crossplay'
        parent.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix='run-', dir=parent))
    result = {'status': 'failed', 'crossplay_verified': False}
    print('Diagnostics retained at:', root, flush=True)
    try:
        result.update(asyncio.run(check(clients, args, root)))
        result['status'] = 'investigation' if args.allow_incomplete_bout else 'passed'
        print('PASS: private match evidence collected' if result['status'] == 'passed' else 'INVESTIGATION: incomplete-bout evidence only')
    except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as error:
        result['error'] = str(error)
        print('FAIL:', error, file=sys.stderr)
    finally:
        (root / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
