# UCS build modules

`mkimage_tui.py` and the shared `tools/ucs_modules.py` registry load module
manifests from this directory. Each `*.json` file describes one repository
that contributes to a UCS build.

Bundled required modules:

- `UCS-kernel` — primary kernel repository and `make image` target
- `moonshine` — bootloader repository (`MOONSHINE_DIR`)
- `UCShell` — shell and filesystem repository (`UCSHELL_DIR`)
- `Kadaver` — jobs system repository (`KADAVAR_DIR`)

The `pkgman` module (`PKGMAN_DIR`) is also bundled as an optional module and
is discovered automatically when the sibling `pkgman` checkout exists.

## Module manifest format

```json
{
  "id": "mymodule",
  "name": "My Module",
  "description": "Short description shown by --list-modules",
  "env": "MYMODULE_DIR",
  "make_var": "MYMODULE_DIR",
  "primary": false,
  "required": false,
  "candidates": ["mymodule"],
  "aliases": ["mymod"],
  "order": 60
}
```

Fields:

- `id` (required): lowercase identifier using letters, digits, `-` or `_`.
- `name`: display name (defaults to `id`).
- `description`: optional text.
- `env`: environment variable used as a path override (defaults to
  `<ID>_DIR`).
- `make_var`: make variable passed to UCS-kernel as `VAR=/resolved/path`.
  Omit or use `null` for a module that does not pass a make variable.
- `primary`: exactly one loaded module must be primary; its path is used with
  `make -C` and it must be required.
- `required`: whether the builder blocks builds when its folder is missing.
- `candidates`: sibling directory candidates checked relative to the
  workspace root and current working directory.
- `aliases`: extra CLI flags (`"mymod"` adds `--mymod-dir`).
- `order`: menu/listing order (lower numbers appear first).
- `image`: optional output image filename for the primary module (defaults to
  `ucs.img`).

## Adding modules

Put a new manifest in this directory, or load external manifests without
modifying this repo:

```sh
python3 tools/mkimage_tui.py --modules-dir /path/to/my-modules
UCS_BUILD_MODULES=/path/to/my-modules python3 tools/mkimage_tui.py
```

`--modules-dir` is repeatable. Extra manifests are loaded after the bundled
ones; a manifest with the same `id` overrides the bundled definition.

Every loaded module appears in the TUI with an editable folder path and is
passed to the build automatically. The tool also provides:

```sh
python3 tools/mkimage_tui.py --list-modules
python3 tools/mkimage_tui.py --print-command
```

Pass a module path directly with `--module ID=PATH` or use the generated
`--<id>-dir` flag (for example `--moonshine-dir`).
