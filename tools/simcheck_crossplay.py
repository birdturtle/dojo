#!/usr/bin/env python3
"""Collect equivalent offline field-boundary dumps from two configured game builds.

Uses --clients JSON from prepare_crossplay_builds/test_crossplay. The games run
sequentially with the exact same precomputed inputs, empty profiles and no online
action. Comparison is conservative and reports incomplete metadata explicitly.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from simcheck import MENU_PRESSES, fight_presses
from test_crossplay import Client, ROOT, environment, sha256, stop, windows_path

DEFAULT_FIELDS = '500,1000,1700,2200,2500,2800,3400,3950,4200,5000,5400,6000'


def describe_comparison(field, report):
    """Expose coverage failures separately from observed value differences."""
    objects = report.get('objects', [])
    changed = sorted((o for o in objects if o['different_bytes']),
                     key=lambda o: (-o['different_bytes'], o['identity']))
    coverage = [sum(r['uncovered_bytes'] for r in report.get(k, {}).values())
                for k in ('coverage_a', 'coverage_b')]
    unknown = sum(len(o.get('unknown_typed_references', [])) for o in objects)
    print('  Objects: %d compared, %d differing; unmatched A/B: %d/%d' % (
        len(objects), len(changed), len(report.get('only_a', [])), len(report.get('only_b', []))), flush=True)
    print('  Coverage: %d/%d uncovered bytes; %d unresolved typed references; %d metadata warnings' % (
        *coverage, unknown, len(report.get('warnings', []))), flush=True)
    regions = report.get('raw_regions', [])
    if regions:
        print('  Raw regions: ' + '; '.join('%s: %d differing bytes' % (
            r['name'], r['different_bytes']) for r in regions), flush=True)
    observations = report.get('gameplay_observations', {})
    if observations:
        print('  Gameplay observations A/B: %s / %s (%s)' % (
            observations.get('a'), observations.get('b'),
            'agree' if observations.get('a') == observations.get('b') else 'DIFFER'), flush=True)
    if changed:
        print('  Largest unresolved differences: ' + '; '.join('%s (%d bytes)' % (
            o['identity'], o['different_bytes']) for o in changed[:3]), flush=True)
    gpu_slots = sum(o.get('gpu_link_slots', 0) for o in objects)
    if gpu_slots:
        print('  Reviewed GPU slots: %d; relocated links compared by identity: %d; unresolved: %d; descriptor mismatches: %d' % (
            gpu_slots, sum(len(o.get('normalized_gpu_references', [])) for o in objects),
            sum(len(o.get('unknown_gpu_references', [])) for o in objects),
            sum(len(o.get('gpu_descriptor_mismatches', [])) for o in objects)), flush=True)
    literal_count = sum(1 for o in objects for r in o.get('normalized_typed_references', [])
                        if len(r['reference']) == 3 and r['reference'][0] == 'literal')
    if literal_count:
        print('  Compiler-anchored literal references compared by identity:', literal_count, flush=True)
    chain = report.get('current_gpu_chain')
    if chain:
        print('  Current GPU chain: A/B %s/%s; paired topology verified: %s; nodes: %d/%d' % (
            chain['a']['status'], chain['b']['status'], chain['topology_verified'],
            len(chain['a']['nodes']), len(chain['b']['nodes'])), flush=True)
        for label in ('a', 'b'):
            if chain[label].get('reason'):
                print('    ' + label + ': ' + chain[label]['reason'], flush=True)
    unions = report.get('union_observations', [])
    tables = report.get('model_table_observations', {})
    if tables.get('a_available') and tables.get('b_available'):
        entries = [entry for slot in tables['slots'] for entry in slot['references']]
        print('  Structurally valid model-table references: %d/%d matching targets (includes unverified lifetimes)' % (
            sum(entry['same_target'] for entry in entries), len(entries)), flush=True)
        current = [slot for slot in tables['slots'] if slot['same_structure']
                   and all(slot[label].get('current_archive_relation', {}).get('verified') for label in ('a', 'b'))]
        print('    Current archive header/allocation relations verified on both sides: %d tables, %d references' % (
            len(current), sum(len(slot['references']) for slot in current)), flush=True)
        print('    Archive-verified references compared by identity: %d; unresolved: %d' % (
            sum(len(o.get('normalized_model_table_references', [])) for o in objects),
            sum(len(o.get('unknown_model_table_references', [])) for o in objects)), flush=True)
    if unions:
        changed_unions = [u for u in unions if not u['raw_bytes_equal']]
        print('  Unions: %d sites, %d with different bytes; %d source-owned members verified' % (
            len(unions), len(changed_unions), sum(u['active_member_verified'] for u in unions)), flush=True)
        print('    %d differing sites fully explained under at least one typed alternative (conditional evidence)' %
              sum(bool(u.get('equivalent_under_alternatives')) for u in changed_unions), flush=True)
        for site in changed_unions[:3]:
            print('    %s %s: A/B %s / %s' % (site['identity'], site['path'],
                site['a']['bytes_hex'] if site['a'] else '<missing>',
                site['b']['bytes_hex'] if site['b'] else '<missing>'), flush=True)
    if report.get('incomplete'):
        print('  BLOCKED: incomplete state coverage; differences are not yet classified as gameplay divergence.', flush=True)


def compare_capture(root, records, fields, roots, output, literal_directory=None):
    """Reanalyse immutable captures; never launch a game or read the original disc."""
    tools = {name: sha256(ROOT / 'tools' / name) for name in
             ('simcheck_crossplay.py', 'statediff.py', 'state_symbols.py', 'state_image.py', 'state_literals.py', 'state_log.py', 'state_model_tables.py', 'state_gpu_chain.py', 'state_scene_ownership.py')}
    frozen = output / 'tools'
    frozen.mkdir()
    for name, expected in tools.items():
        shutil.copy2(ROOT / 'tools' / name, frozen / name)
        if sha256(frozen / name) != expected:
            raise RuntimeError('Comparison tools changed while archiving their source')
    for record in records:
        image, symbols = Path(record['image']), Path(record['symbol_file'])
        if not image.resolve().is_relative_to(root.resolve()) or not symbols.resolve().is_relative_to(root.resolve()):
            raise ValueError('Analysis requires archived image/debug files within the capture')
        if sha256(image) != record['sha256']:
            raise ValueError('Archived executable identity changed')
        if record.get('symbol_sha256') and sha256(symbols) != record['symbol_sha256']:
            raise ValueError('Archived symbol identity changed')
    literal_manifests = []
    if literal_directory is not None:
        if not literal_directory.resolve().is_relative_to(root.resolve()):
            raise ValueError('Literal metadata must be archived inside the capture')
        directory = output / 'literals'
        directory.mkdir()
        for i, record in enumerate(records):
            source = literal_directory / ('client-%d.json' % i)
            if not source.resolve().is_relative_to(root.resolve()):
                raise ValueError('Literal manifest must be archived inside the capture')
            metadata = json.loads(source.read_text())
            if metadata.get('image_sha256') != record['sha256']:
                raise ValueError('Literal metadata executable identity changed')
            target = directory / source.name
            expected = sha256(source)
            shutil.copy2(source, target)
            if sha256(target) != expected:
                raise ValueError('Literal metadata changed while archiving')
            literal_manifests.append({'file': str(target), 'sha256': expected})
    comparisons = []
    for field in fields:
        command = [sys.executable, str(frozen / 'statediff.py')]
        for index, record in enumerate(records):
            profile = root / ('client-%d' % index)
            command.extend([str(profile / 'data' / ('state_%06d.bin' % field)),
                            str(profile / 'game.log'), record['symbol_file']])
        report = output / ('field-%06d.json' % field)
        command.extend(['--json', str(report)])
        for label, item in zip(('a', 'b'), literal_manifests):
            command.extend(['--' + label + '-literals', item['file']])
        for value in roots:
            command.extend(['--root', value])
        result = subprocess.run(command, capture_output=True, text=True, timeout=300)
        (output / ('field-%06d.txt' % field)).write_text(result.stdout + result.stderr)
        code = result.returncode if report.is_file() else 2
        comparisons.append({'field': field, 'returncode': code, 'report': str(report),
                            'snapshots': [sha256(root / ('client-%d/data/state_%06d.bin' % (i, field))) for i in range(2)]})
        print('Field', field, ':', {0: 'covered values equivalent', 1: 'differences', 2: 'incomplete diagnostics'}.get(code, 'tool failure'), flush=True)
        if report.is_file():
            describe_comparison(field, json.loads(report.read_text()))
        else:
            print('  No JSON report; see', output / ('field-%06d.txt' % field), flush=True)
    if any(sha256(frozen / name) != value for name, value in tools.items()):
        raise RuntimeError('Comparison tools changed during analysis; rerun analysis of the retained capture')
    if any(sha256(Path(item['file'])) != item['sha256'] for item in literal_manifests):
        raise ValueError('Archived literal metadata changed during analysis')
    (output / 'analysis.json').write_text(json.dumps({'capture': str(root), 'comparisons': comparisons,
        'images': [r['sha256'] for r in records], 'tools': tools, 'literal_manifests': literal_manifests,
        'crossplay_verified': False}, indent=2) + '\n')
    print('Detailed per-object reports:', output, flush=True)
    print('Crossplay remains unverified. Reanalyse these captures without rerunning games using --analyse-existing.', flush=True)
    return comparisons


def comparison_exit(comparisons):
    if any(item['returncode'] not in (0, 1) for item in comparisons):
        return 2
    return 1 if any(item['returncode'] != 0 for item in comparisons) else 0


def scripted_environment(work, fields, presses):
    env = environment(work, 'dojo_offline_fixture', '127.0.0.1:9')
    for key in ('DOJO_ONLINE', 'DOJO_PRESS_TICKS', 'DOJO_CROSSPLAY_TRACE', 'DOJO_DUMP_DESYNC',
                'DOJO_NET_LAG', 'DOJO_NET_LOSS'):
        env.pop(key, None)
    env.update(DOJO_PRESS=presses, DOJO_EXIT_FIELD=str(max(fields) + 1),
               DOJO_DUMP_STATE=','.join(map(str, fields)))
    return env


def collect(client, work, fields, presses, timeout, register_probe=None, progress=None):
    for name in ('config', 'data', 'cache'):
        (work / name).mkdir(parents=True)
    env = scripted_environment(work, fields, presses)
    if register_probe is not None:
        env['DOJO_ASM_REGISTER_PROBE'] = register_probe
    if client.wine_prefix:
        env['WINEPREFIX'] = str(Path(client.wine_prefix).resolve())
        env['WINEARCH'] = 'win64'
    config = work / 'config/dojo.ini'
    config.write_text('offline = 1\nvolume = 0\nrumble = 0\ndualsense_haptics = 0\naspect = 16:9\n')
    env['DOJO_CONFIG_FILE'] = windows_path(config, client, env)
    identity = uuid.uuid4().hex
    env['DOJO_CROSSPLAY_RUN'] = identity
    command = [*client.runner, str(client.game), windows_path(client.disc, client, env)]
    record = {'platform': client.platform, 'executable': str(client.game), 'sha256': sha256(client.game),
              'disc_sha256': sha256(client.disc), 'command': command,
              'environment': {k: v for k, v in env.items() if k.startswith(('DOJO_', 'XDG_', 'WINE'))}}
    # Keep exact image/debug files with the dumps before later fixes change addresses.
    symbols_dir = work / 'symbols'
    symbols_dir.mkdir()
    image = symbols_dir / client.game.name
    shutil.copy2(client.game, image)
    if sha256(image) != record['sha256']:
        raise RuntimeError('Executable changed while collecting its identity')
    symbol_file = image
    if client.platform == 'windows':
        symbol_file = image.with_suffix('.pdb')
        shutil.copy2(client.game.with_suffix('.pdb'), symbol_file)
    record.update(image=str(image), symbol_file=str(symbol_file), symbol_sha256=sha256(symbol_file))
    (work / 'client.json').write_text(json.dumps(record, indent=2) + '\n')
    processes = []
    try:
        with (work / 'game.log').open('w') as log:
            process = subprocess.Popen(command, cwd=work / 'data', env=env, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=os.name != 'nt', creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0)
            processes.append(process)
            if progress is None:
                code = process.wait(timeout=timeout)
            else:
                deadline, seen = time.monotonic() + timeout, set()
                while True:
                    for field in fields:
                        if field not in seen and (work / 'data' / ('state_%06d.bin' % field)).is_file():
                            progress(field)
                            seen.add(field)
                    if process.poll() is not None:
                        code = process.returncode
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(command, timeout)
                    try:
                        process.wait(timeout=min(1.0, remaining))
                    except subprocess.TimeoutExpired:
                        pass
            if code != 0:
                raise RuntimeError('Client failed: ' + str(work / 'game.log'))
    finally:
        stop(processes, identity)
    for field in fields:
        dump = work / 'data' / ('state_%06d.bin' % field)
        if not dump.is_file() or not dump.stat().st_size:
            raise RuntimeError('No snapshot at requested emulated field %d: %s' % (field, dump))
        if progress is not None and field not in seen:
            progress(field)
            seen.add(field)
    if sha256(client.game) != record['sha256']:
        raise RuntimeError('Executable changed during the run; snapshots cannot be bound reliably')
    return record


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--clients', type=Path)
    source.add_argument('--analyse-existing', type=Path, help='Recompare retained dumps/images without rerunning either game')
    p.add_argument('--fields', default=DEFAULT_FIELDS)
    p.add_argument('--timeout', type=float, default=900, help='Bound per client, seconds')
    p.add_argument('--output', type=Path)
    p.add_argument('--compare', action='store_true', help='Compare using exact debug metadata after collection')
    p.add_argument('--literal-metadata', type=Path, help='Archived literal manifest directory from make_literal_manifest.py')
    p.add_argument('--root', action='append', default=[], help='Source mapping LABEL=PATH for statediff')
    args = p.parse_args(argv)
    if args.analyse_existing:
        root = args.analyse_existing.resolve()
        try:
            manifest = json.loads((root / 'run.json').read_text())
            if len(manifest['clients']) != 2 or not manifest['fields']:
                raise ValueError('Capture requires two archived clients and recorded field boundaries')
            output = Path(tempfile.mkdtemp(prefix='analysis-', dir=root))
            print('Read-only capture analysis:', output, flush=True)
            return comparison_exit(compare_capture(root, manifest['clients'], manifest['fields'], args.root, output,
                                                   args.literal_metadata))
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            print('Analysis failed:', error, file=sys.stderr)
            return 2
    fields = sorted(set(map(int, args.fields.split(','))))
    if args.literal_metadata:
        p.error('--literal-metadata requires --analyse-existing; generate metadata after collecting the capture')
    if not fields or fields[0] < 1 or fields[-1] > 1000000 or args.timeout <= 0:
        p.error('Require positive bounded fields (<=1000000) and timeout')
    entries = json.loads(args.clients.read_text())
    if len(entries) != 2:
        p.error('Supply exactly two independently configured clients')
    clients = [Client(v['platform'], Path(v['game']), Path(v['disc']), v.get('runner', []), v.get('wine_prefix')) for v in entries]
    for client in clients:
        client.validate()
    if sha256(clients[0].disc) != sha256(clients[1].disc):
        p.error('Disc contents differ between clients')
    parent = ROOT / 'build/crossplay'
    parent.mkdir(parents=True, exist_ok=True)
    if args.output:
        root = args.output.resolve()
        root.mkdir(parents=True, exist_ok=False)
    else:
        root = Path(tempfile.mkdtemp(prefix='simulation-', dir=parent))
    presses = ','.join(MENU_PRESSES + fight_presses(1900, max(fields) + 1))
    manifest = {'status': 'failed', 'source_commit': subprocess.check_output(
        ['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(), 'fields': fields,
        'input_script': presses, 'clients': [], 'comparisons': [], 'crossplay_verified': False}
    (root / 'run.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print('Offline diagnostics retained at:', root, flush=True)
    try:
        for index, client in enumerate(clients):
            print('Collecting client', index, client.platform, flush=True)
            manifest['clients'].append(collect(client, root / ('client-%d' % index), fields, presses, args.timeout))
        manifest['status'] = 'collected'
        if args.compare:
            manifest['comparisons'] = compare_capture(root, manifest['clients'], fields, args.root, root)
            manifest['status'] = 'compared'
        print('Collected requested snapshots. Gameplay coverage and differences still require review.', flush=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        manifest['status'] = 'failed'
        manifest['error'] = str(error)
        print('FAIL:', error, file=sys.stderr)
    finally:
        (root / 'run.json').write_text(json.dumps(manifest, indent=2) + '\n')
    if manifest['status'] == 'failed':
        return 2
    return comparison_exit(manifest['comparisons'])


if __name__ == '__main__':
    sys.exit(main())
