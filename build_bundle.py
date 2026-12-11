"""Build a generic source-bound mod bundle; requires your own original game data.

Only manifest.json and compressed binary deltas are emitted. No raw assets or
archives are copied into the bundle. Run through Python or the port --script role.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import delta
from psarc import Archive
from patcher import relative, inside, write_json, load_manifest, verify_source

def build_bundle(game, replacements_path, output, mod_id, name, version, audit_path=None, progress=print):
    game, replacements_path, output = Path(game).resolve(), Path(replacements_path).resolve(), Path(output).resolve()
    mapping = json.loads(replacements_path.read_text(encoding='utf-8-sig'))
    expected = {}
    if audit_path:
        audit = json.loads(Path(audit_path).read_text(encoding='utf-8-sig'))
        expected = {(x['archive'], x['entry']): x for x in audit['assets']}
    plan, archives = [], {}
    for archive, entries in mapping.items():
        arc = archives[archive] = Archive(game / 'arc' / archive)
        for entry, file in entries.items():
            relative(entry)
            source = arc.read(entry)
            target = inside(replacements_path.parent, file).read_bytes()
            pre_hash, post_hash = hashlib.sha256(source).hexdigest(), hashlib.sha256(target).hexdigest()
            if expected:
                e = expected[archive, entry]
                if (len(source), pre_hash, len(target), post_hash) != (e['original_bytes'], e['original_sha256'], e['released_v2o_bytes'], e['released_v2o_sha256']):
                    raise ValueError('Build inputs disagree with audited assets: ' + entry)
            plan.append((archive, entry, file, len(source), pre_hash, len(target), post_hash))
    if expected and len(plan) != len(expected):
        raise ValueError('Audited asset count mismatch')
    destination = output / 'deltas'
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError('The output deltas folder must be empty')
    destination.mkdir(parents=True, exist_ok=True)
    assets = []
    for i, (archive, entry, file, pre_size, pre_hash, post_size, post_hash) in enumerate(plan, 1):
        progress(f'Building delta {i}/{len(plan)}: {archive}:{entry}')
        pre = archives[archive].read(entry)
        post = inside(replacements_path.parent, file).read_bytes()
        patch = delta.build(pre, post)
        if delta.apply(pre, patch) != post:
            raise ValueError('Delta self-check failed')
        rel = f'deltas/{i:03d}.gmdelta'
        target = output / rel
        target.write_bytes(patch)
        assets.append({'archive': archive, 'entry': entry,
                       'original': {'bytes': pre_size, 'sha256': pre_hash},
                       'patched': {'bytes': post_size, 'sha256': post_hash},
                       'delta': {'file': rel, 'bytes': len(patch), 'sha256': hashlib.sha256(patch).hexdigest()}})
    manifest = {'schema': 1, 'id': mod_id, 'name': name, 'version': version,
                'delta_format': delta.FORMAT,
                'game': {'title_id': 'CUSA01113', 'app_version': '01.00', 'required_files': ['eboot.bin'],
                         'compatibility': 'All selected original resource fingerprints must match; whole-archive and executable hashes are not required.'},
                'tested_port': {'repository': 'LucaPazienza/gravityrush_pc', 'release': '0.1.15'},
                'assets': assets}
    write_json(output / 'manifest.json', manifest)
    verify_source(game, load_manifest(output / 'manifest.json'), output, progress)
    return manifest

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--game', required=True); p.add_argument('--replacements', required=True)
    p.add_argument('--output', required=True); p.add_argument('--id', required=True)
    p.add_argument('--name', required=True); p.add_argument('--version', required=True)
    p.add_argument('--audit', help='Optional local audited asset fingerprints; never copied into the bundle')
    a = p.parse_args()
    result = build_bundle(a.game, a.replacements, a.output, a.id, a.name, a.version, a.audit)
    print(json.dumps({'status': 'built_and_all_delta_reconstructions_verified', 'assets': len(result['assets']),
                      'delta_bytes': sum(x['delta']['bytes'] for x in result['assets'])}, indent=2))

if __name__ == '__main__':
    main()
