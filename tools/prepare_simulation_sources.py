#!/usr/bin/env python3
"""Apply narrow, checked port fixes to generated copies of the pinned decomp source.

The original checkout and pin are never modified. A changed upstream source must
be reviewed explicitly instead of accepting a fuzzy patch or changing compiler flags.
"""
import argparse
import hashlib
import os
from pathlib import Path
import tempfile

PAD_SOURCE_SHA256 = 'fea9b376540aa209ca22577158fc553d0d6ebdd634a293bc8e0feffba1ea5d2c'
PAD_BEFORE = 'void PollControllers(void)\n{\n    PadInputFrame input;'
PAD_AFTER = 'void PollControllers(void)\n{\n    PadInputFrame input = {0};'


def controller_source(source):
    source = source.replace('\r\n', '\n')
    if hashlib.sha256(source.encode('utf-8')).hexdigest() != PAD_SOURCE_SHA256 or source.count(PAD_BEFORE) != 1:
        raise ValueError('Unexpected pinned src/pad.c; review the digital-pad initialization fix before building')
    return source.replace(PAD_BEFORE, PAD_AFTER, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    patched = controller_source(args.source.read_text(encoding='utf-8'))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.is_file() and args.output.read_text(encoding='utf-8') == patched:
        return
    descriptor, temporary = tempfile.mkstemp(prefix='.pad-', dir=args.output.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(patched)
        os.replace(temporary, args.output)
    finally:
        Path(temporary).unlink(missing_ok=True)


if __name__ == '__main__':
    main()
