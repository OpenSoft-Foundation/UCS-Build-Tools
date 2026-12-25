#!/usr/bin/env python3
"""Extensible module registry for UCS build tools.

Modules are JSON manifests loaded from the bundled ``modules/`` directory and
from any extra directories configured with ``--modules-dir`` or the
``UCS_BUILD_MODULES`` environment variable (os.pathsep-separated). Each module
describes a source repository, the environment variable and make variable
used to locate it, and whether it is required to build UCS.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
WORKSPACE_ROOT = REPO_ROOT.parent
BUNDLED_MODULES_DIR = REPO_ROOT / "modules"

_VALID_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_ALLOWED_KEYS = {
    "id", "name", "description", "env", "make_var", "primary", "required",
    "candidates", "aliases", "order", "image",
}


class ModuleError(ValueError):
    """Raised when a module manifest or registry is invalid."""


@dataclass(frozen=True)
class BuildModule:
    id: str
    name: str
    description: str
    env: str
    make_var: str | None
    primary: bool
    required: bool
    candidates: tuple[str, ...]
    aliases: tuple[str, ...]
    order: int
    image_name: str | None
    source: Path

    @property
    def cli_dest(self) -> str:
        return "module_" + self.id.replace("-", "_")


def _as_string(raw: dict, key: str, path: Path, *,
               default: str | None = None, required: bool = False) -> str | None:
    if key not in raw:
        if required:
            raise ModuleError(f"{path}: missing required field {key!r}")
        return default
    value = raw[key]
    if value is None:
        if required:
            raise ModuleError(f"{path}: field {key!r} must be a non-empty string")
        return default
    if not isinstance(value, str) or not value.strip():
        raise ModuleError(f"{path}: field {key!r} must be a non-empty string")
    return value.strip()


def _as_string_list(raw: dict, key: str, path: Path,
                    default: list[str]) -> tuple[str, ...]:
    value = raw.get(key, default)
    if not isinstance(value, list) or not value:
        raise ModuleError(f"{path}: field {key!r} must be a non-empty list")
    result = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ModuleError(
                f"{path}: field {key!r} entries must be non-empty strings"
            )
        result.append(item.strip())
    return tuple(result)


def _as_bool(raw: dict, key: str, path: Path, default: bool) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ModuleError(f"{path}: field {key!r} must be true or false")
    return value


def load_module_file(path: Path) -> BuildModule:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ModuleError(f"{path}: cannot read module manifest: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ModuleError(f"{path}: invalid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise ModuleError(f"{path}: module manifest must be a JSON object")

    unknown = sorted(set(raw) - _ALLOWED_KEYS)
    if unknown:
        raise ModuleError(
            f"{path}: unknown module field(s): {', '.join(unknown)}"
        )

    module_id = _as_string(raw, "id", path, required=True)
    assert module_id is not None
    if not _VALID_ID.match(module_id):
        raise ModuleError(
            f"{path}: invalid module id {module_id!r} "
            "(use lowercase letters, digits, '-' or '_')"
        )

    name = _as_string(raw, "name", path, default=module_id) or module_id
    description = _as_string(raw, "description", path, default="") or ""
    default_env = module_id.upper().replace("-", "_") + "_DIR"
    env = _as_string(raw, "env", path, default=default_env) or default_env
    make_var = _as_string(raw, "make_var", path)
    primary = _as_bool(raw, "primary", path, False)
    required = _as_bool(raw, "required", path, False)
    alias_default: list[str] = []
    aliases = _as_string_list(raw, "aliases", path, alias_default) \
        if raw.get("aliases") is not None else ()
    if any(alias.startswith("-") or " " in alias for alias in aliases):
        raise ModuleError(
            f"{path}: aliases must be bare option names without '-' or spaces"
        )

    candidates = _as_string_list(raw, "candidates", path, [module_id])
    order_raw = raw.get("order", 100)
    if isinstance(order_raw, bool) or not isinstance(order_raw, int):
        raise ModuleError(f"{path}: field 'order' must be an integer")
    image_name = _as_string(raw, "image", path)

    return BuildModule(
        id=module_id,
        name=name,
        description=description,
        env=env,
        make_var=make_var,
        primary=primary,
        required=required,
        candidates=candidates,
        aliases=aliases,
        order=order_raw,
        image_name=image_name,
        source=path,
    )


def load_modules(
    module_dirs: list[Path] | tuple[Path, ...] | None = None,
    *,
    include_bundled: bool = True,
) -> list[BuildModule]:
    """Load bundled and extra module manifests.

    Extra directories are loaded after the bundled directory, so a manifest
    with an existing id overrides that bundled module definition.
    """
    directories: list[Path] = []
    if include_bundled:
        directories.append(BUNDLED_MODULES_DIR)

    env_dirs = os.environ.get("UCS_BUILD_MODULES", "")
    for entry in env_dirs.split(os.pathsep):
        if entry.strip():
            directories.append(Path(entry).expanduser())

    for directory in module_dirs or ():
        directories.append(Path(directory).expanduser())

    modules: dict[str, BuildModule] = {}
    for directory in directories:
        if not directory.is_dir():
            raise ModuleError(f"module directory not found: {directory}")
        for manifest in sorted(directory.glob("*.json")):
            module = load_module_file(manifest)
            modules[module.id] = module

    if not modules:
        raise ModuleError("no modules found")

    ordered = sorted(modules.values(), key=lambda m: (m.order, m.id))
    primaries = [m for m in ordered if m.primary]
    if len(primaries) != 1:
        names = ", ".join(m.id for m in primaries) or "none"
        raise ModuleError(
            f"exactly one primary module is required (found: {names})"
        )

    required_names = {m.id for m in ordered if m.required}
    for module in ordered:
        if module.primary and module.id not in required_names:
            raise ModuleError(
                f"primary module {module.id!r} must be marked required"
            )
    return ordered


def primary_module(modules: list[BuildModule]) -> BuildModule:
    for module in modules:
        if module.primary:
            return module
    raise ModuleError("no primary module configured")


def resolve_module_paths(
    modules: list[BuildModule],
    overrides: dict[str, str] | None = None,
    *,
    workspace_root: Path | None = None,
    cwd: Path | None = None,
) -> dict[str, str]:
    """Resolve every module path: CLI override > environment > sibling paths."""
    overrides = overrides or {}
    workspace = Path(workspace_root) if workspace_root else WORKSPACE_ROOT
    current = Path(cwd) if cwd else Path.cwd()
    paths: dict[str, str] = {}

    for module in modules:
        raw = overrides.get(module.id)
        if raw is None or not str(raw).strip():
            raw = os.environ.get(module.env)
        if raw and str(raw).strip():
            paths[module.id] = os.path.abspath(
                os.path.expanduser(str(raw).strip())
            )
            continue

        selected: Path | None = None
        candidates = [Path(os.path.expanduser(c)) for c in module.candidates]
        for candidate in candidates:
            if candidate.is_absolute():
                if candidate.is_dir():
                    selected = candidate
                    break
                continue
            for base in (workspace, current):
                probe = base / candidate
                if probe.is_dir():
                    selected = probe
                    break
            if selected is not None:
                break

        if selected is None:
            first = candidates[0]
            selected = first if first.is_absolute() else workspace / first
        paths[module.id] = os.path.abspath(str(selected))

    return paths


def missing_required_modules(
    modules: list[BuildModule],
    paths: dict[str, str],
) -> list[BuildModule]:
    return [
        module for module in modules
        if module.required and not Path(paths.get(module.id, "")).is_dir()
    ]


def active_module_paths(
    modules: list[BuildModule],
    paths: dict[str, str],
) -> dict[str, str]:
    """Return paths to pass to make; optional modules only when present."""
    active: dict[str, str] = {}
    for module in modules:
        module_path = paths.get(module.id, "")
        if module.required or (module_path and Path(module_path).is_dir()):
            if module_path:
                active[module.id] = module_path
    return active


def build_command(
    modules: list[BuildModule],
    paths: dict[str, str],
    builds_dir: str,
) -> list[str]:
    """Build the make command from the primary and dependency modules."""
    primary = primary_module(modules)
    primary_path = paths.get(primary.id)
    if not primary_path:
        raise ModuleError(f"missing path for primary module {primary.id!r}")

    command = [
        "make",
        "-C", os.path.abspath(os.path.expanduser(primary_path)),
        "image",
    ]
    for module in modules:
        if not module.make_var:
            continue
        module_path = paths.get(module.id)
        if not module_path:
            continue
        command.append(
            f"{module.make_var}="
            f"{os.path.abspath(os.path.expanduser(module_path))}"
        )
    command.append(
        f"BUILDS_DIR={os.path.abspath(os.path.expanduser(builds_dir))}"
    )
    return command
