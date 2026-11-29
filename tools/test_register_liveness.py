#!/usr/bin/env python3
"""Falsify dormant-register assumptions with isolated same-build offline runs.

Two observe-only controls must agree before a third run poisons dormant VM
registers. Compare all five saved regions, including VRAM. Only the explicitly
perturbed register bytes are masked, and only at matching quiescent boundaries.
This does not prove general liveness or enable canonical/multiplayer checksums.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

from simcheck import MENU_PRESSES, fight_presses
from simcheck_crossplay import DEFAULT_FIELDS, collect
from state_image import Image
from state_symbols import load
from state_log import diagnostic_lines
from statediff import raw, regions
from test_crossplay import Client, ROOT, sha256

BANKS = tuple('build/generated/' + name + '.c' for name in ('asm_rec', 'libgte_rec', 'press_rec'))
POISONED_REGISTERS = tuple(i for i in range(1, 32) if i not in (29, 31))
LOG = re.compile(r'^asm-register-probe: unit=([A-Za-z0-9_+]+) seed=([0-9a-f]{8}) '
                 r'entries=(\d+) outer=(\d+) poisoned=(\d+)(?: printf=([0-9a-f]+))?$', re.M)
ANALYSIS_SOURCES = tuple('tools/' + name for name in (
    'test_register_liveness.py', 'simcheck_crossplay.py', 'simcheck.py', 'test_crossplay.py',
    'state_symbols.py', 'state_image.py', 'state_literals.py', 'state_log.py', 'state_model_tables.py', 'state_gpu_chain.py', 'state_scene_ownership.py', 'statediff.py')) + ('server/matchmaker.py',)


def probe_log(path):
    found = {}
    for line in diagnostic_lines(path):
        match = LOG.fullmatch(line)
        if match is None:
            continue
        if match[1] in found:
            raise ValueError('Duplicate register probe report: ' + match[1])
        values = dict(zip(('entries', 'outer', 'poisoned'), map(int, match.group(3, 4, 5))))
        if not 0 <= values['poisoned'] <= values['outer'] <= values['entries']:
            raise ValueError('Invalid register probe counters')
        found[match[1]] = {'seed': int(match[2], 16), **values}
        if match[6] is not None:
            found[match[1]]['host_printf'] = int(match[6], 16)
    return found


def locate(regs, symbol):
    matches = [(index, symbol.address - base) for index, (base, size) in regs.items()
               if index in (0, 1) and base <= symbol.address and symbol.address + symbol.size <= base + size]
    if len(matches) != 1:
        raise ValueError('Register metadata is outside simulation storage: ' + symbol.identity)
    return matches[0]


def register_schema(inventory, regs):
    symbols = {s.identity: s for s in inventory.symbols if s.kind == 'data' and s.stable}
    image = Image(inventory.image_path)
    banks = []
    for prefix in BANKS:
        members = {}
        for name, size in (('R', 128), ('HI', 4), ('LO', 4), ('sContextDepth', 4)):
            symbol = symbols.get(prefix + '::' + name)
            if symbol is None or symbol.size != size or not symbol.typed or symbol.pointers:
                raise ValueError('Rebuild diagnostic game: missing exact register metadata ' + prefix + '::' + name)
            members[name] = locate(regs, symbol)
        label = symbols.get(prefix + '::sRegisterProbeUnit')
        config = symbols.get(prefix + '::sRegisterProbe')
        if (label is None or not label.size or label.size > 2048 or config is None
                or config.size != 24 or not config.typed or config.pointers):
            raise ValueError('Register probe is unavailable; rebuild with DOJO_ASM_DIAGNOSTICS and state anchors')
        if any(config.address < base + size and base < config.address + config.size
               for i, (base, size) in regs.items() if i in (0, 1)):
            raise ValueError('Probe configuration incorrectly entered simulation storage')
        text = image.readonly_bytes(label.address, label.size)
        if not text or text[-1:] != b'\0' or b'\0' in text[:-1]:
            raise ValueError('Invalid register probe unit identity')
        unit = text[:-1].decode('ascii')
        if not re.fullmatch(r'[A-Za-z0-9_+]+', unit):
            raise ValueError('Unsupported register probe unit identity')
        banks.append({'prefix': prefix, 'unit': unit, 'members': members})
    if len({b['unit'] for b in banks}) != len(banks):
        raise ValueError('Ambiguous register probe unit identities')
    return symbols, banks


def load_side(root, role, record):
    image, debug = Path(record['image']), Path(record['symbol_file'])
    if any(not p.resolve().is_relative_to(root.resolve()) for p in (image, debug)):
        raise ValueError('Require executable/debug archives within the probe capture')
    if sha256(image) != record['sha256'] or sha256(debug) != record['symbol_sha256']:
        raise ValueError('Archived register probe executable/debug identity changed')
    inventory = load(debug)
    if inventory.image_sha256 != record['sha256']:
        raise ValueError('Debug metadata does not match probe executable')
    work = root / role
    regs = regions(work / 'game.log')
    symbols, banks = register_schema(inventory, regs)
    callback = symbols.get('GPU_printf')
    if (callback is None or callback.size != 4 or not callback.typed
            or tuple(callback.pointers) != ((0, 4, 'function'),)):
        raise ValueError('Missing exact GPU_printf function-pointer metadata in game archive')
    return {'work': work, 'regions': regs, 'symbols': symbols, 'banks': banks,
            'probes': probe_log(work / 'game.log'), 'sha256': record['sha256']}


def mask_subjects(a, b, regs, banks):
    """Return copies: preserve zero/SP/RA and every bank that is active on either side."""
    left = [bytearray(raw(a, regs, i)) for i in range(5)]
    right = [bytearray(raw(b, regs, i)) for i in range(5)]
    masked, changed, active = 0, 0, []
    for bank in banks:
        index, offset = bank['members']['sContextDepth']
        depths = [struct.unpack_from('<I', data[index], offset)[0] for data in (left, right)]
        if any(depths):
            active.append({'unit': bank['unit'], 'depths': depths})
            continue
        spans = [(bank['members']['R'][0], bank['members']['R'][1] + i * 4) for i in POISONED_REGISTERS]
        spans += [bank['members'][name] for name in ('HI', 'LO')]
        for index, offset in spans:
            if index not in (0, 1) or not 0 <= offset <= len(left[index]) - 4:
                raise ValueError('Register mask outside validated snapshot region')
            changed += sum(x != y for x, y in zip(left[index][offset:offset+4], right[index][offset:offset+4]))
            left[index][offset:offset+4] = b'\0' * 4
            right[index][offset:offset+4] = b'\0' * 4
            masked += 4
    return left, right, {'masked_bytes': masked, 'changed_subject_bytes': changed, 'active_banks': active}


def short_value(blob, side, name):
    symbol = side['symbols'].get(name)
    if symbol is None or symbol.size != 2:
        raise ValueError('Missing gameplay progression metadata: ' + name)
    index, offset = locate(side['regions'], symbol)
    return struct.unpack_from('<h', raw(blob, side['regions'], index), offset)[0]


def normalize_host_binding(data, side):
    """Diagnostic-only: verify this exact typed callback against runtime printf.

    Never infer references from numerical ranges. A changed callback, missing
    runtime witness, or incompatible type remains an error, not an exclusion.
    """
    symbol = side['symbols'].get('GPU_printf')
    if symbol is None:
        return None
    if symbol.size != 4 or not symbol.typed or tuple(symbol.pointers) != ((0, 4, 'function'),):
        raise ValueError('GPU_printf requires exact four-byte function-pointer metadata')
    values = [p.get('host_printf') for p in side['probes'].values()]
    if not values or any(type(v) is not int or not 0 < v <= 0xFFFFFFFF for v in values) or len(set(values)) != 1:
        raise ValueError('Missing consistent runtime printf binding; rebuild the diagnostic game and recollect controls')
    index, offset = locate(side['regions'], symbol)
    actual = struct.unpack_from('<I', data[index], offset)[0]
    if actual != values[0]:
        raise ValueError('GPU_printf differs from this process runtime printf binding')
    data[index][offset:offset+4] = b'\0' * 4
    return {'object': 'GPU_printf', 'reference': 'host-libc:printf', 'runtime_address': actual}


def compare_pair(base, other, fields, seed, *, verify_host_binding=True):
    if (base['sha256'] != other['sha256'] or base['banks'] != other['banks']
            or set(base['regions']) != set(other['regions'])
            or any(base['regions'][i] != other['regions'][i] for i in (0, 1, 2, 4))
            or base['regions'][3][1] != 4096 or other['regions'][3][1] != 4096):
        raise ValueError('Register liveness comparisons require the same executable and region layout')
    units = {b['unit'] for b in base['banks']}
    if set(base['probes']) != units or set(other['probes']) != units:
        raise ValueError('Missing register probe evidence; diagnostic mode was not actually executed')
    exercised, unexercised = [], []
    for unit in sorted(units):
        a, b = base['probes'][unit], other['probes'][unit]
        if (a['seed'] != 0 or a['poisoned'] != 0 or b['seed'] != seed
                or (a['entries'], a['outer']) != (b['entries'], b['outer'])
                or b['poisoned'] != (b['outer'] if seed else 0)):
            raise ValueError('Probe seed, execution path or perturbation count disagrees: %s; baseline=%s other=%s' % (unit, a, b))
        (exercised if a['outer'] else unexercised).append(unit)
    if not exercised:
        raise ValueError('No translated outer entry calls were exercised')
    results, combat, concluded = [], 0, False
    for field in fields:
        blobs = [(side['work'] / 'data' / ('state_%06d.bin' % field)).read_bytes() for side in (base, other)]
        a, b, witness = mask_subjects(*blobs, base['regions'], base['banks'])
        witness['host_bindings'] = ([normalize_host_binding(data, side)
                                    for data, side in zip((a, b), (base, other))]
                                   if verify_host_binding else 'unverified; raw bytes compared')
        differences = []
        for index in range(5):
            if a[index] == b[index]:
                continue
            first = next(i for i, (x, y) in enumerate(zip(a[index], b[index])) if x != y)
            count = sum(x != y for x, y in zip(a[index], b[index]))
            address = base['regions'][index][0] + first
            owners = [s.identity for s in base['symbols'].values() if s.size and s.address <= address < s.address + s.size]
            differences.append({'region': index, 'different_bytes': count,
                                'first_offset': first, 'first_address': address, 'possible_owners': owners})
        observations = [{'state': short_value(blob, side, 'gGameState'),
                         'winner': short_value(blob, side, 'gMatchWinnerSide')}
                        for blob, side in zip(blobs, (base, other))]
        if observations[0]['state'] == 2:
            combat += 1
        if combat and observations[0]['state'] in (17, 18, 19, 20) and observations[0]['winner'] in (0, 1):
            concluded = True
        results.append({'field': field, 'observations': observations, 'differences': differences, **witness})
    return {'equal_outside_subjects': not any(r['differences'] for r in results), 'fields': results,
            'exercised_units': exercised, 'unexercised_units': unexercised,
            'progression_observed': combat >= 3 and concluded, 'crossplay_verified': False}


def describe_pair(label, report):
    first = next((r for r in report['fields'] if r['differences']), None)
    if first:
        change = first['differences'][0]
        print('%s: first changed field %d, region %d, address %#x, owners %s' % (
            label, first['field'], change['region'], change['first_address'],
            ', '.join(change['possible_owners']) or '<unnamed>'), flush=True)
    else:
        print('%s: all %d snapshots match outside candidate register bytes, including VRAM' % (
            label, len(report['fields'])), flush=True)
    if not report['progression_observed']:
        print(label + ': insufficient combat/bout progression', flush=True)


def analyse(root, manifest, output=None):
    if set(manifest.get('clients', {})) == {'baseline', 'control'}:
        output = output or root
        sides = [load_side(root, role, manifest['clients'][role]) for role in ('baseline', 'control')]
        control = compare_pair(*sides, manifest['fields'], 0, verify_host_binding=False)
        report = {'status': 'incomplete', 'control': control, 'crossplay_verified': False,
                  'capture': str(root), 'missing_runs': ['perturbed'],
                  'analysis_sources': {name: sha256(ROOT / name) for name in ANALYSIS_SOURCES}}
        (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
        describe_pair('Recovered observe-only controls', control)
        print('INCOMPLETE: seeded perturbation has not run; diagnostics: ' + str(output), flush=True)
        return 1
    if set(manifest.get('clients', {})) != {'baseline', 'control', 'perturbed'}:
        raise ValueError('Capture is incomplete; inspect probe.json and retained role/game.log files')
    seed, fields = manifest.get('seed'), manifest.get('fields')
    if type(seed) is not int or not 0 < seed <= 0xFFFFFFFF:
        raise ValueError('Register experiment requires a nonzero uint32 perturbation seed')
    if (not isinstance(fields, list) or not fields
            or any(type(f) is not int or not 0 < f <= 1000000 for f in fields)
            or fields != sorted(set(fields))):
        raise ValueError('Require distinct ordered emulated field boundaries')
    output = output or root
    tools = {}
    for name in ANALYSIS_SOURCES:
        source, target = ROOT / name, output / 'sources' / name
        expected = sha256(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if sha256(target) != expected:
            raise ValueError('Probe analysis source changed while archiving')
        tools[name] = expected
    snapshots = {role: {str(f): sha256(root / role / 'data' / ('state_%06d.bin' % f)) for f in manifest['fields']}
                 for role in ('baseline', 'control', 'perturbed')}
    sides = {role: load_side(root, role, manifest['clients'][role])
             for role in ('baseline', 'control', 'perturbed')}
    control = compare_pair(sides['baseline'], sides['control'], manifest['fields'], 0)
    perturbed = compare_pair(sides['baseline'], sides['perturbed'], manifest['fields'], manifest['seed'])
    passed = all(r['equal_outside_subjects'] and r['progression_observed'] for r in (control, perturbed))
    result = {'status': 'sampled_pass' if passed else 'failed', 'control': control, 'perturbation': perturbed,
              'scope': 'sampled dormant-register liveness only', 'crossplay_verified': False,
              'analysis_sources': tools, 'snapshots': snapshots, 'capture': str(root)}
    if any(sha256(root / role / 'data' / ('state_%06d.bin' % int(field))) != digest
           for role, files in snapshots.items() for field, digest in files.items()):
        raise ValueError('Register probe snapshots changed during analysis')
    if any(sha256(output / 'sources' / name) != digest for name, digest in tools.items()):
        raise ValueError('Archived analysis source changed during comparison')
    (output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    for label, report in (('control', control), ('perturbation', perturbed)):
        describe_pair(label, report)
    print(('PASS (sampled only)' if passed else 'FAIL') + ': register liveness; diagnostics: ' + str(output), flush=True)
    print('Unexercised units:', ', '.join(perturbed['unexercised_units']) or 'none', flush=True)
    return 0 if passed else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--clients', type=Path, help='Two same-build offline clients, e.g. clients.linux.json')
    source.add_argument('--analyse-existing', type=Path)
    parser.add_argument('--seed', type=lambda v: int(v, 0), default=0xA5A55A5A)
    parser.add_argument('--fields', default=DEFAULT_FIELDS)
    parser.add_argument('--timeout', type=float, default=900)
    args = parser.parse_args(argv)
    root = None
    manifest = None
    try:
        if args.analyse_existing:
            root = args.analyse_existing.resolve()
            output = Path(tempfile.mkdtemp(prefix='analysis-', dir=root))
            return analyse(root, json.loads((root / 'probe.json').read_text()), output)
        fields = sorted(set(map(int, args.fields.split(','))))
        if not 0 < args.seed <= 0xFFFFFFFF or args.timeout <= 0 or not fields or not 0 < fields[0] <= fields[-1] <= 1000000:
            parser.error('Require a nonzero uint32 seed, positive timeout and bounded positive fields')
        records = json.loads(args.clients.read_text())
        if len(records) != 2:
            parser.error('Require exactly two same-build clients')
        clients = [Client(r['platform'], Path(r['game']), Path(r['disc']), r.get('runner', []), r.get('wine_prefix')) for r in records]
        for client in clients:
            client.validate()
            inv = load(client.game.with_suffix('.pdb') if client.platform == 'windows' else client.game)
            if any(not any(s.identity == bank + '::sRegisterProbeUnit' for s in inv.symbols) for bank in BANKS):
                raise ValueError('Rebuild diagnostic game first: register probe metadata is absent')
            if any(not any(s.identity == bank + '::sRegisterProbeBindingSchema' for s in inv.symbols) for bank in BANKS):
                raise ValueError('Rebuild diagnostic game first: runtime printf binding evidence is absent')
        if (clients[0].platform != clients[1].platform or sha256(clients[0].game) != sha256(clients[1].game)
                or sha256(clients[0].disc) != sha256(clients[1].disc)):
            parser.error('Liveness controls require the same platform, executable bytes and disc contents')
        parent = ROOT / 'build/crossplay'
        parent.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix='register-probe-', dir=parent))
        manifest = {'status': 'failed', 'fields': fields, 'seed': args.seed, 'clients': {}, 'crossplay_verified': False}
        manifest['input_script'] = ','.join(MENU_PRESSES + fight_presses(1900, max(fields) + 1))
        manifest['producer_source_sha256'] = {name: sha256(ROOT / name) for name in
                                            ('tools/mips2c.py', 'sdk/include/asm_register_probe.h')}
        (root / 'probe.json').write_text(json.dumps(manifest, indent=2) + '\n')
        print('Register probe diagnostics retained at:', root, flush=True)
        presses = manifest['input_script']
        for role, client, mode in (('baseline', clients[0], 'observe'), ('control', clients[1], 'observe'),
                                   ('perturbed', clients[1], hex(args.seed))):
            print('Collecting', role, flush=True)
            manifest['clients'][role] = collect(client, root / role, fields, presses, args.timeout,
                register_probe=mode, progress=lambda f, role=role: print(
                    '%s: snapshot field %d/%d' % (role, f, max(fields)), flush=True))
            (root / 'probe.json').write_text(json.dumps(manifest, indent=2) + '\n')
            if role == 'control':
                sides = [load_side(root, key, manifest['clients'][key]) for key in ('baseline', 'control')]
                control = compare_pair(*sides, fields, 0)
                (root / 'control.json').write_text(json.dumps(control, indent=2) + '\n')
                describe_pair('observe-only controls', control)
                if not control['equal_outside_subjects'] or not control['progression_observed']:
                    raise ValueError('Observe-only controls are unstable or do not complete a bout; inspect control.json')
        manifest['status'] = 'collected'
        (root / 'probe.json').write_text(json.dumps(manifest, indent=2) + '\n')
        return analyse(root, manifest)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        if root is not None and manifest is not None:
            manifest['error'] = str(error)
            manifest['status'] = 'failed'
            (root / 'probe.json').write_text(json.dumps(manifest, indent=2) + '\n')
        print('Register probe failed:', error, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
