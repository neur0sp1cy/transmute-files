"""Safe external tool discovery and execution.

Rules enforced here (see docs/ARCHITECTURE.md, "Security model"):

* Commands are always argument *sequences*; a plain string is rejected so it
  can never be handed to a shell. ``shell=True`` is never used.
* Arguments may not contain NUL bytes.
* Tool names passed to :func:`find_tool` must be bare executable names; we do
  not resolve arbitrary paths supplied by callers.
* stdin is closed (``DEVNULL``) so a tool can never block waiting for input.
* File paths passed to tools should go through :func:`path_arg`, which makes
  them absolute so a filename such as ``-rf`` or ``--help`` can never be parsed
  as an option.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from transmute_core.errors import DependencyMissingError, ExternalToolError, UsageError

_TOOL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


@dataclass(frozen=True)
class ToolInfo:
    name: str
    path: str | None

    @property
    def available(self) -> bool:
        return self.path is not None


def validate_tool_name(name: str) -> str:
    if not isinstance(name, str) or not _TOOL_NAME.match(name):
        raise UsageError(f"invalid tool name: {name!r}")
    return name


def find_tool(name: str, path: str | None = None) -> ToolInfo:
    """Locate an executable on ``PATH`` (or the given search path). Read-only."""
    validate_tool_name(name)
    return ToolInfo(name=name, path=shutil.which(name, path=path))


def validate_argv(argv: Sequence[str]) -> list[str]:
    if isinstance(argv, (str, bytes)):
        raise UsageError("commands must be argument sequences, never strings")
    args = list(argv)
    if not args:
        raise UsageError("command must not be empty")
    for arg in args:
        if not isinstance(arg, str):
            raise UsageError(f"command arguments must be str, got {type(arg).__name__}")
        if "\x00" in arg:
            raise UsageError("command arguments must not contain NUL bytes")
    if not args[0]:
        raise UsageError("executable name must not be empty")
    return args


def path_arg(path: str | os.PathLike[str]) -> str:
    """Return an absolute path string safe to pass as a tool argument.

    Absolute paths are returned **unchanged**. Relative paths are joined to
    ``os.getcwd()`` (the kernel's physical cwd) **without** lexical
    normalisation, so ``link/../x`` keeps meaning what the kernel says it
    means. Either way the result starts with ``/`` and cannot be parsed as an
    option. Callers should pass canonical paths from
    :func:`transmute_core.paths.resolve_input_file`.
    """
    raw = os.fspath(path)
    if not raw or "\x00" in raw:
        raise UsageError("invalid path argument")
    return raw if os.path.isabs(raw) else os.path.join(os.getcwd(), raw)


@dataclass(frozen=True)
class ProcessResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def run(
    argv: Sequence[str],
    *,
    timeout: float | None = None,
    cwd: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
    check: bool = False,
) -> ProcessResult:
    """Run a command synchronously with ``shell=False`` and captured output.

    This is suitable for short probes (``--version``) and for use *inside* a
    worker process. Long-running conversions must not be run on a UI thread;
    the GUI talks to the CLI/worker as a separate process instead.
    """
    args = validate_argv(argv)
    try:
        completed = subprocess.run(  # noqa: S603 - argv list, shell=False
            args,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            cwd=Path(cwd) if cwd is not None else None,
            env=dict(env) if env is not None else None,
            check=False,
        )
    except FileNotFoundError as exc:
        raise DependencyMissingError(f"required tool not found: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ExternalToolError(f"{args[0]} timed out after {timeout}s") from exc

    result = ProcessResult(tuple(args), completed.returncode, completed.stdout, completed.stderr)
    if check and not result.ok:
        detail = result.stderr.strip().splitlines()[-1:] or [""]
        raise ExternalToolError(f"{args[0]} exited with status {result.returncode}: {detail[0]}".rstrip(": "))
    return result
