# Gravity Rush — Custom Maid Outfit & HD Portraits

A custom maid outfit for Kat, matching maid artwork, and sharper costume selection portraits for **Gravity Rush Remastered's native Windows PC port**.

[**Download v1.0.1**](https://github.com/CmdrFemShep/gravity-rush-maid-hd-mod/releases/latest) · [Screenshot gallery & setup](https://cmdrfemshep.github.io/gravity-rush-maid-hd-mod/) · [Native PC port](https://github.com/LucaPazienza/gravityrush_pc)

![The custom maid outfit in game](docs/images/maid-outfit-front.jpg)

## Why I made this

I made the maid outfit mod to learn modding in these games and becuase Kat is cute. I made the HD portrait mod after designing the custom maid outfit and creating its matching images. Once the new maid portrait was in the outfit picker, the resolution difference was obvious: the older costume selection pictures looked much more pixelated. They did not seem to have received the same remaster treatment as the other images and artwork in the game. That led me to improve the other outfit selection portraits too, so the whole screen would look more consistent.

## Included

- A redesigned two-piece maid outfit with a fitted top, apron and bow, consistent flared skirt, stockings and garter straps, and matching dark shorts under the skirt.
- Normal and gravity-mode versions, using the game's rig and secondary motion, plus revised hair behavior and running clearance.
- Matching maid outfit selection, dialogue, gallery and comic artwork. Only artwork showing the old maid outfit was redesigned.
- Costume selection portraits at **1216 × 3584**, four times the original width and height, including locked variants where present. The other costumes use higher-resolution original artwork with framing adapted to the picker.
- A reusable, manifest-based patcher with source verification, an isolated modded game folder, verification and uninstall controls.

![HD costume selection portraits](docs/images/hd-outfit-picker.jpg)

## Required setup

This release was tested with [LucaPazienza/gravityrush_pc **v0.1.15**](https://github.com/LucaPazienza/gravityrush_pc/releases/tag/v0.1.15) and your own unpacked **European CUSA01113, game version 01.00** data. Set up the port and launch the unmodified game successfully first. The mod does not include the game, the port, or saves.

The project is often described as a recomp/native PC port. Use the upstream repository and release linked above for the port itself. This is a separate fan mod, not a release of that port. Other regions or versions are not validated; the patcher checks all 34 affected resource fingerprints and rejects mismatches.

## Install

1. Close Gravity Rush. Download the **GravityRush-Maid-HD-Mod-v1.0.1.zip** asset from [Releases](https://github.com/CmdrFemShep/gravity-rush-maid-hd-mod/releases/latest), then extract the entire ZIP to a writable folder. The automatic GitHub “Source code” ZIP is for development.
2. Double-click **Install.cmd**. If asked, select the existing **Gravity Rush Launcher.exe** from your native PC port installation. Its bundled Python runs the patcher; a separate Python installation is not needed.
3. Check the detected original game folder, or select the folder containing `eboot.bin` and the `arc` directory. Use **Verify source**, then **Install isolated copy**.
4. Use **Launch mod** in the patcher to play. Select the maid costume normally in the game; the mod does not unlock costumes or change progression.

The installer builds separate copies of the five affected archives and links or copies unchanged files into an isolated game folder. Your original game data stays intact and serves as the rollback copy. Your existing save directory and display/control settings are preserved; no save or 1440p profile is distributed. Keep the original game folder available while using the mod, because some unchanged files may be hard linked.

Allow several gigabytes of free space for rebuilt archives. Installation time depends on disk speed. Keep the extracted patcher folder if you want its verification, launch and uninstall controls later.

## Verify or remove

Open **Install.cmd** again to verify the installed files or use **Uninstall isolated copy**. Uninstall removes only files tracked by this installer and preserves unrecognized user-added files. You can always launch your untouched original setup using its normal launcher. The installer does not delete saves.

If source verification fails, select a clean CUSA01113 01.00 game folder. This release requires its original versions of the affected assets; an existing mod that changes the same resources can conflict. Do not rename a different game version to bypass checks.

## Screenshots

| Front | Back |
| --- | --- |
| ![Front view](docs/images/maid-outfit-front.jpg) | ![Back view](docs/images/maid-outfit-back.jpg) |

![Matching maid dialogue artwork](docs/images/dialogue-art.jpg)

These are in-game screenshots supplied by the creator, showing the outfit and artwork in use.

## Patcher source & future mods

The installer and delta format are supplied as readable source. The manifest identifies each archive entry, its required original hash, and its reconstructed output hash. Changes are distributed as binary patches rather than complete game archives. See the [mod format and builder guide](docs/MOD-FORMAT.md) to package future mods. Future bundles must use their own ID and exact asset fingerprints; incompatible overlapping changes are rejected rather than guessed.

Release checks reconstructed all 34 changed assets exactly and rebuilt/read back all five real archives, preserving untouched entries. Installer fixtures cover validation, failure rollback and save-safe removal: 16 passed, with one hard-link test skipped because the test filesystem did not support it. The corrected installer also passed GUI construction and backend install, verify, rollback and uninstall checks through the port's actual bundled Python 3.15. No game was started by those checks. Real archive tests ran sequentially; a simultaneous full production install was not run during release preparation. The completed outfit was separately tested in game and approved. See the [validation record](docs/validation.json).

Developers can run the synthetic tests with Python 3.12+:

```text
python -B -m unittest discover -s tests -v
```

## Credits & license

Custom outfit design and mod direction: **CmdrFemShep**. Implementation and artwork preparation were assisted by AI tools. Native PC port: [LucaPazienza and contributors](https://github.com/LucaPazienza/gravityrush_pc).

The [MIT license](LICENSE) applies to this repository's patcher code and documentation. It does not grant rights to Gravity Rush, its characters, original artwork or game data. Those belong to their respective rights holders. This unofficial fan mod is not affiliated with Sony or the native port developers. Obtain and set up your own game copy separately.
