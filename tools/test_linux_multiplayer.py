#!/usr/bin/env python3
"""Compatibility entry point for the private multiplayer evidence collector.

Existing --game/--disc commands now require settled hashes, combat and a bout outcome;
rebuild from feature/crossplay to include the opt-in checkpoint diagnostics. Logs and
state dumps are retained under build/crossplay even on failure.
"""
import sys
from test_crossplay import main


if __name__ == '__main__':
    args = ['--linux-game' if arg == '--game' else arg for arg in sys.argv[1:]]
    sys.exit(main(args))
