"""Offline exact-size ELF/DWARF and PE/PDB symbol inventory for state diagnostics.

This is not production canonicalization metadata. Unsupported types/locations are
reported, not guessed from neighboring addresses. LLVM tools run only offline.
"""
from dataclasses import dataclass, field
from functools import cache
import codecs
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


def command(tool, *args):
    executable = os.environ.get(tool.upper().replace('-', '_')) or shutil.which(tool)
    if not executable:
        raise ValueError('Install LLVM tools or set ' + tool.upper().replace('-', '_'))
    return subprocess.check_output([executable, *map(str, args)], text=True, errors='replace', timeout=180)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def unit_name(path, roots=()):
    path = path.replace('\\', '/')
    for name, root in sorted(roots, key=lambda pair: -len(pair[1])):
        root = root.replace('\\', '/').rstrip('/')
        if path.startswith(root + '/'):
            return name + '/' + path[len(root) + 1:]
    for marker in ('dojo/', 'decomp/', 'build/generated/'):
        position = path.find(marker)
        if position >= 0:
            return path[position:]
    # Keep full unrecognized paths. A collision-free diagnostic is preferable to
    # inventing equivalence between two files that share a basename.
    return path


@dataclass
class Symbol:
    identity: str
    address: int
    size: int | None
    kind: str
    unit: str = ''
    pointers: tuple = ()     # (byte offset, width, target kind); known typed slots only
    typed: bool = False
    stable: bool = True
    unions: tuple = ()       # Offline observations only; no active-member inference
    gpu_links: tuple = ()    # Explicit reviewed packet/ordering-table fields


@dataclass
class Inventory:
    image_sha256: str
    symbols: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    image_path: str | None = None

    def checked(self):
        identities = {}
        for symbol in self.symbols:
            previous = identities.get(symbol.identity)
            if previous and previous.address != symbol.address:
                raise ValueError('Ambiguous symbol identity: ' + symbol.identity)
            identities[symbol.identity] = symbol
        self.symbols = list(identities.values())
        return self


def number(value):
    match = re.search(r'0x[0-9a-fA-F]+|\b\d+\b', value or '')
    return int(match[0], 0) if match else None


def quoted(value):
    match = re.search(r'"(?:[^"\\]|\\.)*"', value or '')
    # LLVM uses C octal UTF-8 escapes for non-ASCII paths, not JSON escapes.
    return codecs.escape_decode(match[0][1:-1].encode('utf-8'))[0].decode('utf-8') if match else ''


def dwarf_nodes(text):
    nodes, parents, current = {}, [], None
    for line in text.splitlines():
        match = re.match(r'^(0x[0-9a-f]+):(\s+)(DW_TAG_\w+|NULL)', line)
        if match:
            depth = (len(match[2]) - 1) // 2
            parents = parents[:depth]
            if match[3] == 'NULL':
                current = None
                continue
            current = {'tag': match[3][7:], 'attrs': {}, 'children': [], 'parent': parents[-1] if parents else None}
            index = int(match[1], 16)
            nodes[index] = current
            if parents:
                nodes[parents[-1]]['children'].append(index)
            parents.append(index)
        elif current is not None:
            match = re.match(r'\s+DW_AT_(\w+)\s+\((.*)\)', line)
            if match:
                current['attrs'][match[1]] = match[2]
    return nodes


def dwarf_layout(nodes, index, seen=()):
    """Return exact type size, proven pointer slots, and whether type coverage is complete."""
    if index not in nodes or index in seen:
        return None, (), False
    node = nodes[index]
    attrs, tag = node['attrs'], node['tag']
    seen = (*seen, index)
    size = number(attrs.get('byte_size'))
    if tag in ('typedef', 'const_type', 'volatile_type', 'restrict_type'):
        return dwarf_layout(nodes, number(attrs.get('type')), seen)
    if tag == 'pointer_type':
        target = nodes.get(number(attrs.get('type')), {})
        return size or 4, ((0, size or 4, 'function' if target.get('tag') == 'subroutine_type' else 'data'),), True
    if tag in ('base_type', 'enumeration_type'):
        return size, (), size is not None
    if tag in ('structure_type', 'union_type'):
        pointers, complete = [], size is not None
        for child in node['children']:
            member = nodes[child]
            if member['tag'] != 'member':
                continue
            fields = member['attrs']
            offset = number(fields.get('data_member_location'))
            if tag == 'union_type' and offset is None:
                offset = 0  # DWARF union members share the union's address.
            member_size, member_pointers, covered = dwarf_layout(nodes, number(fields.get('type')), seen)
            if 'bit_size' in fields:
                bits = number(fields.get('bit_size'))
                start = number(fields.get('data_bit_offset'))
                if start is None:
                    # DWARF <=4 describes a high-end offset within the carrier.
                    high = number(fields.get('bit_offset'))
                    if None not in (offset, member_size, high, bits):
                        start = offset * 8 + member_size * 8 - high - bits
                valid = (covered and not member_pointers and member_size is not None
                         and size is not None and bits is not None and start is not None
                         and 0 <= bits <= member_size * 8 and 0 <= start <= size * 8 - bits)
                complete &= valid
                # Numeric bitfields stay raw bytes, including unused/padding bits.
                continue
            if offset is None or member_size is None or size is None or not 0 <= offset <= size - member_size:
                complete = False
                continue
            complete &= covered
            if tag == 'union_type':
                # Without an active-member discriminator a pointer union cannot
                # be interpreted safely. Numeric-only unions can stay raw bytes.
                complete &= not member_pointers
            else:
                pointers.extend((offset + slot, width, kind) for slot, width, kind in member_pointers)
        return size, tuple(pointers), complete
    if tag == 'array_type':
        element_size, pointers, complete = dwarf_layout(nodes, number(attrs.get('type')), seen)
        count = 1
        dimensions = [nodes[c] for c in node['children'] if nodes[c]['tag'] == 'subrange_type']
        if not dimensions or not element_size:
            return size, (), False
        for dimension in dimensions:
            values = dimension['attrs']
            length = number(values.get('count'))
            if length is None:
                upper = number(values.get('upper_bound'))
                lower = number(values.get('lower_bound')) or 0
                if upper is None:
                    return size, (), False
                length = upper - lower + 1
            count *= length
        if count < 0 or count > 10000000:
            return size, (), False
        if not pointers:
            return element_size * count, (), complete
        return element_size * count, tuple((i * element_size + slot, width, kind)
            for i in range(count) for slot, width, kind in pointers), complete
    # Pointer-bearing unions, expressions and incomplete types need semantic review.
    return size, (), False


def dwarf_attributes(nodes, index, seen=()):
    if index not in nodes or index in seen:
        return {}
    attrs = nodes[index]['attrs']
    inherited = {}
    for key in ('specification', 'abstract_origin'):
        if key in attrs:
            inherited.update(dwarf_attributes(nodes, number(attrs[key]), (*seen, index)))
    return {**inherited, **attrs}


def union_sites(describe, index):
    """Find ambiguous union storage without choosing an alternative or dereferencing it."""
    sites = []
    controls = {'renderType', 'meshIndex', 'aiState', 'aiSubStep', 'isCpu', 'state', 'movieId'}

    def walk(index, offset=0, path='', context=(), seen=()):
        if index is None or index in seen:
            return
        item = describe(index)
        size = item['size']
        if size is None or item['complete']:
            return
        seen = (*seen, index)
        if item.get('alias') is not None:
            walk(item['alias'], offset, path, context, seen)
        elif item['kind'] == 'union':
            alternatives = []
            for member in item['members']:
                branch = describe(member['type'])
                alternatives.append({'name': member['name'], 'size': branch['size'],
                    'pointers': branch['pointers'], 'complete': branch['complete']})
            sites.append({'path': path or '<root>', 'offset': offset, 'size': size,
                          'type': item['name'], 'alternatives': alternatives, 'controls': list(context)})
        elif item['kind'] == 'array':
            stride = describe(item['element'])['size']
            if not stride or size % stride or size // stride > 100000:
                raise ValueError('Unsupported union array bounds')
            dimensions = item.get('dimensions', [size // stride])
            count = 1
            for length in dimensions:
                if length is None or length <= 0:
                    raise ValueError('Unsupported union array dimension')
                count *= length
            if count != size // stride:
                raise ValueError('Union array dimensions do not match its size')
            for i in range(size // stride):
                indices, remaining = [], i
                for length in reversed(dimensions):
                    indices.append(remaining % length)
                    remaining //= length
                suffix = ''.join('[%d]' % index for index in reversed(indices))
                walk(item['element'], offset + i * stride, path + suffix, context, seen)
        elif item['kind'] == 'struct':
            local = list(context)
            for member in item['members']:
                branch = describe(member['type'])
                width = branch['size']
                if (member['name'] in controls and width in (1, 2, 4, 8)
                        and branch['complete'] and not branch['pointers']):
                    local.append({'path': (path + '.' if path else '') + member['name'],
                                  'offset': offset + member['offset'], 'size': width})
            for member in item['members']:
                branch = describe(member['type'])
                if branch['size'] is not None and 0 <= member['offset'] <= size - branch['size']:
                    walk(member['type'], offset + member['offset'],
                         (path + '.' if path else '') + member['name'], tuple(local), seen)
        if len(sites) > 20000:
            raise ValueError('Too many ambiguous union sites in one object')

    walk(index)
    return tuple(sites)


def dwarf_describer(nodes):
    @cache
    def describe(index):
        node = nodes.get(index, {'tag': '', 'attrs': {}, 'children': []})
        attrs, tag = node['attrs'], node['tag']
        size, pointers, complete = dwarf_layout(nodes, index)
        item = {'size': size, 'pointers': pointers, 'complete': complete,
                'name': quoted(attrs.get('name')), 'kind': tag}
        if tag in ('typedef', 'const_type', 'volatile_type', 'restrict_type'):
            item['alias'] = number(attrs.get('type'))
        elif tag == 'array_type':
            dimensions = []
            for child in node['children']:
                dimension = nodes[child]
                if dimension['tag'] != 'subrange_type':
                    continue
                values = dimension['attrs']
                length = number(values.get('count'))
                if length is None:
                    upper = number(values.get('upper_bound'))
                    lower = number(values.get('lower_bound')) or 0
                    length = upper - lower + 1 if upper is not None else None
                dimensions.append(length)
            item.update(kind='array', element=number(attrs.get('type')), dimensions=dimensions)
        elif tag in ('structure_type', 'union_type'):
            members = []
            for child in node['children']:
                member = nodes[child]
                fields = member['attrs']
                if member['tag'] != 'member' or 'bit_size' in fields:
                    continue
                offset = number(fields.get('data_member_location'))
                if offset is None and tag == 'union_type':
                    offset = 0
                if offset is not None:
                    members.append({'name': quoted(fields.get('name')), 'offset': offset,
                                    'type': number(fields.get('type'))})
            item.update(kind='union' if tag == 'union_type' else 'struct', members=members)
        return item
    return describe


# Reviewed sdk/include/libgpu.h i686 packet layouts. A named type alone is not
# sufficient: its size and tag member must also agree with the reviewed schema.
# This is an offline diagnostic schema, not executable-bound release metadata.
GPU_PACKET_SIZES = {
    'DR_ENV': 64, 'POLY_F3': 20, 'POLY_F4': 24, 'POLY_FT3': 32, 'POLY_FT4': 40,
    'POLY_G3': 28, 'POLY_G4': 36, 'POLY_GT3': 40, 'POLY_GT4': 52,
    'LINE_F2': 16, 'LINE_G2': 20, 'LINE_F3': 24, 'LINE_G3': 32,
    'LINE_F4': 28, 'LINE_G4': 40, 'SPRT': 20, 'SPRT_16': 16, 'SPRT_8': 16,
    'TILE': 16, 'TILE_16': 12, 'TILE_8': 12, 'TILE_1': 12,
    'DR_MODE': 12, 'DR_TWIN': 12, 'DR_AREA': 12, 'DR_OFFSET': 12,
    'DR_MOVE': 24, 'DR_LOAD': 68, 'DR_TPAGE': 8, 'DR_PRIO': 8,
}
# These names are declared together as aliases of the same record in libgpu.h.
GPU_PACKET_ALIASES = {'SPRT_8': 'SPRT_16', 'TILE_8': 'TILE_16', 'TILE_1': 'TILE_16'}


def gpu_link_describer(describe):
    """Build explicit typed slots; opaque storage and union alternatives stay untouched."""
    def joined(prefix, path):
        return prefix + ('' if path.startswith('[') else '.') + path

    def resolved(index):
        names, seen = [], set()
        while index not in seen:
            seen.add(index)
            item = describe(index)
            names.append(item['name'])
            if item.get('alias') is None:
                return item, names
            index = item['alias']
        raise ValueError('Cyclic GPU type metadata')

    @cache
    def slots(index, seen=()):
        if index in seen:
            return ()
        item, names = resolved(index)
        size = item['size']
        if size is None:
            return ()
        seen = (*seen, index)
        result = []
        if item['kind'] == 'struct':
            packet = next((name for name in names if name in GPU_PACKET_SIZES), None)
            tag = next((m for m in item['members'] if m['name'] == 'tag'), None)
            if packet:
                if size != GPU_PACKET_SIZES[packet] or not tag or tag['offset'] != 0:
                    raise ValueError('Reviewed GPU packet layout changed: ' + packet)
                field = describe(tag['type'])
                if field['size'] != 4 or field['pointers'] or not field['complete']:
                    raise ValueError('Unsupported GPU tag type: ' + packet)
                result.append((0, 'tag', 'sdk/libgpu.h::' + GPU_PACKET_ALIASES.get(packet, packet) + '.tag'))
            for member in item['members']:
                child = describe(member['type'])
                if child['size'] is None or not 0 <= member['offset'] <= size - child['size']:
                    continue
                if 'DisplayBuffer' in names and member['name'] == 'ot':
                    array, _ = resolved(member['type'])
                    element = describe(array['element']) if array['kind'] == 'array' else None
                    if (size != 0x4084 or member['offset'] != 0x70 or child['size'] != 4101 * 4
                            or element is None or element['size'] != 4 or element['pointers']
                            or not element['complete']):
                        raise ValueError('Reviewed DisplayBuffer ordering-table layout changed')
                    result.extend((member['offset'] + i * 4, 'ot[%d]' % i,
                                   'decomp/display_buffer.h::DisplayBuffer.ot') for i in range(4101))
                else:
                    result.extend((member['offset'] + offset, joined(member['name'], path), rule)
                                  for offset, path, rule in slots(member['type'], seen))
        elif item['kind'] == 'array':
            children = slots(item['element'], seen)
            if not children:
                return ()  # Do not scan opaque bytes or numeric arrays for addresses.
            stride = describe(item['element'])['size']
            if not stride or size % stride or size // stride > 100000:
                raise ValueError('Unsupported GPU array bounds')
            dimensions = item.get('dimensions', [size // stride])
            count = 1
            for length in dimensions:
                if length is None or length <= 0:
                    raise ValueError('Unsupported GPU array dimensions')
                count *= length
            if count != size // stride:
                raise ValueError('GPU array dimensions do not match its size')
            for i in range(count):
                indices, remaining = [], i
                for length in reversed(dimensions):
                    indices.append(remaining % length)
                    remaining //= length
                prefix = ''.join('[%d]' % n for n in reversed(indices))
                result.extend((i * stride + offset, joined(prefix, path), rule)
                              for offset, path, rule in children)
        # In particular, never choose a union alternative based on its contents.
        if len(result) > 100000:
            raise ValueError('Too many GPU link descriptors')
        return tuple(result)
    return slots


def elf_inventory(image, roots=()):
    symbols = json.loads(command('llvm-readobj', '--symbols', '--elf-output-style=JSON', image))[0]
    if symbols['FileSummary']['Format'] != 'elf32-i386':
        raise ValueError('Expected an i686 ELF executable')
    nodes = dwarf_nodes(command('llvm-dwarfdump', '--debug-info', image))
    describe = dwarf_describer(nodes)
    gpu_links = gpu_link_describer(describe)
    dwarf = {}
    for index, node in nodes.items():
        if node['tag'] not in ('variable', 'subprogram'):
            continue
        attrs = dwarf_attributes(nodes, index)
        address = number(attrs.get('low_pc')) if node['tag'] == 'subprogram' else None
        location = re.fullmatch(r'DW_OP_addr (0x[0-9a-f]+)', attrs.get('location', ''))
        if location:
            address = int(location[1], 16)
        if address is None:
            continue
        parent, scopes, anonymous_scope = node, [], False
        while parent['parent'] is not None:
            parent_index = parent['parent']
            parent = nodes[parent_index]
            if parent['tag'] == 'subprogram':
                scope = quoted(dwarf_attributes(nodes, parent_index).get('name'))
                if scope:
                    scopes.append(scope)
                else:
                    anonymous_scope = True
            if parent['tag'] == 'lexical_block':
                anonymous_scope = True
        unit = unit_name(quoted(parent['attrs'].get('name')), roots)
        name = quoted(attrs.get('linkage_name')) or quoted(attrs.get('name'))
        if not name:
            continue
        if anonymous_scope:
            # Optimized DWARF can omit the enclosing function's name. Preserve
            # source declaration identity rather than numbering by native address.
            line = number(attrs.get('decl_line'))
            if line is None:
                continue
            scopes.append('@declaration-line-' + str(line))
        external = attrs.get('external') == 'true'
        identity = name if external else unit + '::' + '::'.join([*reversed(scopes), name])
        size, pointers, typed = dwarf_layout(nodes, number(attrs.get('type')))
        dwarf[address] = (identity, unit, size, pointers, typed, number(attrs.get('type')))
    inventory = Inventory(digest(image), image_path=str(Path(image).resolve()))
    unit = ''
    for item in symbols['Symbols']:
        symbol = item['Symbol']
        kind, name = symbol['Type']['Name'], symbol['Name']['Name']
        if kind == 'File':
            unit = unit_name(name, roots)
        if kind not in ('Object', 'Function') or symbol['Section']['Name'] == 'Undefined':
            continue
        address, size = symbol['Value'], symbol['Size']
        local = symbol['Binding']['Name'] == 'Local'
        identity, owner, type_size, pointers, typed, type_id = dwarf.get(address,
            ((unit + '::' + name) if local else name, unit if local else '', None, (), False, None))
        if type_size is not None and kind == 'Object' and type_size != size:
            inventory.warnings.append('ELF/type size mismatch: ' + identity)
            typed = False
        if kind == 'Object' and not typed:
            inventory.warnings.append('Incomplete DWARF type/location: ' + identity)
        inventory.symbols.append(Symbol(identity, address, size, kind.lower().replace('object', 'data'),
                                        owner, pointers, typed and kind == 'Object', address in dwarf or not local,
                                        union_sites(describe, type_id) if kind == 'Object' and not typed else (),
                                        gpu_links(type_id) if kind == 'Object' and type_id is not None else ()))
    return inventory.checked()


PRIMITIVE_SIZES = {0x03: 0, 0x10: 1, 0x11: 2, 0x12: 4, 0x13: 8, 0x20: 1, 0x21: 2,
                   0x22: 4, 0x23: 8, 0x30: 1, 0x31: 2, 0x32: 4, 0x40: 4, 0x41: 8,
                   0x70: 1, 0x71: 2, 0x72: 2, 0x73: 2, 0x74: 4, 0x75: 4, 0x76: 8, 0x77: 8}


def pdb_types(text):
    return {int(m[1], 16): (m[2], m[3]) for m in re.finditer(
        r'^\s+(0x[0-9A-Fa-f]+) \| (LF_\w+)(.*?)(?=^\s+0x[0-9A-Fa-f]+ \||\Z)', text, re.M | re.S)}


def pdb_module_records(text):
    return re.finditer(r'^[ \t]*\d+ \| (S_\w+)(.*?)(?=^[ \t]*\d+ \| S_|\Z)', text, re.M | re.S)


def pdb_layout(types, index, seen=()):
    if index is None or index in seen:
        return None, (), False
    if index < 0x1000:
        if index & 0xF00 == 0x400:  # CV near32 primitive pointer, not an address heuristic
            return 4, ((0, 4, 'data'),), True
        return PRIMITIVE_SIZES.get(index), (), index in PRIMITIVE_SIZES
    tag, text = types.get(index, ('', ''))
    seen = (*seen, index)
    if tag == 'LF_POINTER':
        target = number(re.search(r'referent = (0x\w+)', text)[1])
        if 'ptr32' not in text or 'mode = pointer' not in text:
            return None, (), False
        kind = 'function' if types.get(target, ('',))[0] in ('LF_PROCEDURE', 'LF_MFUNCTION') else 'data'
        return 4, ((0, 4, kind),), True
    if tag == 'LF_MODIFIER':
        match = re.search(r'(?:modified type|referent) = (0x\w+)', text)
        return pdb_layout(types, int(match[1], 16), seen) if match else (None, (), False)
    if tag == 'LF_ENUM':
        underlying = re.search(r'underlying type: (0x\w+)', text)
        if not underlying:
            return None, (), False
        size, slots, complete = pdb_layout(types, int(underlying[1], 16), seen)
        return size, (), complete and not slots
    if tag == 'LF_BITFIELD':
        carrier = re.search(r'type = (0x\w+),? .*?bit offset = (\d+), # bits = (\d+)', text)
        if not carrier:
            return None, (), False
        size, slots, complete = pdb_layout(types, int(carrier[1], 16), seen)
        valid = (complete and not slots and size is not None
                 and int(carrier[2]) + int(carrier[3]) <= size * 8)
        return size, (), valid
    size_match = re.search(r'sizeof (\d+)', text)
    size = int(size_match[1]) if size_match else None
    if tag in ('LF_STRUCTURE', 'LF_CLASS', 'LF_UNION'):
        forward = re.search(r'forward ref \(-> (0x\w+)\)', text)
        if forward:
            return pdb_layout(types, int(forward[1], 16), seen)
        fields = re.search(r'field list: (0x\w+)', text)
        if not fields:
            return size, (), size == 0
        members = types.get(int(fields[1], 16), ('', ''))[1]
        pointers, complete = [], size is not None
        for member in re.finditer(r'- LF_(\w+) \[(.*?)\]', members):
            if member[1] == 'NESTTYPE':
                continue  # Type declaration; instance storage is the LF_MEMBER.
            if member[1] != 'MEMBER':
                complete = False
                continue
            location = re.search(r'Type = (0x\w+).*offset = (\d+)', member[2])
            if not location:
                complete = False
                continue
            member_size, slots, covered = pdb_layout(types, int(location[1], 16), seen)
            offset = int(location[2])
            complete &= (covered and member_size is not None and size is not None
                         and 0 <= offset <= size - member_size)
            if tag == 'LF_UNION':
                complete &= not slots
            else:
                pointers.extend((offset + slot, width, kind) for slot, width, kind in slots)
        return size, tuple(pointers), complete
    if tag == 'LF_ARRAY':
        array_size = re.search(r'\bsize: (\d+)', text)
        size = int(array_size[1]) if array_size else size
        element = re.search(r'element type[:=] (0x\w+)', text)
        if not element:
            return size, (), False
        element_size, slots, complete = pdb_layout(types, int(element[1], 16), seen)
        if not size or not element_size or size % element_size:
            return size, (), False
        return size, tuple((i + slot, width, kind) for i in range(0, size, element_size)
                          for slot, width, kind in slots), complete
    return size, (), False


def pdb_describer(types):
    @cache
    def describe(index):
        tag, text = types.get(index, ('', ''))
        size, pointers, complete = pdb_layout(types, index)
        name = re.search(r'`([^`]+)`', text.splitlines()[0]) if text else None
        item = {'size': size, 'pointers': pointers, 'complete': complete,
                'name': name[1] if name else '', 'kind': tag}
        forward = re.search(r'forward ref \(-> (0x\w+)\)', text)
        modifier = re.search(r'(?:modified type|referent) = (0x\w+)', text) if tag == 'LF_MODIFIER' else None
        if forward or modifier:
            item['alias'] = int((forward or modifier)[1], 16)
        elif tag == 'LF_ARRAY':
            element = re.search(r'element type[:=] (0x\w+)', text)
            if element:
                item.update(kind='array', element=int(element[1], 16))
        elif tag in ('LF_STRUCTURE', 'LF_CLASS', 'LF_UNION'):
            fields = re.search(r'field list: (0x\w+)', text)
            members = []
            if fields:
                for member in re.finditer(r'- LF_MEMBER \[(.*?)\]', types.get(int(fields[1], 16), ('', ''))[1]):
                    location = re.search(r'name = `([^`]*)`, Type = (0x\w+).*offset = (\d+)', member[1])
                    if location:
                        members.append({'name': location[1], 'type': int(location[2], 16),
                                        'offset': int(location[3])})
            item.update(kind='union' if tag == 'LF_UNION' else 'struct', members=members)
        return item
    return describe


def pdb_inventory(pdb, image, roots=()):
    debug = command('llvm-readobj', '--coff-debug-directory', image)
    summary = command('llvm-pdbutil', 'dump', '-summary', pdb)
    guid = re.search(r'PDBGUID: (\{[^}]+\})', debug)
    age = re.search(r'PDBAge: (\d+)', debug)
    if not guid or not age or not re.search(r'GUID: ' + re.escape(guid[1]), summary) or not re.search(r'Age: ' + age[1] + r'\b', summary):
        raise ValueError('PDB GUID/age does not match the executable')
    # PE32 image base is read from the actual executable, not inferred from a diagnostic build.
    with Path(image).open('rb') as stream:
        stream.seek(0x3C)
        pe = int.from_bytes(stream.read(4), 'little')
        stream.seek(pe)
        if stream.read(6) != b'PE\0\0\x4c\x01':
            raise ValueError('Expected an i686 PE executable')
        stream.seek(pe + 24)
        optional = stream.read(32)
        if optional[:2] != b'\x0b\x01':
            raise ValueError('Expected PE32 optional header')
        base = int.from_bytes(optional[28:32], 'little')
    text = command('llvm-pdbutil', 'dump', '-files', '-types', '-globals', '-symbols', '-section-headers', pdb)
    types = pdb_types(text.split('Global Symbols')[0])
    describe = pdb_describer(types)
    gpu_links = gpu_link_describer(describe)
    sections = {int(m[1]): base + int(m[2], 16) for m in re.finditer(
        r'SECTION HEADER #(\d+).*?\n\s*\S+ name.*?\n.*?\n\s*([0-9A-F]+) virtual address', text, re.S)}
    inventory = Inventory(digest(image), image_path=str(Path(image).resolve()))
    files = {}
    file_text = text.split('Types (TPI Stream)')[0]
    for part in re.finditer(r'Mod (\d+) \| `([^`]+)`:(.*?)(?=\nMod \d+|\Z)', file_text, re.S):
        candidates = re.findall(r'^- \([^\n]*\) (.+\.(?:c|cpp|cc))$', part[3], re.M)
        object_name = part[2].replace('\\', '/').rsplit('/', 1)[-1]
        candidates = [c for c in candidates if c.replace('\\', '/').rsplit('/', 1)[-1] in
                      (object_name.removesuffix('.obj'), object_name.removesuffix('.obj') + '.c')]
        identities = {unit_name(candidate, roots) for candidate in candidates}
        if len(identities) == 1:
            files[int(part[1])] = identities.pop()
    symbol_text = text.split('Global Symbols', 1)[-1]
    global_text, module_text = symbol_text.split('\n                          Symbols', 1)
    locals_by_address, module_data = {}, {}
    for part in re.finditer(r'Mod (\d+) \| `([^`]+)`:(.*?)(?=\nMod \d+|\n\s*Section Headers|\Z)', module_text, re.S):
        unit = files.get(int(part[1]))
        scopes = []
        for record in pdb_module_records(part[3]):
            kind, body = record[1], record[2]
            if kind in ('S_GPROC32', 'S_LPROC32'):
                name = re.search(r'`([^`]+)`', body)
                scopes.append(name[1] if name else None)
            elif kind in ('S_BLOCK32', 'S_INLINESITE'):
                scopes.append(None)
            elif kind in ('S_END', 'S_INLINESITE_END', 'S_PROC_ID_END'):
                if scopes:
                    scopes.pop()
            elif kind in ('S_LDATA32', 'S_GDATA32'):
                match = re.search(r'`([^`]+)`\s*\n\s*type = (0x\w+).*?addr = (\d+):(\d+)', body)
                if not match:
                    continue
                key = (int(match[3]), int(match[4]))
                owner = unit + '::' + '::'.join(s for s in scopes if s) if unit else None
                if owner:
                    owner = owner.rstrip(':')
                locals_by_address[key] = owner
                module_data[key] = ('L' if kind == 'S_LDATA32' else 'G', match[1], int(match[2], 16), *key)
    records = [tuple([m[1], m[2], int(m[3], 16), int(m[4]), int(m[5])]) for m in re.finditer(
        r'S_([LG])DATA32 \[size = \d+\] `([^`]+)`\s*\n\s*type = (0x\w+).*?addr = (\d+):(\d+)', global_text)]
    seen_data = {(record[3], record[4]) for record in records}
    records.extend(value for key, value in module_data.items() if key not in seen_data)
    for linkage, name, type_id, section, offset in records:
        if section not in sections:
            raise ValueError('Missing PDB section for ' + name)
        unit = locals_by_address.get((section, offset)) if linkage == 'L' else ''
        if unit is None:
            raise ValueError('Cannot identify translation unit of local PDB symbol: ' + name)
        size, pointers, typed = pdb_layout(types, type_id)
        identity = unit + '::' + name if unit else name
        if not typed:
            inventory.warnings.append('Incomplete PDB type: ' + identity)
        inventory.symbols.append(Symbol(identity, sections[section] + offset, size, 'data', unit, pointers, typed,
                                        unions=union_sites(describe, type_id) if not typed else (),
                                        gpu_links=gpu_links(type_id)))
    for part in re.finditer(r'Mod (\d+) \| `([^`]+)`:(.*?)(?=\nMod \d+|\n\s*Section Headers|\Z)', module_text, re.S):
        for match in re.finditer(r'S_([LG])PROC32 \[size = \d+\] `([^`]+)`\s*\n[^\n]*addr = (\d+):(\d+), code size = (\d+)', part[3]):
            section = int(match[3])
            if section not in sections:
                continue
            unit = files.get(int(part[1]), '') if match[1] == 'L' else ''
            identity = unit + '::' + match[2] if unit else match[2]
            inventory.symbols.append(Symbol(identity, sections[section] + int(match[4]), int(match[5]), 'function', unit,
                                            stable=bool(unit) or match[1] == 'G'))
    return inventory.checked()


def load(path, image=None, roots=()):
    path = Path(path)
    try:
        if path.suffix.lower() == '.pdb':
            return pdb_inventory(path, Path(image) if image else path.with_suffix('.exe'), roots)
        return elf_inventory(path, roots)
    except (IndexError, KeyError, TypeError) as error:
        raise ValueError('Unsupported/incomplete LLVM metadata for ' + str(path) + ': ' + str(error)) from error
