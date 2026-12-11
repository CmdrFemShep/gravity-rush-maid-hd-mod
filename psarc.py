"""Conservative PSARC repacker for the local Gravity Rush Remastered archives.

Only replacement entries are encoded. Every other stored payload is copied exactly,
including its original zlib stream; entry order, names, MD5 values and extra fields
are preserved. The input is never opened for writing.
"""
from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import zlib

HEADER = struct.Struct('>4sI4sIIIII')
COPY_BUFFER = 4 * 1024 * 1024


@dataclass(frozen=True)
class Entry:
    digest: bytes
    block: int
    size: int
    offset: int
    extra: bytes = b''


class Archive:
    def __init__(self, path):
        self.path = Path(path)
        self.file_size = self.path.stat().st_size
        with self.path.open('rb') as stream:
            header = stream.read(HEADER.size)
            if len(header) != HEADER.size:
                raise ValueError('Truncated PSARC header')
            (magic, self.version, compression, self.toc_size, self.entry_size,
             count, self.block_size, self.flags) = HEADER.unpack(header)
            if magic != b'PSAR' or compression != b'zlib':
                raise ValueError('Expected an unencrypted zlib PSARC')
            if self.flags & ~3:
                raise ValueError(f'Unsupported archive flags: {self.flags:#x}')
            if not 1 <= self.block_size <= 0x1000000 or self.entry_size < 30 or count < 1:
                raise ValueError('Invalid PSARC sizes')
            self.width = max(1, ((self.block_size - 1).bit_length() + 7) // 8)
            minimum = HEADER.size + count * self.entry_size
            if not minimum <= self.toc_size <= self.file_size:
                raise ValueError('Invalid PSARC table length')
            table = stream.read(self.toc_size - HEADER.size)
        block_bytes = table[count * self.entry_size:]
        if len(block_bytes) % self.width:
            raise ValueError('Partial block size in PSARC table')
        self.blocks = [int.from_bytes(block_bytes[i:i+self.width], 'big')
                       for i in range(0, len(block_bytes), self.width)]
        self.entries = []
        for i in range(count):
            raw = table[i*self.entry_size:(i+1)*self.entry_size]
            entry = Entry(raw[:16], int.from_bytes(raw[16:20], 'big'),
                          int.from_bytes(raw[20:25], 'big'),
                          int.from_bytes(raw[25:30], 'big'), raw[30:])
            block_count = self.block_count(entry)
            if entry.block + block_count > len(self.blocks):
                raise ValueError(f'Entry {i} exceeds block table')
            if entry.offset < self.toc_size or entry.offset + self.stored_size(entry) > self.file_size:
                raise ValueError(f'Entry {i} exceeds archive payload')
            self.entries.append(entry)
        self.names = self.read_entry(0).decode('utf-8').splitlines()
        if len(self.names) != count - 1 or len(set(self.names)) != len(self.names):
            raise ValueError('Invalid or duplicate names in PSARC manifest')
        self.by_name = {name: i + 1 for i, name in enumerate(self.names)}

    def block_count(self, entry):
        return (entry.size + self.block_size - 1) // self.block_size

    def stored_sizes(self, entry):
        return self.blocks[entry.block:entry.block + self.block_count(entry)]

    def stored_size(self, entry):
        return sum(size or self.block_size for size in self.stored_sizes(entry))

    def read_entry(self, index):
        entry = self.entries[index]
        output = bytearray()
        with self.path.open('rb') as stream:
            stream.seek(entry.offset)
            for stored_size in self.stored_sizes(entry):
                expected = min(self.block_size, entry.size - len(output))
                chunk = stream.read(stored_size or self.block_size)
                if len(chunk) != (stored_size or self.block_size):
                    raise ValueError('Truncated PSARC payload')
                if len(chunk) != expected:
                    try:
                        decoder = zlib.decompressobj()
                        chunk = decoder.decompress(chunk, expected + 1)
                        if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                            raise ValueError('Invalid compressed block boundary')
                    except zlib.error as error:
                        raise ValueError(f'Invalid compressed block in entry {index}') from error
                if len(chunk) != expected:
                    raise ValueError(f'Invalid block output size in entry {index}')
                output.extend(chunk)
        return bytes(output)

    def read(self, name):
        return self.read_entry(self.by_name[name])


def _encode(data: bytes, block_size: int):
    blocks, stored = [], []
    for offset in range(0, len(data), block_size):
        raw = data[offset:offset+block_size]
        compressed = zlib.compress(raw, level=9)
        chunk = compressed if len(compressed) < len(raw) else raw
        blocks.append(0 if len(chunk) == block_size else len(chunk))
        stored.append(chunk)
    return blocks, b''.join(stored)


def _read_replacement(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    return Path(value).read_bytes()


def _copy(source, destination, size):
    digest = hashlib.sha256()
    while size:
        chunk = source.read(min(size, COPY_BUFFER))
        if not chunk:
            raise ValueError('Truncated input while copying PSARC entry')
        destination.write(chunk)
        digest.update(chunk)
        size -= len(chunk)
    return digest.hexdigest()


def repack(source, output, replacements: Mapping, *, overwrite=False, verify=True):
    """Write a rebuilt archive atomically; replacement keys are exact manifest paths."""
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or (output.exists() and os.path.samefile(source, output)):
        raise ValueError('Output must be a separate file from the source')
    if output.exists() and not overwrite:
        raise FileExistsError(f'Refusing to replace existing output: {output}')
    archive = Archive(source)
    unknown = set(replacements) - set(archive.by_name)
    if unknown:
        raise ValueError(f'Replacement paths absent from archive: {sorted(unknown)}')
    encoded = {}
    replacement_hashes = {}
    for name, value in replacements.items():
        data = _read_replacement(value)
        index = archive.by_name[name]
        sizes, payload = _encode(data, archive.block_size)
        encoded[index] = (len(data), sizes, payload)
        replacement_hashes[name] = hashlib.sha256(data).hexdigest()

    blocks, entries = [], []
    for index, old in enumerate(archive.entries):
        size, sizes = (encoded[index][:2] if index in encoded
                       else (old.size, archive.stored_sizes(old)))
        entries.append(Entry(old.digest, len(blocks), size, 0, old.extra))
        blocks.extend(sizes)
    toc_size = HEADER.size + len(entries) * archive.entry_size + len(blocks) * archive.width
    offset = toc_size
    for index, entry in enumerate(entries):
        entries[index] = Entry(entry.digest, entry.block, entry.size, offset, entry.extra)
        offset += (len(encoded[index][2]) if index in encoded
                   else archive.stored_size(archive.entries[index]))
    if toc_size >= 1 << 32 or len(blocks) >= 1 << 32 or offset >= 1 << 40:
        raise ValueError('Output exceeds PSARC format limits')
    if any(entry.size >= 1 << 40 for entry in entries):
        raise ValueError('Replacement exceeds PSARC entry size limit')

    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=output.name+'.', suffix='.partial', dir=output.parent)
    temporary = Path(temporary_name)
    original_hashes = {}
    try:
        with os.fdopen(descriptor, 'wb') as destination, source.open('rb') as original:
            destination.write(HEADER.pack(b'PSAR', archive.version, b'zlib', toc_size,
                                          archive.entry_size, len(entries), archive.block_size, archive.flags))
            for entry in entries:
                destination.write(entry.digest + entry.block.to_bytes(4, 'big') +
                                  entry.size.to_bytes(5, 'big') + entry.offset.to_bytes(5, 'big') + entry.extra)
            for size in blocks:
                destination.write(size.to_bytes(archive.width, 'big'))
            for index, entry in enumerate(entries):
                if destination.tell() != entry.offset:
                    raise ValueError('Internal output offset mismatch')
                if index in encoded:
                    destination.write(encoded[index][2])
                else:
                    old = archive.entries[index]
                    original.seek(old.offset)
                    original_hashes[index] = _copy(original, destination, archive.stored_size(old))
            destination.flush()
            os.fsync(destination.fileno())
        if verify:
            rebuilt = Archive(temporary)
            if rebuilt.names != archive.names:
                raise ValueError('Readback changed manifest names')
            if (rebuilt.version, rebuilt.flags, rebuilt.entry_size, rebuilt.block_size) != (
                    archive.version, archive.flags, archive.entry_size, archive.block_size):
                raise ValueError('Readback changed archive format fields')
            for index, (before, after) in enumerate(zip(archive.entries, rebuilt.entries)):
                if (before.digest, before.extra) != (after.digest, after.extra):
                    raise ValueError(f'Readback changed entry metadata: {index}')
                if index not in encoded and (before.size != after.size or
                        archive.stored_sizes(before) != rebuilt.stored_sizes(after)):
                    raise ValueError(f'Readback changed untouched entry table: {index}')
            for name, expected in replacement_hashes.items():
                if hashlib.sha256(rebuilt.read(name)).hexdigest() != expected:
                    raise ValueError(f'Replacement readback failed: {name}')
            with temporary.open('rb') as stream:
                for index, expected in original_hashes.items():
                    entry = rebuilt.entries[index]
                    stream.seek(entry.offset)
                    digest = hashlib.sha256()
                    remaining = rebuilt.stored_size(entry)
                    while remaining:
                        chunk = stream.read(min(remaining, COPY_BUFFER))
                        if not chunk:
                            raise ValueError('Truncated output in readback')
                        digest.update(chunk)
                        remaining -= len(chunk)
                    if digest.hexdigest() != expected:
                        raise ValueError(f'Unchanged entry stored payload differs: {index}')
        if output.exists() and not overwrite:
            raise FileExistsError(f'Output appeared during build: {output}')
        os.replace(temporary, output)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return {'source': str(source), 'output': str(output), 'entries': len(entries),
            'replacements': replacement_hashes, 'unchanged_entries_verified': len(original_hashes) if verify else 0,
            'output_bytes': output.stat().st_size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--manifest', required=True, type=Path,
                        help='JSON mapping exact archive names to replacement file paths, relative to this JSON')
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding='utf-8-sig'))
    if not isinstance(manifest, dict) or not all(isinstance(k, str) and isinstance(v, str) for k,v in manifest.items()):
        parser.error('Manifest must be an object mapping archive paths to replacement file paths')
    replacements = {name: args.manifest.parent / path for name, path in manifest.items()}
    print(json.dumps(repack(args.source, args.output, replacements, overwrite=args.overwrite), indent=2))


if __name__ == '__main__':
    main()
