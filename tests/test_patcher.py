"""Independent synthetic fixtures; no game files, processes or network required.

Run: python -m unittest discover -s tests -v
"""
from pathlib import Path
import hashlib
import json
import os
import random
import struct
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import delta
import patcher
import psarc


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture_archive(path, contents, block_size=64, extra=b'fixture'):
    """Write a tiny PSARC independently, including raw and compressed blocks."""
    names = list(contents)
    blobs = ['\n'.join(names).encode()] + [contents[name] for name in names]
    stored, lengths, starts = [], [], []
    for blob in blobs:
        starts.append(len(lengths))
        pieces = []
        for offset in range(0, len(blob), block_size):
            raw = blob[offset:offset + block_size]
            compressed = zlib.compress(raw, 6)
            encoded = compressed if len(compressed) < len(raw) else raw
            pieces.append(encoded)
            lengths.append(0 if len(encoded) == block_size else len(encoded))
        stored.append(b''.join(pieces))
    width = max(1, ((block_size - 1).bit_length() + 7) // 8)
    entry_size = 30 + len(extra)
    toc_size = psarc.HEADER.size + len(blobs) * entry_size + len(lengths) * width
    header = psarc.HEADER.pack(b'PSAR', 0x10004, b'zlib', toc_size, entry_size, len(blobs), block_size, 0)
    entries, offset = [], toc_size
    for i, (blob, encoded) in enumerate(zip(blobs, stored)):
        digest = bytes(16) if i == 0 else hashlib.md5(names[i - 1].encode()).digest()
        entries.append(digest + starts[i].to_bytes(4, 'big') + len(blob).to_bytes(5, 'big') + offset.to_bytes(5, 'big') + extra)
        offset += len(encoded)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + b''.join(entries) + b''.join(n.to_bytes(width, 'big') for n in lengths) + b''.join(stored))


def stored_entry(archive, name):
    entry = archive.entries[archive.by_name[name]]
    with archive.path.open('rb') as f:
        f.seek(entry.offset)
        return f.read(archive.stored_size(entry))


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='fixture-', dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / 'original'
        self.source.mkdir()
        self.bundle = self.base / 'bundle'
        self.bundle.mkdir()
        self.target = self.base / 'modded'
        self.original = b'original asset\0' * 40
        self.patched = b'replacement asset\0' * 81 + bytes(range(251))
        self.untouched = random.Random(17).randbytes(773)
        fixture_archive(self.source / 'arc/changed.psarc', {'models/change.bin': self.original, 'unchanged.bin': self.untouched, 'empty.bin': b''})
        fixture_archive(self.source / 'arc/immutable.psarc', {'immutable.bin': self.untouched})
        (self.source / 'bin').mkdir()
        (self.source / 'bin/runtime.dll').write_bytes(b'fixture runtime, never executed')
        (self.source / 'user/savedata').mkdir(parents=True)
        (self.source / 'user/savedata/personal-save.bin').write_bytes(b'personal source save')
        (self.source / 'gravityrush.ini').write_text('personal source settings')
        self.patch = delta.build(self.original, self.patched)
        (self.bundle / 'change.gmdelta').write_bytes(self.patch)
        self.manifest = {'schema': 1, 'id': 'fixture-mod', 'version': '1.0.0', 'delta_format': delta.FORMAT,
                         'game': {'required_files': ['bin/runtime.dll']},
                         'assets': [{'archive': 'changed.psarc', 'entry': 'models/change.bin',
                                     'original': {'bytes': len(self.original), 'sha256': sha(self.original)},
                                     'patched': {'bytes': len(self.patched), 'sha256': sha(self.patched)},
                                     'delta': {'file': 'change.gmdelta', 'bytes': len(self.patch), 'sha256': sha(self.patch)}}]}
        self.manifest_path = self.bundle / 'manifest.json'
        self.save_manifest()
        self.source_snapshot = self.snapshot(self.source)

    def save_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest), encoding='utf-8')

    @staticmethod
    def snapshot(root):
        return {p.relative_to(root).as_posix(): sha(p.read_bytes()) for p in root.rglob('*') if p.is_file()}

    def install(self, **options):
        return patcher.install(self.source, self.target, self.manifest_path, **options)

    def assert_original_intact(self):
        self.assertEqual(self.snapshot(self.source), self.source_snapshot)

    def assert_no_stage(self):
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.base.glob('.modded.build-*')))

    def test_delta_roundtrip_growth_shrink_and_empty(self):
        for target in (self.patched, b'x', b'', self.original):
            with self.subTest(size=len(target)):
                blob = delta.build(self.original, target)
                self.assertEqual(delta.apply(self.original, blob), target)
        self.assertEqual(delta.apply(b'', delta.build(b'', b'')), b'')

    def test_delta_rejects_wrong_source_corruption_and_forged_hash(self):
        with self.assertRaises(ValueError):
            delta.apply(self.original[:-1] + b'!', self.patch)
        for blob in (self.patch[:-1], self.patch + b'trailing', b'bad header'):
            with self.subTest(length=len(blob)), self.assertRaises(ValueError):
                delta.apply(self.original, blob)
        damaged = bytearray(self.patch)
        damaged[-4] ^= 0x55
        with self.assertRaises(ValueError):
            delta.apply(self.original, damaged)
        forged = bytearray(self.patch)
        forged[56] ^= 1  # Patched fingerprint, independently of compressed CRC.
        with self.assertRaises(ValueError):
            delta.apply(self.original, forged)

    def test_delta_rejects_extra_zlib_stream_with_valid_declared_length(self):
        fields = list(delta.HEADER.unpack_from(self.patch))
        payload = self.patch[delta.HEADER.size:] + zlib.compress(b'unwanted')
        fields[-1] = len(payload)
        with self.assertRaises(ValueError):
            delta.apply(self.original, delta.HEADER.pack(*fields) + payload)

    def test_psarc_repack_preserves_unmodified_stored_bytes_and_metadata(self):
        source = psarc.Archive(self.source / 'arc/changed.psarc')
        destination = self.base / 'repacked.psarc'
        psarc.repack(source.path, destination, {'models/change.bin': self.patched}, verify=True)
        output = psarc.Archive(destination)
        self.assertEqual(output.read('models/change.bin'), self.patched)
        self.assertEqual(output.read('unchanged.bin'), self.untouched)
        self.assertEqual(output.read('empty.bin'), b'')
        self.assertEqual(output.names, source.names)
        for name in ('unchanged.bin', 'empty.bin'):
            self.assertEqual(stored_entry(output, name), stored_entry(source, name))
        self.assertEqual([(e.digest, e.extra) for e in output.entries], [(e.digest, e.extra) for e in source.entries])
        self.assert_original_intact()

    def test_psarc_rejects_same_output_and_unknown_resource(self):
        source = self.source / 'arc/changed.psarc'
        with self.assertRaises((ValueError, FileExistsError)):
            psarc.repack(source, source, {'models/change.bin': self.patched})
        with self.assertRaises((ValueError, KeyError)):
            psarc.repack(source, self.base / 'bad.psarc', {'missing.bin': b'bad'})
        self.assert_original_intact()

    def test_psarc_noop_roundtrip_is_byte_exact(self):
        source = self.source / 'arc/changed.psarc'
        output = self.base / 'noop.psarc'
        psarc.repack(source, output, {}, verify=True)
        self.assertEqual(output.read_bytes(), source.read_bytes())

    def test_psarc_rejects_output_hardlinked_to_source_even_with_overwrite(self):
        source = self.source / 'arc/changed.psarc'
        output = self.base / 'source-alias.psarc'
        try:
            os.link(source, output)
        except OSError:
            self.skipTest('Filesystem does not support hardlinks')
        with self.assertRaises(ValueError):
            psarc.repack(source, output, {'models/change.bin': self.patched}, overwrite=True)
        self.assertEqual(source.read_bytes(), output.read_bytes())
        self.assert_original_intact()

    def test_wrong_preimage_rejected_before_destination_creation(self):
        self.manifest['assets'][0]['original']['sha256'] = '0' * 64
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'Original asset mismatch'):
            self.install()
        self.assert_no_stage()
        self.assert_original_intact()

    def test_corrupt_bundle_rejected_before_destination_creation(self):
        (self.bundle / 'change.gmdelta').write_bytes(self.patch[:-1] + b'!')
        with self.assertRaisesRegex(ValueError, 'missing or corrupt'):
            self.install()
        self.assert_no_stage()
        self.assert_original_intact()

    def test_manifest_rejects_traversal_and_duplicates(self):
        for field, value in (('entry', '../escape'), ('archive', '../bad.psarc')):
            with self.subTest(field=field):
                original = self.manifest['assets'][0][field]
                self.manifest['assets'][0][field] = value
                self.save_manifest()
                with self.assertRaises(ValueError):
                    patcher.load_manifest(self.manifest_path)
                self.manifest['assets'][0][field] = original
        self.manifest['assets'][0]['delta']['file'] = '../escape.gmdelta'
        self.save_manifest()
        with self.assertRaises(ValueError):
            patcher.load_manifest(self.manifest_path)
        self.manifest['assets'][0]['delta']['file'] = 'change.gmdelta'
        self.manifest['assets'].append(dict(self.manifest['assets'][0]))
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            patcher.load_manifest(self.manifest_path)
        self.assert_no_stage()

    def test_install_isolated_copy_preserves_original_and_excludes_personal_data(self):
        self.install(hardlinks=False)
        self.assertEqual(patcher.verify_install(self.target)['status'], 'verified')
        self.assertEqual(psarc.Archive(self.target / 'arc/changed.psarc').read('models/change.bin'), self.patched)
        self.assertFalse((self.target / 'user').exists())
        self.assertFalse((self.target / 'gravityrush.ini').exists())
        self.assert_original_intact()

    def test_hardlinks_are_only_for_unchanged_assets_and_are_never_rewritten(self):
        self.install(hardlinks=True)
        self.assertFalse(os.path.samefile(self.source / 'arc/changed.psarc', self.target / 'arc/changed.psarc'))
        self.assertFalse(os.path.samefile(self.source / 'bin/runtime.dll', self.target / 'bin/runtime.dll'))
        receipt = patcher.read_receipt(self.target)
        immutable = next(x for x in receipt['managed'] if x['path'] == 'arc/immutable.psarc')
        if immutable['mode'] == 'hardlink':
            self.assertTrue(os.path.samefile(self.source / 'arc/immutable.psarc', self.target / 'arc/immutable.psarc'))
        self.assertEqual(self.target.joinpath('arc/immutable.psarc').read_bytes(), self.source.joinpath('arc/immutable.psarc').read_bytes())
        patcher.uninstall(self.target)
        self.assert_original_intact()

    def test_transaction_rolls_back_after_copy_after_archive_and_before_commit(self):
        for step in ('after_copy', 'after_archive:changed.psarc', 'before_commit'):
            with self.subTest(step=step):
                def fail(current):
                    if current == step:
                        raise RuntimeError('fixture interruption')
                with self.assertRaisesRegex(RuntimeError, 'fixture interruption'):
                    self.install(checkpoint=fail)
                self.assert_no_stage()
                self.assert_original_intact()

    def test_nested_or_existing_destination_rejected_without_mutation(self):
        for target in (self.source, self.source / 'child', self.base):
            with self.subTest(target=target.name), self.assertRaises(ValueError):
                patcher.install(self.source, target, self.manifest_path)
        self.target.mkdir()
        (self.target / 'keep.txt').write_text('recipient data')
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((self.target / 'keep.txt').read_text(), 'recipient data')
        self.assert_original_intact()

    def test_recipient_destination_appearing_during_build_is_preserved(self):
        def race(step):
            if step == 'before_commit':
                self.target.mkdir()
                (self.target / 'recipient.txt').write_text('appeared during build')
        with self.assertRaises(FileExistsError):
            self.install(checkpoint=race)
        self.assertEqual((self.target / 'recipient.txt').read_text(), 'appeared during build')
        self.assertFalse(list(self.base.glob('.modded.build-*')))
        self.assert_original_intact()

    def test_uninstall_keeps_new_saves_settings_and_modified_files(self):
        self.install(hardlinks=False)
        (self.target / 'user/savedata').mkdir(parents=True)
        (self.target / 'user/savedata/new-save.bin').write_bytes(b'recipient save')
        (self.target / 'gravityrush.ini').write_text('recipient settings')
        (self.target / 'bin/runtime.dll').write_bytes(b'modified by recipient')
        (self.target / 'notes.txt').write_text('recipient notes')
        result = patcher.uninstall(self.target)
        self.assertIn('bin/runtime.dll', result['modified_files_preserved'])
        self.assertEqual((self.target / 'bin/runtime.dll').read_bytes(), b'modified by recipient')
        self.assertEqual((self.target / 'user/savedata/new-save.bin').read_bytes(), b'recipient save')
        self.assertEqual((self.target / 'gravityrush.ini').read_text(), 'recipient settings')
        self.assertEqual((self.target / 'notes.txt').read_text(), 'recipient notes')
        self.assertFalse((self.target / 'arc/changed.psarc').exists())
        self.assert_original_intact()

    def test_uninstall_rejects_receipt_path_escape_before_deleting_anything(self):
        self.install(hardlinks=False)
        receipt_path = self.target / '.maid-mod/receipt.json'
        receipt = json.loads(receipt_path.read_text())
        receipt['managed'].append({'path': '../original/gravityrush.ini', 'sha256': self.source_snapshot['gravityrush.ini'], 'mode': 'copy'})
        receipt_path.write_text(json.dumps(receipt))
        snapshot = self.snapshot(self.target)
        with self.assertRaises(ValueError):
            patcher.uninstall(self.target)
        self.assertEqual(self.snapshot(self.target), snapshot)
        self.assert_original_intact()


if __name__ == '__main__':
    unittest.main()
