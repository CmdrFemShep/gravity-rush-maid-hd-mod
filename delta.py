"""GRMDLT1: source-bound binary XOR deltas compressed with standard zlib.

The original entry is required and checked, including when the target grows.
No native game resource can be loaded directly from a .gmdelta file.
"""
import hashlib
import struct
import zlib

MAGIC = b'GRMDLT1\0'
HEADER = struct.Struct('<8sQQ32s32sQ')
FORMAT = 'grmdlt1-xor-zlib'
MAX_ASSET = 1024 * 1024 * 1024

def digest(data):
    return hashlib.sha256(data).digest()

def _xor(data, original):
    if not original:
        if data:
            raise ValueError('A nonempty original entry is required')
        return b''
    key = (original * ((len(data) + len(original) - 1) // len(original)))[:len(data)]
    result = bytearray(len(data))
    end = len(data) // 8 * 8
    a, b, out = memoryview(data)[:end].cast('Q'), memoryview(key)[:end].cast('Q'), memoryview(result)[:end].cast('Q')
    for i in range(len(a)):
        out[i] = a[i] ^ b[i]
    for i in range(end, len(data)):
        result[i] = data[i] ^ key[i]
    return bytes(result)

def build(original, patched):
    if max(len(original), len(patched)) > MAX_ASSET:
        raise ValueError('Asset exceeds the supported size limit')
    payload = zlib.compress(_xor(patched, original), 9)
    return HEADER.pack(MAGIC, len(original), len(patched), digest(original), digest(patched), len(payload)) + payload

def inspect(patch):
    if len(patch) < HEADER.size:
        raise ValueError('Truncated delta header')
    magic, old_size, new_size, old_hash, new_hash, stored = HEADER.unpack_from(patch)
    if magic != MAGIC or stored != len(patch) - HEADER.size:
        raise ValueError('Invalid delta format or length')
    if max(old_size, new_size) > MAX_ASSET:
        raise ValueError('Delta asset exceeds the supported size limit')
    return dict(original_size=old_size, patched_size=new_size,
                original_sha256=old_hash.hex(), patched_sha256=new_hash.hex())

def apply(original, patch):
    info = inspect(patch)
    if len(original) != info['original_size'] or digest(original).hex() != info['original_sha256']:
        raise ValueError('Original entry fingerprint does not match this delta')
    decoder = zlib.decompressobj()
    try:
        data = decoder.decompress(patch[HEADER.size:], info['patched_size'] + 1)
    except zlib.error as error:
        raise ValueError('Corrupt compressed delta') from error
    if len(data) != info['patched_size'] or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError('Invalid delta output length or compressed stream')
    result = _xor(data, original)
    if digest(result).hex() != info['patched_sha256']:
        raise ValueError('Patched entry fingerprint does not match')
    return result
