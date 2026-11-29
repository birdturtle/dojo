#!/usr/bin/env python3
"""Keep file-scope state addressable for determinism investigation, not production hashing.

Discover declarations with the exact pinned compile command, then publish name/address/
sizeof anchors in a separate readonly table. Address escape prevents scalar replacement
of these objects. The original source and compiler optimization flags are unchanged.
Function-local statics and TLS are reported as unanchored; this is incomplete metadata.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile


def arguments(entry):
    if 'arguments' in entry:
        return list(entry['arguments'])
    if os.name != 'nt':
        return shlex.split(entry['command'])
    shell = ctypes.windll.shell32
    shell.CommandLineToArgvW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    shell.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    count = ctypes.c_int()
    result = shell.CommandLineToArgvW(entry['command'], ctypes.byref(count))
    if not result:
        raise ValueError('Cannot parse pinned Windows compile command')
    try:
        return [result[i] for i in range(count.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(result, ctypes.c_void_p))


def ast_command(entry, source):
    original = arguments(entry)
    output, index = [], 0
    while index < len(original):
        token = original[index]
        if token in ('-o', '-MT', '-MF', '-MQ'):
            index += 2
            continue
        if token == '-c':
            index += 2
            continue
        if token not in ('-MD', '-MMD', '-MP'):
            output.append(token)
        index += 1
    return [*output, '-Xclang', '-ast-dump=json', '-fsyntax-only', str(source)]


def declarations(tree):
    globals, unsupported = set(), []
    for node in tree.get('inner', []):
        if node.get('kind') == 'VarDecl' and node.get('name'):
            name = node['name']
            if node.get('storageClass') == 'extern' and 'init' not in node:
                continue
            if any(item.get('kind') == 'DLLImportAttr' for item in node.get('inner', [])):
                unsupported.append({'name': name, 'reason': 'imported host storage'})
                continue
            if node.get('tls'):
                unsupported.append({'name': name, 'reason': 'thread-local storage'})
                continue
            if not re.fullmatch(r'[A-Za-z_]\w*', name, re.ASCII):
                raise ValueError('Unsupported C object identifier: ' + name)
            globals.add(name)
        elif node.get('kind') == 'FunctionDecl':
            pending = list(node.get('inner', []))
            while pending:
                item = pending.pop()
                if item.get('kind') == 'VarDecl' and item.get('storageClass') == 'static':
                    unsupported.append({'name': item.get('name'), 'function': node.get('name'),
                                        'reason': 'function-local static'})
                pending.extend(item.get('inner', []))
    return sorted(globals), unsupported


def parse_ast(result, source, compiler):
    # Zig 0.14.1's cc driver prints a successful Clang AST, then looks for an
    # object that -fsyntax-only intentionally never creates. Accept only this
    # exact driver diagnostic, never a Clang source/include/type error.
    zig_output_only = Path(compiler).name in ('zig-cc', 'zig-cc.cmd') and result.stderr.strip() == str(source) + ':1:1: error: FileNotFound'
    if result.returncode and not zig_output_only:
        raise ValueError('Pinned compiler AST failed:\n' + result.stderr)
    tree = json.loads(result.stdout)
    if tree.get('kind') != 'TranslationUnitDecl':
        raise ValueError('Expected a complete Clang translation-unit AST')
    return tree


def wrapper(source, unit, identifier, names):
    if not re.fullmatch(r'dojo_diag_[a-f0-9]+', identifier):
        raise ValueError('Invalid registry identifier')
    path = str(source).replace('\\', '/') if os.name == 'nt' else str(source)
    lines = ['/* Generated diagnostic-only address anchors. Original source is not modified. */',
             '#include ' + json.dumps(path, ensure_ascii=False),
             '#pragma clang section bss="" data=""',
             'struct DojoDiagnosticObject { const char *identity; const void *address; unsigned size; };',
             '__attribute__((used, retain)) const struct DojoDiagnosticObject ' + identifier + '[] = {']
    for name in names:
        lines.append('    {%s, (const void *)&%s, (unsigned)sizeof(%s)},' %
                     (json.dumps(unit + '::' + name, ensure_ascii=False), name, name))
    lines += ['    {0, 0, 0}', '};', '']
    return '\n'.join(lines)


def publish(path, text):
    encoded = text.encode('utf-8')
    if path.is_file() and path.read_bytes() == encoded:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.anchors-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(encoded)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--commands', type=Path, required=True)
    p.add_argument('--unit', required=True)
    p.add_argument('--identifier', required=True)
    args = p.parse_args()
    entries = json.loads(args.commands.read_text(encoding='utf-8'))
    normalized = lambda path: os.path.normcase(os.path.abspath(path))
    entry, = [entry for entry in entries if normalized(entry['file']) == normalized(args.output)]
    command = ast_command(entry, args.source)
    result = subprocess.run(command, cwd=entry['directory'], capture_output=True, encoding='utf-8', errors='replace', timeout=180)
    names, unsupported = declarations(parse_ast(result, args.source, command[0]))
    text = wrapper(args.source, args.unit, args.identifier, names)
    publish(args.output, text)
    publish(args.output.with_suffix('.anchors.json'), json.dumps({'unit': args.unit, 'identifier': args.identifier,
        'source_sha256': hashlib.sha256(args.source.read_bytes()).hexdigest(), 'command': command,
        'objects': names, 'unsupported': unsupported, 'production_metadata': False}, indent=2) + '\n')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit('Diagnostic metadata generation failed: ' + str(error))
