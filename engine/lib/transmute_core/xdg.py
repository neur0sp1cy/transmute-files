"""XDG Base Directory resolution.

Implements the lookup rules of the XDG Base Directory Specification:
an environment variable is honoured only if it is set to an *absolute* path;
otherwise the documented default under ``$HOME`` is used.

Nothing in this module creates directories on import. Call
:func:`ensure_dir` explicitly when a directory is actually needed.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "transmute"

_DEFAULTS = {
    "XDG_CONFIG_HOME": ".config",
    "XDG_STATE_HOME": ".local/state",
    "XDG_CACHE_HOME": ".cache",
    "XDG_DATA_HOME": ".local/share",
}


def _home(env: Mapping[str, str]) -> Path:
    home = env.get("HOME")
    if home and os.path.isabs(home):
        return Path(home)
    return Path.home()


def _base(var: str, env: Mapping[str, str] | None) -> Path:
    env = os.environ if env is None else env
    value = env.get(var, "")
    if value and os.path.isabs(value):
        return Path(value)
    return _home(env) / _DEFAULTS[var]


def config_home(env: Mapping[str, str] | None = None) -> Path:
    return _base("XDG_CONFIG_HOME", env)


def state_home(env: Mapping[str, str] | None = None) -> Path:
    return _base("XDG_STATE_HOME", env)


def cache_home(env: Mapping[str, str] | None = None) -> Path:
    return _base("XDG_CACHE_HOME", env)


def data_home(env: Mapping[str, str] | None = None) -> Path:
    return _base("XDG_DATA_HOME", env)


@dataclass(frozen=True)
class AppDirs:
    """Per-application directories. ``component`` separates the products,
    e.g. ``~/.config/transmute/universal`` vs ``~/.config/transmute/files``."""

    config: Path
    state: Path
    cache: Path
    data: Path


def app_dirs(component: str | None = None, env: Mapping[str, str] | None = None) -> AppDirs:
    parts = [APP_NAME] if component is None else [APP_NAME, component]
    if component is not None and (not component or "/" in component or component in {".", ".."}):
        raise ValueError(f"invalid component name: {component!r}")
    return AppDirs(
        config=config_home(env).joinpath(*parts),
        state=state_home(env).joinpath(*parts),
        cache=cache_home(env).joinpath(*parts),
        data=data_home(env).joinpath(*parts),
    )


def ensure_dir(path: Path) -> Path:
    """Create ``path`` (mode 0700, as the spec requires) if it is missing."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path
