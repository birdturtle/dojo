"""Strict offline register-probe oracle; synthetic snapshots, no game assets."""
import copy
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
try:
    spec = importlib.util.spec_from_file_location('dojo_register_liveness_fixture', ROOT / 'tools/test_register_liveness.py')
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    from state_symbols import Symbol
finally:
    sys.path.pop(0)


def side(root, role, seed=0, poison=False, states=(2, 2, 2, 18)):
    work = root / role
    (work / 'data').mkdir(parents=True)
    regs = {0: (0x1000, 64), 1: (0x2000, len(probe.BANKS) * 140),
            2: (0x80000000, 32), 3: (0x1F801000, 4096), 4: (0x3000, 64)}
    symbols = {name: Symbol(name, address, size, 'data', typed=True) for name, address, size in (
        ('gGameState', 0x1000, 2), ('gMatchWinnerSide', 0x1002, 2), ('gameplay_value', 0x1004, 4))}
    banks, reports = [], {}
    for i, prefix in enumerate(probe.BANKS):
        unit = 'unit' + str(i)
        banks.append({'prefix': prefix, 'unit': unit, 'members': {
            'R': (1, i * 140), 'HI': (1, i * 140 + 128),
            'LO': (1, i * 140 + 132), 'sContextDepth': (1, i * 140 + 136)}})
        entries = 20 if i < 2 else 0
        reports[unit] = {'seed': seed, 'entries': entries, 'outer': entries,
                         'poisoned': entries if seed else 0}
    for field, state in zip((100, 200, 300, 400), states):
        data = [bytearray(size) for _, size in regs.values()]
        struct.pack_into('<hhI', data[0], 0, state, 0 if state == 18 else -1, 123)
        if poison:
            for bank in banks:
                for register in probe.POISONED_REGISTERS:
                    struct.pack_into('<I', data[1], bank['members']['R'][1] + register * 4, seed ^ register)
                struct.pack_into('<I', data[1], bank['members']['HI'][1], seed)
                struct.pack_into('<I', data[1], bank['members']['LO'][1], seed)
        (work / 'data' / ('state_%06d.bin' % field)).write_bytes(b''.join(data))
    return {'work': work, 'regions': regs, 'symbols': symbols, 'banks': banks,
            'probes': reports, 'sha256': 'a' * 64}


class ProbeOracleTests(unittest.TestCase):
    def test_host_callback_normalization_requires_exact_runtime_and_type_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            a = side(Path(temp), 'baseline')
            b = side(Path(temp), 'control')
            for current, address in ((a, 0xF7001234), (b, 0xF7101234)):
                current['symbols']['GPU_printf'] = Symbol('GPU_printf', 0x1008, 4, 'data',
                                                         typed=True, pointers=((0, 4, 'function'),))
                for report in current['probes'].values():
                    report['host_printf'] = address
                for path in (current['work'] / 'data').glob('*.bin'):
                    blob = bytearray(path.read_bytes())
                    struct.pack_into('<I', blob, 8, address)
                    path.write_bytes(blob)
            report = probe.compare_pair(a, b, [100, 200, 300, 400], 0)
            self.assertTrue(report['equal_outside_subjects'])
            self.assertEqual(report['fields'][0]['host_bindings'][0]['reference'], 'host-libc:printf')
            for defect in ('missing', 'inconsistent', 'wrong_target', 'numeric_type'):
                broken = copy.deepcopy(b)
                if defect == 'missing':
                    broken['probes']['unit0'].pop('host_printf')
                elif defect == 'inconsistent':
                    broken['probes']['unit0']['host_printf'] ^= 1
                elif defect == 'wrong_target':
                    for row in broken['probes'].values():
                        row['host_printf'] ^= 1
                else:
                    broken['symbols']['GPU_printf'].pointers = ()
                with self.subTest(defect=defect), self.assertRaises(ValueError):
                    probe.compare_pair(a, broken, [100], 0)
            # Ordinary numeric values that resemble callback addresses are still compared.
            path = b['work'] / 'data/state_000100.bin'
            blob = bytearray(path.read_bytes())
            struct.pack_into('<I', blob, 4, 0xF7001234)
            path.write_bytes(blob)
            self.assertFalse(probe.compare_pair(a, b, [100], 0)['equal_outside_subjects'])

    def test_only_quiescent_perturbed_bytes_are_masked_and_inputs_are_immutable(self):
        with tempfile.TemporaryDirectory() as temp:
            a = side(Path(temp), 'baseline')
            b = side(Path(temp), 'changed', 1234, True)
            paths = [s['work'] / 'data/state_000100.bin' for s in (a, b)]
            before = [p.read_bytes() for p in paths]
            left, right, evidence = probe.mask_subjects(*before, a['regions'], a['banks'])
            self.assertEqual(left, right)
            self.assertEqual(evidence['masked_bytes'], 3 * 124)
            self.assertGreater(evidence['changed_subject_bytes'], 0)
            self.assertEqual([p.read_bytes() for p in paths], before)
            for register in (0, 29, 31):
                changed = bytearray(before[1])
                changed[64 + register * 4] ^= 1
                left, right, _ = probe.mask_subjects(before[0], changed, a['regions'], a['banks'])
                self.assertNotEqual(left, right)

    def test_active_register_banks_are_never_masked(self):
        with tempfile.TemporaryDirectory() as temp:
            a = side(Path(temp), 'baseline')
            b = side(Path(temp), 'changed', 1234, True)
            data = [bytearray((s['work'] / 'data/state_000100.bin').read_bytes()) for s in (a, b)]
            for blob in data:
                struct.pack_into('<I', blob, 64 + 136, 1)
            left, right, evidence = probe.mask_subjects(*data, a['regions'], a['banks'])
            self.assertNotEqual(left, right)
            self.assertEqual(evidence['masked_bytes'], 2 * 124)
            self.assertEqual(evidence['active_banks'][0]['depths'], [1, 1])

    def test_gameplay_and_vram_changes_fail_even_with_matching_probe_counts(self):
        for region, offset in ((0, 4), (2, 3), (4, 0)):
            with self.subTest(region=region), tempfile.TemporaryDirectory() as temp:
                a = side(Path(temp), 'baseline')
                b = side(Path(temp), 'changed', 1234, True)
                path = b['work'] / 'data/state_000200.bin'
                blob = bytearray(path.read_bytes())
                index = sum(a['regions'][i][1] for i in range(region)) + offset
                blob[index] ^= 1
                path.write_bytes(blob)
                result = probe.compare_pair(a, b, [100, 200, 300, 400], 1234)
                self.assertFalse(result['equal_outside_subjects'])
                difference = result['fields'][1]['differences'][0]
                self.assertEqual(difference['region'], region)
                if region == 0:
                    self.assertIn('gameplay_value', difference['possible_owners'])

    def test_executed_probe_and_progression_evidence_are_required(self):
        with tempfile.TemporaryDirectory() as temp:
            a = side(Path(temp), 'baseline')
            b = side(Path(temp), 'changed', 1234, True)
            result = probe.compare_pair(a, b, [100, 200, 300, 400], 1234)
            self.assertTrue(result['equal_outside_subjects'])
            self.assertTrue(result['progression_observed'])
            self.assertEqual(result['unexercised_units'], ['unit2'])
            self.assertFalse(result['crossplay_verified'])
            for defect in ('missing', 'counts', 'seed'):
                broken = copy.deepcopy(b)
                if defect == 'missing': broken['probes'].pop('unit0')
                if defect == 'counts': broken['probes']['unit0']['poisoned'] = 0
                if defect == 'seed': broken['probes']['unit0']['seed'] = 0
                with self.assertRaises(ValueError):
                    probe.compare_pair(a, broken, [100, 200, 300, 400], 1234)
        with tempfile.TemporaryDirectory() as temp:
            a = side(Path(temp), 'baseline', states=(8, 8, 8, 8))
            b = side(Path(temp), 'changed', 1234, True, states=(8, 8, 8, 8))
            result = probe.compare_pair(a, b, [100, 200, 300, 400], 1234)
            self.assertFalse(result['progression_observed'])

    def test_only_mmio_alias_base_may_vary_and_its_bytes_remain_compared(self):
        with tempfile.TemporaryDirectory() as temp:
            a = side(Path(temp), 'baseline')
            b = side(Path(temp), 'control')
            b['regions'][3] = (0xF7000000, 4096)
            self.assertTrue(probe.compare_pair(a, b, [100, 200, 300, 400], 0)['equal_outside_subjects'])
            path = b['work'] / 'data/state_000100.bin'
            blob = bytearray(path.read_bytes())
            blob[sum(a['regions'][i][1] for i in range(3))] ^= 1
            path.write_bytes(blob)
            self.assertFalse(probe.compare_pair(a, b, [100], 0)['equal_outside_subjects'])
            for index in range(5):
                broken = copy.deepcopy(b)
                address, size = broken['regions'][index]
                broken['regions'][index] = (address + 4, size + (1 if index == 3 else 0))
                with self.subTest(region=index), self.assertRaises(ValueError):
                    probe.compare_pair(a, broken, [100], 0)

    def test_duplicate_or_invalid_runtime_evidence_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'game.log'
            row = 'asm-register-probe: unit=probe seed=00000001 entries=2 outer=1 poisoned=1\n'
            path.write_text(row)
            self.assertEqual(probe.probe_log(path)['probe']['outer'], 1)
            path.write_text(row * 2)
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                probe.probe_log(path)
            path.write_text(row.replace('outer=1', 'outer=3'))
            with self.assertRaisesRegex(ValueError, 'Invalid'):
                probe.probe_log(path)

    def test_missing_probe_build_is_rejected_before_any_game_is_started(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / 'clients.json'
            config.write_text(json.dumps([{'platform': 'linux', 'game': sys.executable,
                                          'disc': str(root / 'disc.bin')}] * 2))
            with patch.object(probe.Client, 'validate'), patch.object(probe, 'load', return_value=types.SimpleNamespace(symbols=[])), \
                    patch.object(probe, 'collect') as run:
                self.assertEqual(probe.main(['--clients', str(config)]), 2)
                run.assert_not_called()

    def test_old_probe_without_runtime_binding_report_is_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / 'clients.json'
            config.write_text(json.dumps([{'platform': 'linux', 'game': sys.executable,
                                          'disc': str(root / 'disc.bin')}] * 2))
            inventory = types.SimpleNamespace(symbols=[Symbol(bank + '::sRegisterProbeUnit', 0, 1, 'data')
                                                       for bank in probe.BANKS])
            with patch.object(probe.Client, 'validate'), patch.object(probe, 'load', return_value=inventory), \
                    patch.object(probe, 'collect') as run:
                self.assertEqual(probe.main(['--clients', str(config)]), 2)
                run.assert_not_called()

    def test_reanalysis_preserves_historical_results_and_archives_source_and_snapshot_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sides = {'baseline': side(root, 'baseline'), 'control': side(root, 'control'),
                     'perturbed': side(root, 'perturbed', 1234, True)}
            original = root / 'result.json'
            original.write_text('historical failure evidence')
            output = root / 'analysis-new'
            output.mkdir()
            manifest = {'clients': {k: {} for k in sides}, 'fields': [100, 200, 300, 400], 'seed': 1234}
            with patch.object(probe, 'load_side', side_effect=lambda root, role, record: sides[role]):
                self.assertEqual(probe.analyse(root, manifest, output), 0)
            self.assertEqual(original.read_text(), 'historical failure evidence')
            result = json.loads((output / 'result.json').read_text())
            self.assertEqual(result['status'], 'sampled_pass')
            self.assertFalse(result['crossplay_verified'])
            self.assertEqual(set(result['snapshots']), set(sides))
            for name, digest in result['analysis_sources'].items():
                self.assertEqual(probe.sha256(output / 'sources' / name), digest)

    def test_reanalysis_cannot_claim_progress_with_zero_seed_or_duplicate_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = {'clients': {key: {} for key in ('baseline', 'control', 'perturbed')},
                        'seed': 0, 'fields': [100, 200, 300, 400]}
            with self.assertRaisesRegex(ValueError, 'nonzero'):
                probe.analyse(root, manifest)
            manifest.update(seed=1, fields=[100, 100, 100, 400])
            with self.assertRaisesRegex(ValueError, 'distinct ordered'):
                probe.analyse(root, manifest)

    def test_incomplete_controls_can_be_reanalysed_without_claiming_a_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sides = {'baseline': side(root, 'baseline'), 'control': side(root, 'control')}
            output = root / 'analysis-new'
            output.mkdir()
            manifest = {'clients': {key: {} for key in sides}, 'fields': [100, 200, 300, 400]}
            with patch.object(probe, 'load_side', side_effect=lambda root, role, record: sides[role]):
                self.assertEqual(probe.analyse(root, manifest, output), 1)
            report = json.loads((output / 'result.json').read_text())
            self.assertEqual(report['status'], 'incomplete')
            self.assertEqual(report['missing_runs'], ['perturbed'])
            self.assertFalse(report['crossplay_verified'])

    def test_collection_timeout_retains_failed_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('tools/mips2c.py', 'sdk/include/asm_register_probe.h'):
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('asset-free producer fixture')
            disc = root / 'disc.bin'
            disc.write_bytes(b'non-game fixture')
            config = root / 'clients.json'
            config.write_text(json.dumps([{'platform': 'linux', 'game': sys.executable, 'disc': str(disc)}] * 2))
            inventory = types.SimpleNamespace(symbols=[Symbol(bank + '::' + name, 0, 1, 'data')
                for bank in probe.BANKS for name in ('sRegisterProbeUnit', 'sRegisterProbeBindingSchema')])
            with patch.object(probe, 'ROOT', root), patch.object(probe.Client, 'validate'), \
                    patch.object(probe, 'load', return_value=inventory), \
                    patch.object(probe, 'collect', side_effect=probe.subprocess.TimeoutExpired('fixture', 1)):
                self.assertEqual(probe.main(['--clients', str(config)]), 2)
            saved, = (root / 'build/crossplay').glob('register-probe-*/probe.json')
            result = json.loads(saved.read_text())
            self.assertEqual(result['status'], 'failed')
            self.assertIn('timed out', result['error'])


if __name__ == '__main__':
    unittest.main()
