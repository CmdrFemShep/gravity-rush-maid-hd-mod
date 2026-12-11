# Mod bundle format

The installer replaces existing entries in zlib PSARC archives. The manifest is generic: another Gravity Rush mod can provide different entry deltas, an ID, a display name and a version. This does not add or remove archive entries, merge conflicting mods, or modify the original game folder in place.

## Files

- `manifest.json`: relative resource names, exact source/output fingerprints and delta fingerprints.
- `deltas/*.gmdelta`: source-bound binary deltas, not loadable game resources.
- `patcher.py`, `delta.py`, `psarc.py`: standard-library installer and reconstruction code.
- `Install.cmd`, `bootstrap.ps1`: Windows bootstrap using the player's existing PC-port launcher.
- `build_bundle.py`: optional authoring tool, requiring the author's own clean game data and modified resources.

The release does not contain original PSARCs, executable game data, saves, native-port binaries or raw replacement resources.

## Manifest schema 1

`id` is a filename-safe identifier. `version` and `name` identify the mod. `delta_format` is `grmdlt1-xor-zlib`. `assets` is a list with these fields:

| Field | Meaning |
| --- | --- |
| `archive` | Archive basename, for example `arc_0_ep_1_7.psarc`; read under the source game's `arc` folder. |
| `entry` | Exact existing PSARC entry name, using forward slashes. |
| `original.bytes`, `original.sha256` | Required decompressed original resource size and SHA256. |
| `patched.bytes`, `patched.sha256` | Exact reconstructed resource size and SHA256. |
| `delta.file` | Bundle-relative `.gmdelta` path. |
| `delta.bytes`, `delta.sha256` | Exact delta file size and SHA256. |

Duplicate entries, absolute paths, parent traversal and drive-qualified paths are rejected. The installer checks every selected original resource and every delta before creating its private build directory. Source archive recompression is acceptable if all selected original resources still match; a whole-archive or executable hash is not required.

## GRMDLT1 binary layout

The 96-byte header uses little-endian integers:

| Offset | Size | Value |
| --- | --- | --- |
| 0 | 8 | Magic `GRMDLT1` followed by a NUL byte. |
| 8 | 8 | Original resource byte length. |
| 16 | 8 | Reconstructed resource byte length. |
| 24 | 32 | Original resource SHA256, raw digest bytes. |
| 56 | 32 | Reconstructed resource SHA256, raw digest bytes. |
| 88 | 8 | Compressed payload byte length. |
| 96 | variable | One zlib stream containing the XOR difference. |

For output byte position `i`, the difference is `patched[i] XOR original[i % original_length]`. Reconstruction requires the exact original resource. The original is repeated when the output grows; no raw replacement resource is embedded as a standalone file. Empty-to-nonempty resource creation is unsupported. The reader checks the header, declared sizes, compressed-stream boundaries, source fingerprint and reconstructed fingerprint. It rejects trailing compressed streams and outputs larger than the declared size.

## Building another bundle

Prepare a replacements JSON that maps archive basenames to entry names and modified files. Modified-file paths are relative to that JSON. For example:

```json
{
  "arc_0_ep_1_7.psarc": {
    "tex1/example.gfx": "modified/example.gfx"
  }
}
```

Use actual existing entry names and your own legally obtained source data. Copy the installer code into a new empty bundle folder, then run:

```bat
"path\to\Gravity Rush Launcher.exe" --script "path\to\build_bundle.py" --game "path\to\clean-game" --replacements "path\to\replacements.json" --output "path\to\bundle" --id my-mod --name "My Mod" --version 1.0.0
```

A normal Python 3.12+ interpreter can also run the builder. The bundled-launcher command avoids a separate Python installation. The builder emits only `manifest.json` and `deltas`, verifies each delta by reconstruction, and refuses to overwrite a nonempty delta directory. Never place your source game, raw modified assets or private authoring metadata inside the public bundle.

The packaged port includes a subset of Python's standard library. Version1.0.1 uses smoke-tested imports, base `tkinter` widgets and Tk's native dialogs; it does not require `uuid` or optional Python Tk submodules. Test changes through the actual launcher's `--script` role as well as a desktop Python interpreter.

## Installation and removal

The installer creates a new isolated game folder, linking eligible unchanged game files when possible and copying them when links are unavailable. Changed archives are always separate rebuilt files. A private receipt records managed file hashes. A failed build removes only its own marked temporary directory; the source remains untouched.

`Verify installed` performs a full SHA256 check. Launch uses a size/mtime fast path and hashes files whose metadata changed. Removal deletes only receipt-listed files that still match their installed hashes; user-added or modified files are kept. Original saves remain in the original configured save directory. Graphics, controls and mod/patch selections are initially copied into an isolated runtime profile instead of replacing global preferences.

Headless commands, through Python or the existing launcher's `--script` role:

```text
patcher.py verify SOURCE_GAME
patcher.py install SOURCE_GAME NEW_GAME_FOLDER --port EXISTING_PORT_FOLDER
patcher.py status PATCHED_GAME_FOLDER
patcher.py --uninstall PATCHED_GAME_FOLDER
```

The default no-argument command opens the installer GUI. No command automatically changes the original game's archives or the global launcher game-folder setting.
