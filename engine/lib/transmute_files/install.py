"""Where this engine runs from, and the optional ``transmute-files`` terminal command.

The Omarchy plugin bundles the engine (``<plugin>/engine/``): a launcher in
``engine/bin/``, the stdlib-only packages in ``engine/lib/`` and
``engine/ENGINE.json``. The GUI runs that launcher directly, so the plugin
works without any installation step. Plugin updates replace the engine with
the QML (same git commit), so they cannot drift apart.

``link`` puts one symlink, ``~/.local/bin/transmute-files``, to the bundled
launcher, for terminal use. ``unlink`` removes it only if it is TRANSMUTE's.
``uninstall`` also removes the engine's bytecode cache. Nothing here touches
the plugin folder, system packages, configuration, or conversion outputs.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import transmute_core
import transmute_files
from transmute_core import xdg
from transmute_core.errors import CommandConflictError, UsageError

PLUGIN_ID = "io.github.neur0sp1cy.transmute.files"
COMMAND = "transmute-files"
LAUNCHER = ("bin", COMMAND)
MARKER = "ENGINE.json"


def bundle_root() -> Path | None:
    """The plugin's ``engine/`` folder when running from a bundle, else None
    (a development checkout or a Python package installation)."""
    root = Path(transmute_files.__file__).resolve(strict=True).parent.parent.parent
    if (root / MARKER).is_file() and root.joinpath(*LAUNCHER).is_file():
        return root
    return None


def engine_info() -> dict[str, Any]:
    root = bundle_root()
    marker: dict[str, Any] = {}
    if root is not None:
        try:
            marker = json.loads((root / MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            marker = {}
    return {
        "version": transmute_files.__version__,
        "core_version": transmute_core.__version__,
        "api": transmute_files.ENGINE_API,
        "python": ".".join(str(n) for n in sys.version_info[:3]),
        "python_executable": sys.executable,
        "bundled": root is not None,
        "launcher": str(root.joinpath(*LAUNCHER)) if root is not None else None,
        "location": str(Path(transmute_files.__file__).resolve(strict=True).parent),
        "bundle_version": marker.get("version"),
    }


def bin_dir() -> Path:
    return Path.home() / ".local" / "bin"


def cache_dir() -> Path:
    return xdg.cache_home() / "transmute" / "files"


def _link_path() -> Path:
    return bin_dir() / COMMAND


def _is_transmute_launcher(target: str) -> bool:
    """A symlink target TRANSMUTE created: a bundled engine launcher, even
    one whose plugin has since been removed (a dangling link). A relative
    target is read relative to the link's folder, as the kernel does."""
    p = Path(target) if os.path.isabs(target) else bin_dir() / target
    if p.parts[-3:] != ("engine", *LAUNCHER):
        return False
    engine = p.parent.parent
    return (engine / MARKER).is_file() or engine.parent.name == PLUGIN_ID


def command_status() -> dict[str, Any]:
    """The terminal command's state: ``linked`` (to this engine),
    ``other_engine`` (TRANSMUTE link to another bundle), ``foreign``
    (someone else's file), ``absent``. Also what ``PATH`` resolves."""
    link = _link_path()
    root = bundle_root()
    mine = str(root.joinpath(*LAUNCHER)) if root is not None else None
    state, target = "absent", None
    if link.is_symlink():
        target = os.readlink(link)
        if mine is not None and target == mine:
            state = "linked"
        elif _is_transmute_launcher(target):
            state = "other_engine"
        else:
            state = "foreign"
    elif link.exists():
        state = "foreign"
    on_path = shutil.which(COMMAND)
    path_dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d]
    return {"path": str(link), "state": state, "target": target,
            "bin_dir_on_path": str(bin_dir()) in path_dirs, "resolves_to": on_path}


def link() -> dict[str, Any]:
    """Create (or repoint) ``~/.local/bin/transmute-files`` → the bundled
    launcher. Idempotent. Refuses to replace anything that is not a
    TRANSMUTE link."""
    root = bundle_root()
    if root is None:
        raise UsageError("this transmute-files is not the plugin's bundled engine",
                         hint="'link' is for the Omarchy plugin's engine; a Python installation already "
                              "provides its own command")
    target = str(root.joinpath(*LAUNCHER))
    status = command_status()
    link_path = _link_path()
    if status["state"] == "linked":
        return {**status, "action": "unchanged"}
    if status["state"] == "foreign":
        raise CommandConflictError(
            f"{link_path} already exists and is not TRANSMUTE's link; it was left unchanged",
            hint="remove the other installation first (for example 'uv tool uninstall transmute-files')")
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if status["state"] == "absent":
        os.symlink(target, link_path)  # fails if something appeared meanwhile: nothing is replaced
        action = "linked"
    else:  # other_engine: replace our own stale link atomically
        tmp = link_path.with_name(f".{COMMAND}.{os.getpid()}.tmp")
        os.symlink(target, tmp)
        try:
            os.replace(tmp, link_path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        action = "relinked"
    return {**command_status(), "action": action, "previous_target": status["target"]}


def unlink() -> dict[str, Any]:
    """Remove ``~/.local/bin/transmute-files`` only if it is a TRANSMUTE link."""
    status = command_status()
    if status["state"] in ("linked", "other_engine"):
        _link_path().unlink()
        return {**command_status(), "action": "removed", "removed": status["target"]}
    return {**status, "action": "left_alone" if status["state"] == "foreign" else "unchanged"}


def uninstall() -> dict[str, Any]:
    """Remove what the engine keeps outside the plugin folder: the terminal
    link (if TRANSMUTE's) and the bytecode cache. The plugin itself is removed
    with ``omarchy plugin remove``. Configuration, outputs and system packages
    are never touched."""
    unlinked = unlink()
    cache = cache_dir()
    removed_cache = False
    if cache.is_dir() and not cache.is_symlink():
        shutil.rmtree(cache)
        removed_cache = True
    return {"command": unlinked, "cache": str(cache), "cache_removed": removed_cache,
            "next": f"omarchy plugin remove {PLUGIN_ID}"}
