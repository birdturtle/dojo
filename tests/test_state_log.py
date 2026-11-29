"""Bounded diagnostic parsing without game assets or large allocated logs."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('dojo_state_log_fixture', Path(__file__).resolve().parent.parent / 'tools/state_log.py')
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


class DiagnosticLogTests(unittest.TestCase):
    def test_sparse_gap_and_nul_are_record_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'game.log'
            with path.open('wb') as stream:
                stream.write(b'first\r\nfragment')
                stream.seek(32 * 1024 * 1024)
                stream.write(b'\0asm-register-probe: evidence\nlast')
            self.assertEqual(list(reader.diagnostic_lines(path)),
                             ['first', 'fragment', 'asm-register-probe: evidence', 'last'])

    def test_fallback_discards_oversized_records_without_joining_tokens(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'game.log'
            path.write_bytes(b'x' * 150000 + b'\nvalid\0next\r\n')
            with patch.object(reader.os, 'lseek', side_effect=OSError('unsupported')):
                self.assertEqual(list(reader.diagnostic_lines(path, limit=16)), ['valid', 'next'])

    def test_chunk_boundary_and_invalid_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'game.log'
            path.write_bytes(b'\0' * 65530 + b'complete record\n')
            self.assertEqual(list(reader.diagnostic_lines(path)), ['complete record'])
            with self.assertRaises(ValueError):
                list(reader.diagnostic_lines(path, limit=0))
