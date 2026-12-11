# Custom Maid Outfit & HD Portraits v1.0.1

Corrected installer release for the completed custom maid outfit, matching maid artwork and HD costume selection portraits. Removes dependencies on unavailable bundled-Python modules (`uuid` and optional Tk helpers), using OS-provided random tokens and base Tk widgets/native dialogs instead. This fixes startup through the native port launcher. The 34 asset patches are unchanged from v1.0.0.

Download **GravityRush-Maid-HD-Mod-v1.0.1.zip**, extract it completely, and open **Install.cmd**. Select your existing native PC port launcher if asked. The installer checks the source assets and builds a separate modded game folder, preserving your original game data and save/settings paths.

Tested target: [LucaPazienza/gravityrush_pc v0.1.15](https://github.com/LucaPazienza/gravityrush_pc/releases/tag/v0.1.15), European **CUSA01113 / 01.00**. Your own working game and port setup are required.

Includes the reusable patcher source, exact asset checks and verification/uninstall controls. No game archives, executables or saves are bundled. The automatic GitHub source archives are for developers; use the named mod ZIP for installation.

See the [README and screenshots](https://github.com/CmdrFemShep/gravity-rush-maid-hd-mod#readme) for details.

Validation: all 34 deltas reproduce the accepted assets exactly; all five actual archives rebuilt and read back successfully. Installer fixtures passed 16 tests, with one filesystem-dependent hard-link test skipped. The corrected GUI and backend install/verify/rollback/uninstall workflow were also checked through the actual bundled Python 3.15, with no game launch. A simultaneous full production install was not run; the real archives were verified sequentially. Details are in `docs/validation.json`.
