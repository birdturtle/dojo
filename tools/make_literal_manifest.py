#!/usr/bin/env python3
"""Generate offline literal metadata from recorded diagnostic compiler commands.

No game is executed or rebuilt. The existing source stamp and compile database
must match the diagnostic anchors. Output is verified against both archived
executables, including every byte after embedded NULs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from diagnostic_state_anchors import parse_ast
from state_image import Image
from state_literals import LiteralReferences, literal_declarations
from state_symbols import load


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate(capture, build):
    capture, build = capture.resolve(), build.resolve()
    run = json.loads((capture / 'run.json').read_text())
    if not isinstance(run.get('clients'), list) or len(run['clients']) != 2:
        raise ValueError('Require exactly two archived client images')
    requested = set()
    for report in sorted(capture.glob('field-*.json')):
        for item in json.loads(report.read_text()).get('objects', []):
            if any(r.get('readonly_bytes_evidence') for r in item.get('unknown_typed_references', [])):
                requested.add(item['identity'])
    if not requested:
        raise ValueError('Capture has no retained literal candidates; collect --compare reports first')
    database = build / 'compile_commands.json'
    commands = json.loads(database.read_text())
    anchors, sources = [], []
    for path in sorted((build / 'diagnostic').rglob('*.anchors.json')):
        metadata = json.loads(path.read_text())
        if not any(name in requested or metadata['unit'] + '::' + name in requested for name in metadata['objects']):
            continue
        command = metadata['command']
        source = Path(command[-1])
        if digest(source) != metadata['source_sha256']:
            raise ValueError('Source changed since diagnostic anchors were generated: ' + str(source))
        wrapper = path.with_name(path.name.removesuffix('.anchors.json') + '.c').resolve()
        entry, = [e for e in commands if Path(e['file']).resolve() == wrapper]
        print('Reading literal initializers:', metadata['unit'], flush=True)
        result = subprocess.run(command, cwd=entry['directory'], capture_output=True,
                                encoding='utf-8', errors='replace', timeout=180)
        if digest(source) != metadata['source_sha256']:
            raise ValueError('Source changed during literal extraction: ' + str(source))
        tree = parse_ast(result, source, command[0])
        found = literal_declarations(tree, metadata['unit'], metadata['source_sha256'])
        anchors.extend(r for r in found if r['identity'] in requested)
        sources.append({'unit': metadata['unit'], 'source_sha256': digest(source), 'command': command,
                        'directory': entry['directory'], 'literal_records_sha256': hashlib.sha256(
                            json.dumps(found, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
                        'anchors_metadata_sha256': digest(path)})
    missing = sorted(requested - {r['identity'] for r in anchors})
    if missing:
        raise ValueError('Direct compiler literal initializers unavailable for: ' + ', '.join(missing))
    output = Path(tempfile.mkdtemp(prefix='literals-', dir=capture))
    files = []
    for index, client in enumerate(run['clients']):
        image = Path(client['image']).resolve()
        symbols = Path(client['symbol_file']).resolve()
        if not image.is_relative_to(capture) or not symbols.is_relative_to(capture):
            raise ValueError('Require archived image and symbols inside the capture')
        if digest(image) != client['sha256']:
            raise ValueError('Archived executable changed')
        if client.get('symbol_sha256') and digest(symbols) != client['symbol_sha256']:
            raise ValueError('Archived debug metadata changed')
        manifest = {'schema': 1, 'image_sha256': client['sha256'], 'anchors': anchors,
                    'sources': sources, 'compile_commands_sha256': digest(database),
                    'requested_owners': sorted(requested), 'production_metadata': False}
        inventory = load(symbols)
        if inventory.image_sha256 != client['sha256']:
            raise ValueError('Debug metadata is bound to a different executable')
        verified = LiteralReferences(manifest, Image(image), inventory.symbols)
        path = output / ('client-%d.json' % index)
        path.write_text(json.dumps(manifest, indent=2) + '\n')
        files.append({'file': path.name, 'sha256': digest(path), 'image_sha256': client['sha256']})
        print(client['platform'], ':', verified.anchor_count, 'validated initializers,',
              len(verified.components), 'distinct storage components', flush=True)
    (output / 'generation.json').write_text(json.dumps({'manifests': files, 'production_metadata': False}, indent=2) + '\n')
    print('Literal metadata:', output, flush=True)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, required=True)
    parser.add_argument('--build', type=Path, required=True)
    args = parser.parse_args()
    try:
        generate(args.capture.resolve(), args.build.resolve())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit('Literal metadata generation failed: ' + str(error))
