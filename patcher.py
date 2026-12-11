"""Portable, source-validated PSARC mod installer. Python standard library only."""
from __future__ import annotations
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import queue
import re
import shutil
import stat
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import delta
from psarc import Archive, repack

STATE = '.maid-mod'
EXCLUDED = {'user', 'savedata', 'saves', 'save', 'out', 'cache', 'logs', 'mods', '.git', STATE}
EXCLUDED_FILES = {'gravityrush.ini', 'gow3.ini', 'settings.json', 'mods.json', 'patches.json', 'last_run.log'}

def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        while chunk := f.read(4 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()

def relative(value):
    if not isinstance(value, str) or not value or '\\' in value or ':' in value or '\0' in value:
        raise ValueError('Invalid relative path')
    p = PurePosixPath(value)
    if p.is_absolute() or any(x in ('', '.', '..') for x in value.split('/')):
        raise ValueError('Unsafe relative path: ' + value)
    return p

def linked(path):
    p = Path(path)
    return p.is_symlink() or bool(getattr(p, 'is_junction', lambda: False)()) or bool(
        getattr(p.lstat(), 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))

def inside(root, value):
    p = Path(root).joinpath(*relative(value).parts)
    if not p.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError('Path escapes its managed directory')
    return p

def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    os.replace(temporary, path)

def load_manifest(path):
    path = Path(path).resolve()
    m = json.loads(path.read_text(encoding='utf-8-sig'))
    if m.get('schema') != 1 or m.get('delta_format') != delta.FORMAT:
        raise ValueError('Unsupported mod manifest schema or delta format')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', m.get('id', '')) or not isinstance(m.get('version'), str):
        raise ValueError('Invalid mod identity')
    assets = m.get('assets')
    if not isinstance(assets, list) or not assets:
        raise ValueError('Manifest has no assets')
    seen = set()
    for a in assets:
        archive = a.get('archive', '')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+\.psarc', archive):
            raise ValueError('Unsafe archive filename')
        relative(a['entry'])
        if (archive, a['entry']) in seen:
            raise ValueError('Duplicate asset')
        seen.add((archive, a['entry']))
        for role in ('original', 'patched', 'delta'):
            item = a[role]
            if type(item.get('bytes')) is not int or not 0 <= item['bytes'] <= delta.MAX_ASSET:
                raise ValueError('Invalid asset size')
            if not re.fullmatch('[0-9a-f]{64}', item.get('sha256', '')):
                raise ValueError('Invalid asset hash')
        inside(path.parent, a['delta']['file'])
    return m

def verify_source(source, manifest, bundle, progress=lambda text: None):
    source, bundle = Path(source).resolve(), Path(bundle).resolve()
    if not source.is_dir() or linked(source):
        raise ValueError('Choose an ordinary unpacked game folder')
    if (source / STATE / 'receipt.json').exists():
        raise ValueError('Choose the clean original game folder, not an existing mod copy')
    for name in manifest.get('game', {}).get('required_files', []):
        if not inside(source, name).is_file():
            raise ValueError('Required game file is missing: ' + name)
    archives = {}
    results = []
    for n, a in enumerate(manifest['assets'], 1):
        progress(f'Validating original asset {n}/{len(manifest["assets"])}: {a["entry"]}')
        path = inside(source, 'arc/' + a['archive'])
        if not path.is_file() or linked(path):
            raise ValueError('Missing or linked source archive: ' + a['archive'])
        arc = archives.setdefault(a['archive'], Archive(path)) if a['archive'] not in archives else archives[a['archive']]
        if a['entry'] not in arc.by_name:
            raise ValueError('Original resource is missing: ' + a['entry'])
        pre = arc.read(a['entry'])
        if len(pre) != a['original']['bytes'] or hashlib.sha256(pre).hexdigest() != a['original']['sha256']:
            raise ValueError('Original asset mismatch: ' + a['entry'] + '\nUse a clean compatible game dump; no files were patched.')
        patch_path = inside(bundle, a['delta']['file'])
        if not patch_path.is_file() or patch_path.stat().st_size != a['delta']['bytes'] or file_hash(patch_path) != a['delta']['sha256']:
            raise ValueError('Release delta is missing or corrupt: ' + a['delta']['file'])
        info = delta.inspect(patch_path.read_bytes())
        if (info['original_size'], info['patched_size'], info['original_sha256'], info['patched_sha256']) != (
                a['original']['bytes'], a['patched']['bytes'], a['original']['sha256'], a['patched']['sha256']):
            raise ValueError('Delta header disagrees with manifest')
        results.append({'archive': a['archive'], 'entry': a['entry'], 'verified': True})
    return results

def reconstruct(source, manifest, bundle, output, progress=lambda text: None):
    """Reconstruct and verify assets to a new private staging directory."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    archives, replacements = {}, {}
    for n, a in enumerate(manifest['assets'], 1):
        progress(f'Reconstructing asset {n}/{len(manifest["assets"])}: {a["entry"]}')
        arc = archives.get(a['archive'])
        if arc is None:
            arc = archives[a['archive']] = Archive(Path(source) / 'arc' / a['archive'])
        result = delta.apply(arc.read(a['entry']), inside(bundle, a['delta']['file']).read_bytes())
        if len(result) != a['patched']['bytes'] or hashlib.sha256(result).hexdigest() != a['patched']['sha256']:
            raise ValueError('Reconstructed asset does not match manifest')
        target = output / f'{n:03d}.asset'
        target.write_bytes(result)
        replacements.setdefault(a['archive'], {})[a['entry']] = target
    return replacements

def _copy_game(source, stage, changed_archives, hardlinks):
    managed = []
    for base, dirs, files in os.walk(source, followlinks=False):
        base = Path(base)
        if base == source:
            dirs[:] = [x for x in dirs if x.casefold() not in EXCLUDED]
        for name in list(dirs):
            if linked(base / name):
                raise ValueError('Linked source directory is unsupported: ' + str(base / name))
        for name in files:
            src = base / name
            rel = src.relative_to(source)
            if rel.parts[0].casefold() in EXCLUDED or (len(rel.parts) == 1 and name.casefold() in EXCLUDED_FILES):
                continue
            if rel.as_posix() in {'arc/' + x for x in changed_archives}:
                continue
            if linked(src) or not src.is_file():
                raise ValueError('Only ordinary game files may be copied')
            dest = stage / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            safe_asset = rel.parts[0].casefold() in {'arc', 'sce_sys', 'sce_module'} or rel.as_posix() == 'eboot.bin'
            mode = 'copy'
            if hardlinks and safe_asset:
                try:
                    os.link(src, dest)
                    mode = 'hardlink'
                except OSError:
                    shutil.copy2(src, dest)
            else:
                shutil.copy2(src, dest)
            managed.append({'path': rel.as_posix(), 'sha256': file_hash(dest), 'mode': mode})
    return managed

def install(source, destination, manifest_path=HERE / 'manifest.json', *, port=None,
            hardlinks=True, progress=lambda text: None, checkpoint=lambda step: None):
    manifest_path = Path(manifest_path).resolve()
    manifest = load_manifest(manifest_path)
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if port is not None and (not str(port) or not (Path(port).resolve() / 'Gravity Rush Launcher.exe').is_file()):
        raise ValueError('Choose the existing PC port folder containing Gravity Rush Launcher.exe')
    if destination == source or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError('Original and patched folders must be separate, non-nested folders')
    if destination.exists() or destination == destination.parent:
        raise ValueError('Choose a new, empty destination folder name')
    verify_source(source, manifest, manifest_path.parent, progress)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Conservative full-copy budget also covers cross-volume/denied-hardlink
    # fallback for future bundles that replace only one of several archives.
    required = 0
    for base, dirs, files in os.walk(source, followlinks=False):
        if Path(base) == source:
            dirs[:] = [x for x in dirs if x.casefold() not in EXCLUDED]
        for name in files:
            p = Path(base) / name
            if Path(base) == source and name.casefold() in EXCLUDED_FILES:
                continue
            if not linked(p):
                required += p.stat().st_size
    required += sum(a['patched']['bytes'] for a in manifest['assets']) + 256 * 1024 * 1024
    if shutil.disk_usage(destination.parent).free < required:
        raise ValueError(f'Not enough free space. Allow approximately {required // (1024**3) + 1} GB.')
    token = os.urandom(16).hex()
    stage = destination.parent / ('.' + destination.name + '.build-' + token)
    stage.mkdir()
    marker = stage / STATE / 'build.json'
    write_json(marker, {'token': token, 'mod_id': manifest['id']})
    try:
        managed = _copy_game(source, stage, {a['archive'] for a in manifest['assets']}, hardlinks)
        checkpoint('after_copy')
        assets = stage / STATE / 'assets'
        replacements = reconstruct(source, manifest, manifest_path.parent, assets, progress)
        for name, entries in replacements.items():
            progress('Rebuilding and verifying archive: ' + name)
            dest = stage / 'arc' / name
            repack(source / 'arc' / name, dest, entries, verify=True)
            managed.append({'path': 'arc/' + name, 'sha256': file_hash(dest), 'mode': 'rebuilt'})
            checkpoint('after_archive:' + name)
        shutil.rmtree(assets)
        tools = stage / STATE / 'tools'
        tools.mkdir()
        for name in ('patcher.py', 'psarc.py', 'delta.py'):
            target = tools / name
            shutil.copy2(HERE / name, target)
            managed.append({'path': target.relative_to(stage).as_posix(), 'sha256': file_hash(target), 'mode': 'tool'})
        shutil.copy2(manifest_path, tools / 'manifest.json')
        managed.append({'path': (tools / 'manifest.json').relative_to(stage).as_posix(), 'sha256': file_hash(tools / 'manifest.json'), 'mode': 'manifest'})
        managed.append({'path': marker.relative_to(stage).as_posix(), 'sha256': file_hash(marker), 'mode': 'marker'})
        if port:
            exe = Path(port).resolve() / 'Gravity Rush Launcher.exe'
            if not exe.is_file():
                raise ValueError('Selected port folder has no Gravity Rush Launcher.exe')
            command = '@echo off\nchcp 65001 >nul\nsetlocal DisableDelayedExpansion\n"' + str(exe).replace('%', '%%') + '" --script "%~dp0.maid-mod\\tools\\patcher.py" --launch "%~dp0."\nif errorlevel 1 pause\n'
            (stage / 'Play Maid HD Mod.cmd').write_text(command, encoding='utf-8')
            managed.append({'path': 'Play Maid HD Mod.cmd', 'sha256': file_hash(stage / 'Play Maid HD Mod.cmd'), 'mode': 'launcher'})
        for item in managed:
            info = inside(stage, item['path']).stat()
            item.update(bytes=info.st_size, mtime_ns=info.st_mtime_ns)
        receipt = {'schema': 1, 'status': 'verified', 'mod_id': manifest['id'], 'version': manifest['version'],
                   'source_game': str(source), 'port': str(Path(port).resolve()) if port else '',
                   'token': token, 'managed': managed, 'assets': manifest['assets']}
        write_json(stage / STATE / 'receipt.json', receipt)
        checkpoint('before_commit')
        if destination.exists():
            raise FileExistsError('Destination appeared while the mod was being built')
        os.rename(stage, destination)
        progress('Installation complete: ' + str(destination))
        return receipt
    except BaseException:
        # Delete only the exact private build tree created by this call.
        if stage.is_dir() and not linked(stage) and stage.parent.resolve() == destination.parent.resolve():
            if marker.is_file() and json.loads(marker.read_text())['token'] == token:
                shutil.rmtree(stage)
        raise

def read_receipt(target):
    target = Path(target).resolve()
    receipt = json.loads((target / STATE / 'receipt.json').read_text(encoding='utf-8'))
    marker = json.loads((target / STATE / 'build.json').read_text(encoding='utf-8'))
    if receipt.get('schema') != 1 or receipt.get('token') != marker.get('token') or receipt.get('mod_id') != marker.get('mod_id'):
        raise ValueError('Invalid isolated-install receipt')
    if target == Path(receipt['source_game']).resolve():
        raise ValueError('Refusing to operate on the original game folder')
    for entry in receipt['managed']:
        inside(target, entry['path'])
    return receipt

def verify_install(target, *, quick=False):
    target = Path(target).resolve()
    receipt = read_receipt(target)
    bad = []
    for item in receipt['managed']:
        path = inside(target, item['path'])
        if not path.is_file() or linked(path):
            bad.append(item['path'])
            continue
        info = path.stat()
        if quick and (info.st_size, info.st_mtime_ns) == (item.get('bytes'), item.get('mtime_ns')):
            continue
        if file_hash(path) != item['sha256']:
            bad.append(item['path'])
    if bad:
        raise ValueError('Installed files were modified or removed: ' + ', '.join(bad[:8]))
    return {'status': 'verified', 'mod_id': receipt['mod_id'], 'version': receipt['version'],
            'verification': 'metadata fast path; SHA256 on changed metadata' if quick else 'all managed file SHA256 hashes'}

def uninstall(target, *, check_running=True):
    """Remove only receipt-listed files that still match their installed hashes."""
    target = Path(target).resolve()
    receipt = read_receipt(target)
    if check_running:
        require_game_closed()
    removed, preserved = [], []
    # Validate all paths before the first mutation.
    paths = [(x, inside(target, x['path'])) for x in receipt['managed']]
    for entry, path in paths:
        if path.exists() and not linked(path) and path.is_file() and file_hash(path) == entry['sha256']:
            path.unlink()
            removed.append(entry['path'])
        elif path.exists():
            preserved.append(entry['path'])
    (target / STATE / 'receipt.json').unlink()
    for base, dirs, files in os.walk(target, topdown=False, followlinks=False):
        try:
            Path(base).rmdir()
        except OSError:
            pass
    return {'status': 'uninstalled', 'removed_files': len(removed), 'modified_files_preserved': preserved,
            'note': 'Original game, external saves/settings, and unlisted or modified files were not deleted.'}

def launcher_settings():
    path = Path(os.environ.get('APPDATA') or Path.home()) / 'gravityrush-launcher' / 'settings.json'
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}

def local_choices():
    root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'GravityRushMods' / 'maid-hd'
    return root / 'choices.json'

def runtime_is_running():
    """Read-only Win32 process snapshot; no shell command or game control."""
    if os.name != 'nt':
        return False
    from ctypes import wintypes
    class ProcessEntry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                    ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG),
                    ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    entry = ProcessEntry(); entry.dwSize = ctypes.sizeof(entry)
    try:
        available = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while available:
            if entry.szExeFile.casefold() == 'gravityrush-runtime.exe':
                return True
            available = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        error = ctypes.get_last_error()
        if error not in (0, 18):
            raise ctypes.WinError(error)
        return False
    finally:
        kernel.CloseHandle(snapshot)

def require_game_closed():
    if runtime_is_running():
        raise RuntimeError('Save and close Gravity Rush before launching or uninstalling this copy.')

def prepare_launch(target):
    """Prepare an isolated profile without starting any executable."""
    target = Path(target).resolve()
    verify_install(target, quick=True)
    receipt = read_receipt(target)
    port = Path(receipt['port']).resolve()
    settings = launcher_settings()
    original_data = Path(os.environ.get('GOW3_DATA_DIR') or port).resolve()
    # Blank user_dir has a different meaning after DATA_DIR is redirected.
    # Resolve it against the ORIGINAL port before preparing isolated settings.
    configured_user = settings.get('user_dir') or os.environ.get('GOW3_USER_DIR') or str(original_data / 'user')
    user = Path(configured_user)
    if not user.is_absolute():
        user = port / user
    user = user.resolve()
    runtime = target / STATE / 'runtime'
    runtime.mkdir(exist_ok=True)
    config = runtime / 'gravityrush.ini'
    original_config = Path(os.environ.get('GOW3_CONFIG') or original_data / 'gravityrush.ini')
    if not config.exists() and original_config.is_file():
        shutil.copy2(original_config, config)
    for key, default in (('mods_dir', 'mods'), ('patches_dir', 'patches')):
        value = Path(settings.get(key) or original_data / default)
        if not value.is_absolute():
            value = port / value
        settings[key] = str(value.resolve())
    # The native --play role resets these config paths to DATA_DIR, so copy
    # original selection/order files once instead of silently dropping them.
    for name in ('mods.json', 'patches.json', 'mods_presets.json'):
        original = original_data / name
        destination = runtime / name
        if original.is_file() and not destination.exists():
            shutil.copy2(original, destination)
    settings.update(game_dir=str(target), user_dir=str(user))
    appdata = runtime / 'appdata'
    write_json(appdata / 'gravityrush-launcher' / 'settings.json', settings)
    env = dict(os.environ)
    env.update(APPDATA=str(appdata), GOW3_GAME_DIR=str(target), GOW3_DATA_DIR=str(runtime),
               GOW3_CONFIG=str(config), GOW3_USER_DIR=str(user))
    return [str(port / 'Gravity Rush Launcher.exe'), '--play'], port, env

def launch(target):
    require_game_closed()
    command, port, env = prepare_launch(target)
    return subprocess.call(command, cwd=port, env=env)

def gui(manifest_path):
    import tkinter as tk
    root = tk.Tk()
    root.title('Maid HD Mod Installer')
    root.geometry('900x580')
    manifest = load_manifest(manifest_path)
    defaults = launcher_settings()
    choices = json.loads(local_choices().read_text()) if local_choices().is_file() else {}
    source = tk.StringVar(value=choices.get('source') or defaults.get('game_dir', ''))
    port = tk.StringVar(value=os.environ.get('MAID_MOD_PORT_DIR') or choices.get('port', ''))
    target = tk.StringVar(value=choices.get('target', ''))
    if not target.get() and source.get():
        p = Path(source.get()); target.set(str(p.with_name(p.name + '-maid-hd-' + manifest['version'])))
    # The supported port bundles base tkinter, but not every optional Python
    # Tk submodule (notably ttk). Use base widgets and Tk's native dialogs.
    def dialog(kind, title, message):
        return str(root.tk.call('tk_messageBox', '-parent', root._w,
                                '-type', 'yesno' if kind == 'question' else 'ok',
                                '-icon', kind, '-title', title, '-message', message))
    tk.Label(root, text=manifest.get('name', manifest['id']) + '  ' + manifest['version'], font=('Segoe UI', 16)).pack(anchor='w', padx=16, pady=12)
    tk.Label(root, text='Build a separate patched game copy. Your original game and save directory stay in place.').pack(anchor='w', padx=16)
    for label, variable in [('Original game folder', source), ('New patched game folder', target), ('Existing PC port folder', port)]:
        row = tk.Frame(root); row.pack(fill='x', padx=16, pady=7)
        tk.Label(row, text=label, width=24).pack(side='left')
        tk.Entry(row, textvariable=variable).pack(side='left', fill='x', expand=True)
        def browse(v=variable):
            selected = str(root.tk.call('tk_chooseDirectory', '-parent', root._w, '-mustexist', '1'))
            if selected:
                if v is target:
                    v.set(str(Path(selected) / ('GravityRush-Maid-HD-' + manifest['version'])))
                else:
                    v.set(selected)
        tk.Button(row, text='Choose parent' if variable is target else 'Browse', command=browse).pack(side='left', padx=6)
    text = tk.Text(root, height=15, wrap='word'); text.pack(fill='both', expand=True, padx=16, pady=8)
    events = queue.Queue(); buttons = []; busy = [False]
    def log(value): events.put(('log', str(value)))
    def task(fn):
        busy[0] = True
        for b in buttons: b.configure(state='disabled')
        def work():
            try: events.put(('done', fn()))
            except Exception as error: events.put(('error', str(error)))
        threading.Thread(target=work, daemon=True).start()
    def do_install():
        s, t, p = source.get(), target.get(), port.get()
        write_json(local_choices(), {'source': s, 'target': t, 'port': p})
        task(lambda: install(s, t, manifest_path, port=p, progress=log))
    def do_uninstall():
        if dialog('question', 'Remove isolated mod', 'Remove only managed mod files from the selected patched folder? Unlisted/modified files and external saves are kept.') == 'yes':
            t = target.get()
            task(lambda: uninstall(t))
    row = tk.Frame(root); row.pack(padx=16, pady=10)
    def do_verify():
        s = source.get()
        task(lambda: verify_source(s, manifest, Path(manifest_path).parent, log))
    def do_launch():
        t = target.get()
        task(lambda: launch(t))
    def do_verify_install():
        t = target.get()
        log('Verifying every managed installed file SHA256; large archives can take a while.')
        task(lambda: verify_install(t))
    actions = [('Verify source', do_verify),
               ('Install isolated copy', do_install), ('Verify installed', do_verify_install), ('Launch mod', do_launch),
               ('Uninstall isolated copy', do_uninstall)]
    for label, command in actions:
        b = tk.Button(row, text=label, command=command); b.pack(side='left', padx=4); buttons.append(b)
    def poll():
        try:
            while True:
                kind, value = events.get_nowait()
                text.insert('end', (value if kind != 'done' else 'Operation completed successfully.') + '\n'); text.see('end')
                if kind in ('done', 'error'):
                    busy[0] = False
                    for b in buttons: b.configure(state='normal')
                    if kind == 'error': dialog('error', 'Maid HD Mod', value)
        except queue.Empty: pass
        root.after(100, poll)
    def close():
        if busy[0]:
            dialog('info', 'Operation running', 'Keep this window open until the current operation finishes. Your original game is not being changed.')
        else:
            root.destroy()
    root.protocol('WM_DELETE_WINDOW', close)
    poll(); root.mainloop()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest', default=str(HERE / 'manifest.json'))
    p.add_argument('--gui', action='store_true'); p.add_argument('--launch'); p.add_argument('--uninstall')
    sub = p.add_subparsers(dest='command')
    v = sub.add_parser('verify'); v.add_argument('source')
    i = sub.add_parser('install'); i.add_argument('source'); i.add_argument('destination'); i.add_argument('--port'); i.add_argument('--copy-all', action='store_true')
    s = sub.add_parser('status'); s.add_argument('target')
    a = p.parse_args()
    if a.launch: return launch(a.launch)
    if a.uninstall: print(json.dumps(uninstall(a.uninstall), indent=2)); return 0
    if a.command == 'status': print(json.dumps(verify_install(a.target), indent=2)); return 0
    if a.command == 'verify': print(json.dumps(verify_source(a.source, load_manifest(a.manifest), Path(a.manifest).parent, print), indent=2)); return 0
    if a.command == 'install': install(a.source, a.destination, a.manifest, port=a.port, hardlinks=not a.copy_all, progress=print); return 0
    gui(a.manifest); return 0

if __name__ == '__main__':
    try: sys.exit(main())
    except Exception as error:
        print(str(error), file=sys.stderr)
        if os.name == 'nt' and getattr(sys, 'frozen', False):
            ctypes.windll.user32.MessageBoxW(None, str(error), 'Maid HD Mod', 0x10)
        sys.exit(1)
