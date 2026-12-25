# UCS-Build-Tools

Tools used to build, image, and test UCS across its sibling repositories.

- `tools/mkimage_tui.py` — curses disk-image builder with an extensible
  module registry. It loads module manifests from `modules/` (plus any
  directories passed with `--modules-dir` or `UCS_BUILD_MODULES`) and
  dynamically exposes every module path in the UI.
- `tools/ucs_modules.py` — module manifest loader, path discovery, and make
  command builder shared by the TUI.
- `modules/` — bundled module manifests for the required `UCS-kernel`,
  `moonshine`, `UCShell`, and `Kadaver` modules, plus the optional `pkgman`
  module. See `modules/README.md` for the manifest format and how to add
  modules.
- `tools/mkfs.py` — writes the UCS filesystem tree into the system partition.
- `tools/test_boot.py` — automated serial, Ctrl+C, PS/2 keyboard, and pkgman
  QEMU tests.
- `tools/run_qemu.py` — launches a built image in QEMU (graphical by default,
  or terminal-only with `-t`/`--terminal`).

## Builder usage

```sh
python3 tools/mkimage_tui.py                 # interactive TUI
python3 tools/mkimage_tui.py --list-modules  # inspect loaded modules/paths
python3 tools/mkimage_tui.py --print-command # print resolved make command
```

Default module paths are discovered as sibling checkouts next to this repo.
Override them with environment variables (`UCS_DIR`, `MOONSHINE_DIR`,
`UCSHELL_DIR`, `KADAVAR_DIR`, `PKGMAN_DIR`, `BUILDS_DIR`), the generated
`--<module-id>-dir` flags, `--module ID=PATH`, or the TUI path editor.
