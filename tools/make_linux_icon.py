"""Rasterize the existing geometric Dojo wordmark with the standard library (PNG and BMP)."""
import ast
from pathlib import Path
import re
import struct
import zlib


def make_icon(root, output):
    tree = ast.parse((root / 'tools/make_logo.py').read_text())
    letters = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == 'LETTERS' for t in n.targets))
    pixels = bytearray(bytes((20, 17, 15)) * 256 * 256)

    def polygon(points, color):
        for y in range(256):
            crossings = []
            for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
                if min(y1, y2) <= y + .5 < max(y1, y2):
                    crossings.append(x1 + (y + .5 - y1) * (x2 - x1) / (y2 - y1))
            crossings.sort()
            for a, b in zip(crossings[::2], crossings[1::2]):
                for x in range(max(0, int(a)), min(256, int(b) + 1)):
                    pixels[(y * 256 + x) * 3:(y * 256 + x) * 3 + 3] = bytes(color)
    for i, letter in enumerate('DOJO'):
        tokens = re.findall(r'[MLHVZ]|-?[0-9.]+', letters[letter])
        points = []; shapes = []; x = y = 0; k = 0
        while k < len(tokens):
            command = tokens[k]; k += 1
            if command == 'Z':
                shapes.append(points); points = []; continue
            if command in 'ML':
                x, y = map(float, tokens[k:k+2]); k += 2
            elif command == 'H':
                x = float(tokens[k]); k += 1
            else:
                y = float(tokens[k]); k += 1
            points.append((12 + (i * 184 + x) * .33, 100 + y * .33))
        for n, shape in enumerate(shapes):
            polygon(shape, (236, 228, 212) if n == 0 else (20, 17, 15))
    polygon([(185, 155), (250, 92), (248, 90), (183, 153)], (229, 56, 59))
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    scan = b''.join(b'\0' + pixels[y*768:(y+1)*768] for y in range(256))
    output.mkdir(parents=True, exist_ok=True)
    (output / 'dojo.png').write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 256, 256, 8, 2, 0, 0, 0))
                                     + chunk(b'IDAT', zlib.compress(scan, 9)) + chunk(b'IEND', b''))
    bmp = bytearray()
    for y in reversed(range(256)):
        for x in range(256):
            bmp.extend(pixels[(y*256+x)*3:(y*256+x)*3+3][::-1])
    (output / 'dojo.bmp').write_bytes(b'BM' + struct.pack('<IHHI', 54 + len(bmp), 0, 0, 54)
                                    + struct.pack('<IiiHHIIiiII', 40, 256, 256, 1, 24, 0, len(bmp), 0, 0, 0, 0) + bmp)
