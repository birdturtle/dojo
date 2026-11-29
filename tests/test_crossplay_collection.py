"""Offline collector/build-helper tests using non-game fixtures only."""
import contextlib
import io
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tools' / filename)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    sys.path.insert(0, str(ROOT / 'tools'))
    try:
        spec.loader.exec_module(result)
    finally:
        sys.path.pop(0)
    return result


collector = load('dojo_offline_collector_fixture', 'simcheck_crossplay.py')
prepare = load('dojo_diagnostic_prepare_fixture', 'prepare_crossplay_builds.py')


class CollectionTests(unittest.TestCase):
    def test_summary_exposes_blockers_without_claiming_divergence_or_success(self):
        report = {'objects': [{'identity': 'graphics_links', 'different_bytes': 12,
                              'unknown_typed_references': [{}]}],
                  'only_a': ['missing'], 'only_b': [], 'warnings': ['unsupported union'],
                  'coverage_a': {'0': {'uncovered_bytes': 7}},
                  'coverage_b': {'0': {'uncovered_bytes': 9}},
                  'gameplay_observations': {'a': {'winner': 1}, 'b': {'winner': 1}},
                  'incomplete': True}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            collector.describe_comparison(500, report)
        text = output.getvalue()
        for evidence in ('1 compared, 1 differing', 'unmatched A/B: 1/0',
                         '7/9 uncovered bytes', '1 unresolved typed references',
                         'graphics_links (12 bytes)', '(agree)', 'BLOCKED'):
            self.assertIn(evidence, text)
        self.assertNotIn('PASS', text)
        self.assertNotIn('gameplay divergence detected', text)

    def test_comparison_exception_after_collection_cannot_report_success(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            disc = root / 'synthetic.bin'
            disc.write_bytes(b'non-game fixture')
            clients = root / 'clients.json'
            item = {'platform': 'linux', 'game': sys.executable, 'disc': str(disc)}
            clients.write_text(json.dumps([item, item]))
            output = root / 'capture'
            with patch.object(collector.Client, 'validate'), patch.object(collector, 'collect', return_value={}), \
                 patch.object(collector, 'compare_capture', side_effect=TimeoutError('fixture comparison timeout')):
                code = collector.main(['--clients', str(clients), '--output', str(output), '--compare', '--fields', '30'])
            result = json.loads((output / 'run.json').read_text())
            self.assertEqual(code, 2)
            self.assertEqual(result['status'], 'failed')
            self.assertIn('comparison timeout', result['error'])

    def test_existing_analysis_rejects_changed_image_before_invoking_tools(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / 'image'
            image.write_bytes(b'non-game fixture')
            record = {'image': str(image), 'symbol_file': str(image), 'sha256': '0' * 64}
            with patch.object(collector.subprocess, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'identity changed'):
                    collector.compare_capture(root, [record, record], [30], [], root)
                run.assert_not_called()

    def test_existing_analysis_never_launches_games_or_needs_a_disc(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / 'image'
            image.write_bytes(b'non-game fixture')
            record = {'image': str(image), 'symbol_file': str(image), 'sha256': collector.sha256(image)}
            for i in range(2):
                work = root / ('client-%d/data' % i)
                work.mkdir(parents=True)
                (work / 'state_000030.bin').write_bytes(b'synthetic snapshot')
            def compare(command, **kwargs):
                self.assertTrue(command[1].endswith('statediff.py'))
                Path(command[command.index('--json') + 1]).write_text('{"incomplete":true}')
                return collector.subprocess.CompletedProcess(command, 2, 'fixture incomplete', '')
            with patch.object(collector.subprocess, 'run', side_effect=compare), \
                 patch.object(collector.subprocess, 'Popen') as launch:
                result = collector.compare_capture(root, [record, record], [30], [], root)
                launch.assert_not_called()
            self.assertEqual(collector.comparison_exit(result), 2)
            self.assertFalse(json.loads((root / 'analysis.json').read_text())['crossplay_verified'])

    def test_literal_manifests_are_archived_and_bound_to_each_executable(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / 'image'
            image.write_bytes(b'non-game fixture')
            record = {'image': str(image), 'symbol_file': str(image), 'sha256': collector.sha256(image)}
            manifests = root / 'source-literals'
            manifests.mkdir()
            for index in range(2):
                work = root / ('client-%d/data' % index)
                work.mkdir(parents=True)
                (work / 'state_000030.bin').write_bytes(b'synthetic snapshot')
                (manifests / ('client-%d.json' % index)).write_text(json.dumps(
                    {'schema': 1, 'image_sha256': record['sha256'], 'anchors': []}))
            def compare(command, **kwargs):
                for label in ('a', 'b'):
                    path = Path(command[command.index('--' + label + '-literals') + 1])
                    self.assertEqual(path.parent, root / 'literals')
                Path(command[command.index('--json') + 1]).write_text('{"incomplete":true}')
                return collector.subprocess.CompletedProcess(command, 2, '', '')
            with patch.object(collector.subprocess, 'run', side_effect=compare):
                result = collector.compare_capture(root, [record, record], [30], [], root, manifests)
            self.assertEqual(collector.comparison_exit(result), 2)
            analysis = json.loads((root / 'analysis.json').read_text())
            self.assertEqual(len(analysis['literal_manifests']), 2)
            for item in analysis['literal_manifests']:
                self.assertEqual(collector.sha256(Path(item['file'])), item['sha256'])

    def test_literal_manifest_for_another_image_is_rejected_before_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / 'image'
            image.write_bytes(b'non-game fixture')
            record = {'image': str(image), 'symbol_file': str(image), 'sha256': collector.sha256(image)}
            manifests = root / 'source-literals'
            manifests.mkdir()
            (manifests / 'client-0.json').write_text('{"image_sha256":"wrong"}')
            with patch.object(collector.subprocess, 'run') as compare:
                with self.assertRaisesRegex(ValueError, 'executable identity'):
                    collector.compare_capture(root, [record, record], [30], [], root, manifests)
                compare.assert_not_called()

    def test_existing_simcheck_rejects_failed_comparison_with_empty_output(self):
        simcheck = sys.modules['simcheck']
        failed = prepare.subprocess.CompletedProcess([], 1, stdout='', stderr='fixture tool crash')
        with tempfile.TemporaryDirectory() as temp, patch.object(simcheck, 'WORK', temp), \
             patch.object(sys, 'argv', ['simcheck.py', '--fields', '1000']), \
             patch.object(simcheck, 'checkout_base', return_value=('unused', '0' * 40)), \
             patch.object(simcheck, 'build', return_value=('fixture.exe', 'fixture.pdb')), \
             patch.object(simcheck, 'play', return_value=({1000: 'fixture.bin'}, 'fixture.log')), \
             patch.object(simcheck.subprocess, 'run', return_value=failed):
            with self.assertRaisesRegex(SystemExit, 'incomplete/failed'):
                simcheck.main()

    def test_same_precomputed_inputs_without_online_or_random_tick_controls(self):
        fields = [1000, 2200, 6000]
        presses = ','.join(collector.MENU_PRESSES + collector.fight_presses(1900, 6001))
        a = collector.scripted_environment(Path('/a'), fields, presses)
        b = collector.scripted_environment(Path('/b'), fields, presses)
        self.assertEqual(a['DOJO_PRESS'], b['DOJO_PRESS'])
        self.assertEqual(a['DOJO_EXIT_FIELD'], '6001')
        self.assertEqual(a['DOJO_DUMP_STATE'], '1000,2200,6000')
        for key in ('DOJO_ONLINE', 'DOJO_NET', 'DOJO_PRESS_TICKS', 'DOJO_REPLAY'):
            self.assertNotIn(key, a)
        self.assertEqual(a['DOJO_SERVER'], '127.0.0.1:9')

    def fixture(self, root, missing=False):
        script = root / 'synthetic.bin'
        script.write_text('import os\nfrom pathlib import Path\n'
            'assert "DOJO_ONLINE" not in os.environ\n'
            'assert "offline = 1" in Path(os.environ["DOJO_CONFIG_FILE"]).read_text()\n'
            'fields=os.environ["DOJO_DUMP_STATE"].split(",")\n'
            + ('fields=fields[:-1]\n' if missing else '')
            + 'for field in fields: Path("state_%06d.bin" % int(field)).write_bytes(b"fixture")\n')
        return collector.Client('linux', Path(sys.executable), script)

    @unittest.skipIf(os.name == 'nt', 'Local POSIX x86_64 fixture process')
    def test_collector_uses_private_profiles_and_retains_requested_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            work = root / 'isolated'
            result = collector.collect(self.fixture(root), work, [30, 60], '1:x', 10)
            self.assertTrue((work / 'data/state_000060.bin').is_file())
            self.assertTrue((work / 'client.json').is_file())
            self.assertEqual(result['environment']['DOJO_CONFIG_FILE'], str(work / 'config/dojo.ini'))
            self.assertTrue(Path(result['image']).is_file())
            self.assertEqual(collector.sha256(result['image']), result['sha256'])
            self.assertEqual(result['symbol_file'], result['image'])

    @unittest.skipIf(os.name == 'nt', 'Local POSIX x86_64 fixture process')
    def test_register_probe_is_an_explicit_per_run_override(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = self.fixture(root)
            script = client.disc.read_text().replace('assert "DOJO_ONLINE" not in os.environ',
                'assert "DOJO_ONLINE" not in os.environ\n'
                'assert os.environ["DOJO_ASM_REGISTER_PROBE"] == "observe"\n'
                'assert os.environ["DOJO_SERVER"] == "127.0.0.1:9"')
            client.disc.write_text(script)
            seen = []
            with patch.dict(os.environ, {'DOJO_ASM_REGISTER_PROBE': 'bad inherited seed'}):
                record = collector.collect(client, root / 'profile', [30], '1:x', 10,
                                           register_probe='observe', progress=seen.append)
            self.assertEqual(record['environment']['DOJO_ASM_REGISTER_PROBE'], 'observe')
            self.assertEqual(seen, [30])

    @unittest.skipIf(os.name == 'nt', 'Local POSIX x86_64 fixture process')
    def test_missing_field_is_failure_and_prior_diagnostics_survive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            work = root / 'isolated'
            with self.assertRaisesRegex(RuntimeError, 'field 60'):
                collector.collect(self.fixture(root, missing=True), work, [30, 60], '1:x', 10)
            self.assertTrue((work / 'data/state_000030.bin').is_file())
            self.assertTrue((work / 'game.log').is_file())

    def test_windows_sdk_uses_authoritative_checksums(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def download(url, target, expected):
                Path(target).write_bytes(b'synthetic SDK archive')
            def extract(archive, target, top):
                Path(target).mkdir(parents=True, exist_ok=True)
            with patch.object(prepare, 'download', side_effect=download) as calls, \
                 patch.object(prepare, 'extract', side_effect=extract), \
                 patch.object(prepare, 'trim_llvm_mingw'), patch.object(prepare, 'remove_unused'):
                prepare.windows_sdk(root)
            self.assertEqual([(c.args[0], c.args[2]) for c in calls.call_args_list],
                             [(p[1], p[2]) for p in prepare.PACKAGES])
            self.assertEqual((root / 'TOOLCHAIN_VERSION').read_text().strip(), prepare.TOOLCHAIN_VERSION)

    def test_preparation_reads_original_disc_and_decomp_in_place(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            build = root / 'build'
            build.mkdir()
            (build / 'CMakeCache.txt').write_text('DOJO_DECOMP_DIR:PATH=' + str(root / 'decomp') + '\n')
            config = root / 'clients.json'
            config.write_text(json.dumps([{'game': str(build / 'dojo'), 'disc': str(root / 'original.bin')}]))
            args = prepare.argparse.Namespace(disc=None, decomp=None, from_clients=config)
            disc, decomp = prepare.inputs(args)
            self.assertEqual(disc, root / 'original.bin')
            self.assertEqual(decomp, root / 'decomp')


if __name__ == '__main__':
    unittest.main()
