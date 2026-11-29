"""Bounded diagnostic records, including sparse/NUL-padded redirected game logs.

NUL is a record boundary, never removed from inside a record to join tokens.
Sparse holes are skipped where supported; fallback reads remain bounded.
"""
import errno
import os
from pathlib import Path
import re


def diagnostic_lines(path, limit=16384):
    if limit <= 0:
        raise ValueError('Diagnostic record limit must be positive')
    with Path(path).open('rb', buffering=0) as stream:
        size = os.fstat(stream.fileno()).st_size
        spans = None
        if hasattr(os, 'SEEK_DATA') and hasattr(os, 'SEEK_HOLE'):
            try:
                spans, cursor = [], 0
                while cursor < size:
                    try:
                        start = os.lseek(stream.fileno(), cursor, os.SEEK_DATA)
                    except OSError as error:
                        if error.errno == errno.ENXIO:
                            break
                        raise
                    end = min(size, os.lseek(stream.fileno(), start, os.SEEK_HOLE))
                    if end <= start:
                        raise OSError(errno.EINVAL, 'Invalid sparse file extent')
                    spans.append((start, end))
                    cursor = end
            except OSError:
                spans = None
        if spans is None:
            spans = [(0, size)]
        pending, discarded, previous = b'', False, 0
        for start, end in spans:
            if start > previous:  # A sparse hole consists of NUL boundaries.
                if pending and not discarded:
                    yield pending.decode('utf-8', errors='replace').rstrip('\r')
                pending, discarded = b'', False
            stream.seek(start)
            cursor = start
            while cursor < end:
                chunk = stream.read(min(65536, end - cursor))
                if not chunk:
                    raise ValueError('Diagnostic log changed or was truncated during reading')
                cursor += len(chunk)
                position = 0
                for separator in re.finditer(rb'[\x00\n]+', chunk):
                    fragment = chunk[position:separator.start()]
                    if not discarded and len(pending) + len(fragment) <= limit:
                        value = pending + fragment
                        if value:
                            yield value.decode('utf-8', errors='replace').rstrip('\r')
                    pending, discarded = b'', False
                    position = separator.end()
                fragment = chunk[position:]
                if not discarded:
                    if len(pending) + len(fragment) <= limit:
                        pending += fragment
                    else:
                        pending, discarded = b'', True
            previous = end
        if pending and not discarded:
            yield pending.decode('utf-8', errors='replace').rstrip('\r')
