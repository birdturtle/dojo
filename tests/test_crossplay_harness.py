"""Evidence/containment tests; fixtures do not run or contain the game."""
import importlib.util
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('dojo_crossplay_harness', ROOT / 'tools/test_crossplay.py')
harness = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = harness
SPEC.loader.exec_module(harness)


def log(peer='peer', *, bad_hash=False, combat=True, winner=0, rollback=1, field_offset=0):
    lines = ['online: match 42 against %s, direct, 2 ticks a frame, rules 0' % peer]
    for i, field in enumerate(range(30, 630, 30)):
        value = 123 + (1 if bad_hash and field == 300 else 0)
        state = 2 if combat and i < 18 else 17
        lines += ['netplay: settled field %d hash %016x' % (field + field_offset, value),
                  'netplay: checkpoint field %d state %d winner %d rollbacks %d rolled %d' % (
                      field + field_offset, state, -1 if i < 18 else winner, rollback, rollback * 2)]
    return '\n'.join(lines)


class EvidenceTests(unittest.TestCase):
    def assess(self, a, b, **kwargs):
        return harness.assess([a, b], min_fields=600, **kwargs)

    def test_matching_settled_hashes_combat_outcome_and_rollback(self):
        result = self.assess(log(), log(), require_rollback=True)
        self.assertEqual(result['last_shared_field'], 600)
        self.assertEqual(result['shared_hashes'], 20)
        self.assertEqual(result['combat_samples'], 18)
        self.assertFalse(result['crossplay_verified'])

    def test_no_hashes_cannot_pass(self):
        self.assertIsNone(self.assess('online: match 42 against peer, direct, 2 ticks a frame, rules 0', log()))

    def test_idle_selection_cannot_pass(self):
        self.assertIsNone(self.assess(log(combat=False), log(combat=False)))

    def test_nonmatching_field_boundaries_cannot_pass(self):
        self.assertIsNone(self.assess(log(), log(field_offset=1)))

    def test_actual_hash_mismatch_is_fatal(self):
        with self.assertRaisesRegex(harness.EvidenceError, 'field 300'):
            self.assess(log(), log(bad_hash=True))

    def test_gameplay_and_outcome_disagreement_is_fatal(self):
        with self.assertRaisesRegex(harness.EvidenceError, 'outcome'):
            self.assess(log(), log(winner=1))

    def test_explicit_desync_and_conflicting_field_hash_are_fatal(self):
        for suffix in ('\nnetplay: DESYNC at field 300', '\nnetplay: settled field 300 hash 0000000000000000'):
            with self.subTest(suffix=suffix), self.assertRaises(harness.EvidenceError):
                self.assess(log() + suffix, log())

    def test_wrong_match_and_mixed_sessions_are_fatal(self):
        for other in (log().replace('match 42', 'match 43'), log() + '\n' + log().replace('match 42', 'match 43')):
            with self.subTest(other=other[:60]), self.assertRaises(harness.EvidenceError):
                self.assess(log(), other)

    def test_fault_test_requires_real_rollback(self):
        self.assertIsNone(self.assess(log(rollback=0), log(rollback=0), require_rollback=True))

    def test_missing_checkpoint_does_not_pass(self):
        text = '\n'.join(line for line in log().splitlines() if 'checkpoint' not in line)
        self.assertIsNone(self.assess(text, text))

    def test_relay_must_be_observed(self):
        with self.assertRaisesRegex(harness.EvidenceError, 'direct'):
            self.assess(log(), log(), relay=True)
        self.assertIsNotNone(self.assess(log().replace('direct', 'relayed'), log().replace('direct', 'relayed'), relay=True))

    def test_no_completed_bout_cannot_pass(self):
        self.assertIsNone(self.assess(log(winner=-1), log(winner=-1)))


class IsolationTests(unittest.TestCase):
    def test_missing_prepared_configuration_explains_next_step_before_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr), patch.object(harness, 'check') as check:
                with self.assertRaises(SystemExit) as error:
                    harness.main(['--clients', str(Path(temp) / 'clients.windows.json')])
            self.assertEqual(error.exception.code, 2)
            self.assertIn('prepare_crossplay_builds.py', stderr.getvalue())
            self.assertIn('Ready', stderr.getvalue())
            self.assertNotIn('Traceback', stderr.getvalue())
            check.assert_not_called()

    def test_inherited_session_flags_cannot_redirect_clients(self):
        with patch.dict(os.environ, {'DOJO_SERVER': 'production.invalid:7777', 'DOJO_NET': 'join:production:7777',
                                    'DOJO_REPLAY': 'private', 'DOJO_DUMP_STATE': '1', 'LD_LIBRARY_PATH': 'x64'}):
            env = harness.environment(Path('/isolated'), 'fixture', '127.0.0.1:1234')
        self.assertEqual(env['DOJO_SERVER'], '127.0.0.1:1234')
        for key in ('DOJO_NET', 'DOJO_REPLAY', 'DOJO_DUMP_STATE', 'LD_LIBRARY_PATH'):
            self.assertNotIn(key, env)
        self.assertEqual(env['DOJO_KEEP_SETTINGS'], '1')
        self.assertIn(':x', env['DOJO_PRESS'])

    def test_failed_run_retains_diagnostics_and_never_reports_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game, disc = root / 'fixture', root / 'synthetic.bin'
            header = bytearray(64)
            header[:6] = b'\x7fELF\x01\x01'
            header[18:20] = b'\x03\x00'
            game.write_bytes(header)
            disc.write_bytes(b'Synthetic test input, not game assets')
            output = root / 'retained'
            with patch.object(harness, 'check', new=AsyncMock(side_effect=TimeoutError('fixture timeout'))):
                code = harness.main(['--linux-game', str(game), '--disc', str(disc), '--output', str(output)])
            self.assertEqual(code, 1)
            self.assertTrue(output.is_dir())
            result = json.loads((output / 'result.json').read_text())
            self.assertEqual(result['status'], 'failed')
            self.assertIn('timeout', result['error'])

    def test_independent_clients_reject_wrong_architecture(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game, disc = root / 'not-i686', root / 'synthetic.bin'
            game.write_bytes(b'\x7fELF\x02' + bytes(60))
            disc.write_bytes(b'fixture')
            with self.assertRaisesRegex(ValueError, 'i686'):
                harness.Client('linux', game, disc).validate()

    @unittest.skipIf(os.name == 'nt', 'POSIX process group check')
    def test_cleanup_stops_only_its_owned_process(self):
        owned = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'], start_new_session=True)
        unrelated = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'], start_new_session=True)
        try:
            harness.stop([owned], 'nonmatching-fixture-id')
            self.assertIsNotNone(owned.poll())
            self.assertIsNone(unrelated.poll())
        finally:
            for process in (owned, unrelated):
                if process.poll() is None:
                    process.kill()
                process.wait()

    @unittest.skipUnless(Path('/proc').is_dir() and os.name != 'nt', 'procfs process identity check')
    def test_cleanup_reaches_tagged_detached_child(self):
        identity = 'crossplay-detached-fixture'
        env = dict(os.environ, DOJO_CROSSPLAY_RUN=identity)
        owned = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'],
                                 env=env, start_new_session=True)
        try:
            harness.stop([], identity)
            owned.wait(timeout=5)
        finally:
            if owned.poll() is None:
                owned.kill()
            owned.wait()

    def test_private_server_registers_distinct_fixture_clients_without_socket(self):
        spec = importlib.util.spec_from_file_location('crossplay_server_fixture', ROOT / 'server/matchmaker.py')
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)

        class Transport:
            sent = []
            def sendto(self, packet, address):
                self.sent.append((packet, address))

        matchmaker, transport = server.Matchmaker(), Transport()
        matchmaker.connection_made(transport)
        for i in range(2):
            address = ('127.0.0.1', 10000 + i)
            matchmaker.datagram_received(('BBMM HELLO 1 fixture-disc player%d' % i).encode(), address)
            matchmaker.datagram_received(b'BBMM QUICK', address)
        self.assertEqual({c.name for c in matchmaker.clients.values()}, {'player0', 'player1'})
        self.assertEqual(len(matchmaker.matches), 1)
        self.assertEqual(sum(packet.startswith(b'BBMM MATCH ') for packet, _ in transport.sent), 2)


if __name__ == '__main__':
    unittest.main()
