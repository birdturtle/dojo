"""Source-derived literal anchors for offline state comparison, not release metadata.

Only direct narrow string-literal initializers are accepted. Full compiler-sized
byte sequences include embedded NULs. Identities describe initializer ownership
and storage aliasing, rather than equating arbitrary objects with equal text.
"""
import bisect
import codecs
import hashlib
import json
import re
import struct


def literal_declarations(tree, unit, source_sha256):
    records = []
    for declaration in tree.get('inner', []):
        if declaration.get('kind') != 'VarDecl' or 'init' not in declaration:
            continue
        name = declaration.get('name')
        if not name or declaration.get('tls'):
            continue
        kind = declaration.get('type', {})
        spelling = kind.get('desugaredQualType', kind.get('qualType', ''))
        # Restrict this first schema to scalar pointers and arrays of pointers.
        # Struct/union members, pointer arithmetic, casts and wide strings remain
        # unimplemented instead of being inferred from their stored addresses.
        shape = re.fullmatch(r'(?:const )?char\s*\*(?:\s*const)?\s*((?:\[\d+\])*)', spelling)
        if not shape:
            continue
        dimensions = list(map(int, re.findall(r'\[(\d+)\]', shape[1])))
        object_size = 4
        for length in dimensions:
            if length <= 0 or object_size * length > 4000000:
                raise ValueError('Unsupported literal pointer array size: ' + name)
            object_size *= length
        identity = unit + '::' + name if declaration.get('storageClass') == 'static' else name
        initializers = [n for n in declaration.get('inner', []) if not n.get('kind', '').endswith('Attr')]
        if len(initializers) != 1:
            continue

        def visit(node, indices=()):
            if len(indices) < len(dimensions):
                if node.get('kind') != 'InitListExpr' or 'array_filler' in node:
                    return
                children = node.get('inner', [])
                if len(children) > dimensions[len(indices)]:
                    raise ValueError('Literal initializer exceeds array dimensions')
                for i, child in enumerate(children):
                    visit(child, (*indices, i))
                return
            while (node.get('kind') == 'ImplicitCastExpr'
                   and node.get('castKind') in ('NoOp', 'ArrayToPointerDecay')
                   and len(node.get('inner', [])) == 1):
                node = node['inner'][0]
            if node.get('kind') != 'StringLiteral':
                return
            size = re.fullmatch(r'(?:const )?char\[(\d+)\]', node.get('type', {}).get('qualType', ''))
            value = node.get('value', '')
            if not size or not value.startswith('"') or not value.endswith('"'):
                return
            contents = codecs.escape_decode(value[1:-1].encode('utf-8'))[0] + b'\0'
            if len(contents) != int(size[1]):
                raise ValueError('Compiler literal byte count disagrees with its type: ' + identity)
            linear = 0
            for index, length in zip(indices, dimensions):
                linear = linear * length + index
            records.append({'identity': identity, 'path': ''.join('[%d]' % i for i in indices) or '<root>',
                'offset': linear * 4, 'object_size': object_size, 'literal_hex': contents.hex(),
                'source_unit': unit, 'source_sha256': source_sha256})

        visit(initializers[0])
    return records


class LiteralReferences:
    def __init__(self, manifest, image, symbols):
        if (not isinstance(manifest, dict) or manifest.get('schema') != 1
                or manifest.get('image_sha256') != hashlib.sha256(image.data).hexdigest()):
            raise ValueError('Literal metadata does not match this executable/schema')
        if not isinstance(manifest.get('anchors'), list):
            raise ValueError('Literal metadata is missing initializer anchors')
        by_identity = {s.identity: s for s in symbols if s.kind == 'data' and s.stable}
        anchors, owners = [], set()
        for record in manifest['anchors']:
            required = {'identity', 'offset', 'path', 'object_size', 'literal_hex', 'source_unit', 'source_sha256'}
            if not isinstance(record, dict) or not required <= record.keys():
                raise ValueError('Incomplete literal initializer descriptor')
            if (not isinstance(record['identity'], str) or not isinstance(record['path'], str)
                    or not record['identity'] or not record['path']
                    or not isinstance(record['literal_hex'], str) or len(record['literal_hex']) > 131072):
                raise ValueError('Invalid literal initializer identity or byte extent')
            if (not isinstance(record['source_sha256'], str)
                    or not re.fullmatch(r'[a-f0-9]{64}', record['source_sha256'])
                    or not isinstance(record['source_unit'], str) or not record['source_unit']):
                raise ValueError('Literal initializer is missing source identity')
            identity, offset, path = record['identity'], record['offset'], record['path']
            owner = (identity, path)
            if owner in owners:
                raise ValueError('Duplicate literal initializer identity')
            owners.add(owner)
            symbol = by_identity.get(identity)
            if (symbol is None or symbol.size != record['object_size'] or not isinstance(offset, int)
                    or not 0 <= offset <= symbol.size - 4 or (offset, 4, 'data') not in symbol.pointers):
                raise ValueError('Literal initializer has no matching exact typed slot: ' + identity)
            encoded = image.bytes_at(symbol.address + offset, 4)
            if encoded is None:
                raise ValueError('Literal initializer slot is absent from executable: ' + identity)
            address = struct.unpack('<I', encoded)[0]
            contents = bytes.fromhex(record['literal_hex'])
            if (not contents or len(contents) > 65536 or not contents.endswith(b'\0')
                    or image.readonly_bytes(address, len(contents)) != contents):
                raise ValueError('Full source literal differs from read-only executable storage: ' + identity + path)
            anchors.append((address, address + len(contents), owner, hashlib.sha256(contents).hexdigest()))
        # Connected overlapping ranges capture duplicate and suffix pooling.
        # Different pooling graphs get different identities and remain differences.
        self.components, current = [], []
        end = 0
        for anchor in sorted(anchors):
            if current and anchor[0] >= end:
                self.add_component(current, end)
                current = []
            current.append(anchor)
            end = max(end if len(current) > 1 else 0, anchor[1])
        if current:
            self.add_component(current, end)
        self.starts = [c[0] for c in self.components]
        self.anchor_count = len(anchors)

    def add_component(self, anchors, end):
        base = anchors[0][0]
        ownership = sorted((owner, start - base, stop - start, digest)
                           for start, stop, owner, digest in anchors)
        encoded = json.dumps(ownership, separators=(',', ':'), ensure_ascii=True).encode('ascii')
        identity = hashlib.sha256(b'dojo-literal-anchors-v1\0' + encoded).hexdigest()
        self.components.append((base, end, identity))

    def name(self, address):
        index = bisect.bisect_right(self.starts, address) - 1
        if index >= 0:
            base, end, identity = self.components[index]
            if address < end:
                return ('literal', identity, address - base)
        return None
