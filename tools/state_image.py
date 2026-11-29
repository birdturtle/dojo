"""Read-only offline image inspection. Literal evidence is not reference identity.

Only non-writable, non-executable mapped file bytes qualify as literal candidates.
Nothing here normalizes a simulation value or reads another process's memory.
"""
from pathlib import Path
import struct


class Image:
    def __init__(self, path):
        self.data = Path(path).read_bytes()
        self.ranges = []
        if self.data[:6] == b'\x7fELF\x01\x01':
            offset = self.integer(28)
            size, count = struct.unpack_from('<HH', self.data, 42)
            for index in range(count):
                kind, file_offset, address, _, file_size, _, flags, _ = struct.unpack_from('<8I', self.data, offset + index * size)
                if kind == 1:
                    self.add(address, file_offset, file_size, not flags & 2 and not flags & 1)
        elif self.data[:2] == b'MZ':
            pe = self.integer(0x3C)
            if self.data[pe:pe + 6] != b'PE\0\0\x4c\x01':
                raise ValueError('Expected i686 PE image')
            count = struct.unpack_from('<H', self.data, pe + 6)[0]
            optional_size = struct.unpack_from('<H', self.data, pe + 20)[0]
            base = self.integer(pe + 24 + 28)
            for index in range(count):
                section = pe + 24 + optional_size + index * 40
                address = base + self.integer(section + 12)
                length, file_offset = struct.unpack_from('<II', self.data, section + 16)
                flags = self.integer(section + 36)
                self.add(address, file_offset, length, bool(flags & 0x40000000) and not flags & 0xA0000000)
        else:
            raise ValueError('Expected little-endian ELF32 or i686 PE image')

    def integer(self, offset):
        return struct.unpack_from('<I', self.data, offset)[0]

    def add(self, address, offset, length, literal_candidate):
        if offset + length > len(self.data):
            raise ValueError('Image file range exceeds file size')
        self.ranges.append((address, self.data[offset:offset + length], literal_candidate))

    def bytes_at(self, address, size):
        matches = [data[address - base:address - base + size] for base, data, _ in self.ranges
                   if base <= address and address + size <= base + len(data)]
        return matches[0] if len(matches) == 1 else None

    def readonly_bytes(self, address, size):
        matches = [data[address - base:address - base + size] for base, data, literal in self.ranges
                   if literal and base <= address and address + size <= base + len(data)]
        return matches[0] if len(matches) == 1 else None

    def readonly_c_string(self, address, limit=4096):
        matches = [(address - base, data) for base, data, literal in self.ranges
                   if literal and base <= address < base + len(data)]
        if len(matches) != 1:
            return None
        offset, data = matches[0]
        end = data.find(b'\0', offset, offset + limit)
        return data[offset:end] if end >= 0 else None
