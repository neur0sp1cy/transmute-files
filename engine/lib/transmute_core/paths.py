"""Path identity and output path policy.

Symlink / normalisation policy
------------------------------
* **Resolve once, at validation time, with the kernel's semantics.** Input
  files and output directories are canonicalised with
  ``os.path.realpath(..., strict=True)``, which walks the real filesystem: an
  intermediate symlink followed by ``..`` resolves exactly as ``open()``
  would resolve it. The *canonical* path is what gets validated.
* **Carry the canonical path forward unchanged.** Everything downstream
  (output naming, plans, backend argv) uses that canonical path. Nothing
  applies lexical normalisation (``os.path.abspath``/``normpath``) after
  validation, because lexically collapsing ``link/..`` can name a *different*
  file than the one the kernel resolved.
* **Symlinks are followed** for inputs and output directories: a symlinked
  input converts its target, and the backend receives the target's canonical
  path. The output *file* itself is never followed: an existing name,
  including a dangling symlink, counts as taken.
* **Default output location is where the user named the file**: the
  directory part of the path as given (``os.path.dirname``, *not* collapsed
  lexically), canonicalised by the kernel, and the name the user gave. For
  ``~/Desktop/photo.png -> ~/Pictures/x/img.png`` the output is
  ``~/Desktop/photo.webp``; the input read is ``~/Pictures/x/img.png``.
  For ``a/link/../b.png`` the directory ``a/link/..`` is resolved by the
  kernel (through the symlink), never shortened to ``a``.

Limits (important)
------------------
Validation is a point-in-time check. Between validation and a later
``open()``/subprocess launch, the filesystem can change: a path component can
be swapped for a symlink, or the file replaced. Canonicalising does **not**
make check-then-use race-free. Milestone 0 only *plans*; the future runner must
add stronger protections (see docs/ARCHITECTURE.md, "Execution-time
requirements") and states its trust assumption: the directories involved are
not concurrently modified by a less-trusted user.

Output naming
-------------
The default is to write a *new* file next to the source (or into a chosen
output directory) with the target extension. If that name is taken a numbered
suffix is added: ``photo.webp`` -> ``photo (1).webp``.
:func:`propose_output_path` is pure (dry runs). :func:`reserve_output_path`
atomically claims a name with ``O_CREAT|O_EXCL|O_NOFOLLOW``.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from transmute_core.errors import FileAccessError, InvalidInputError, OutputExistsError

MAX_COLLISION_ATTEMPTS = 10_000


def _canonical(path: str | os.PathLike[str], what: str) -> Path:
    raw = os.fspath(path)
    if not raw:
        raise FileAccessError(f"{what} path is empty")
    if "\x00" in raw:
        raise FileAccessError(f"{what} path contains a NUL byte")
    try:
        return Path(os.path.realpath(raw, strict=True))
    except FileNotFoundError as exc:
        raise FileAccessError(f"{what} not found: {raw}") from exc
    except OSError as exc:  # symlink loop, permission denied on a component, ...
        raise FileAccessError(f"cannot resolve {what} {raw}: {exc.strerror or exc}") from exc


def resolve_input_file(path: str | os.PathLike[str]) -> Path:
    """Canonicalise ``path`` and validate it as a readable regular file.

    Returns the canonical path; callers must use *it*, not the original.
    """
    canonical = _canonical(path, "input file")
    try:
        st = os.stat(canonical)
    except OSError as exc:
        raise FileAccessError(f"cannot stat input file {canonical}: {exc.strerror}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise FileAccessError(f"input is not a regular file: {path}")
    if not os.access(canonical, os.R_OK):
        raise FileAccessError(f"input file is not readable: {path}")
    return canonical


def resolve_input_path(path: str | os.PathLike[str]) -> Path:
    """Canonicalise ``path`` as a readable regular file *or* directory (archive
    creation takes both). Returns the canonical path."""
    canonical = _canonical(path, "input")
    try:
        st = os.stat(canonical)
    except OSError as exc:
        raise FileAccessError(f"cannot stat input {canonical}: {exc.strerror}") from exc
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
        raise FileAccessError(f"input is not a regular file or folder: {path}")
    if not os.access(canonical, os.R_OK | (os.X_OK if stat.S_ISDIR(st.st_mode) else 0)):
        raise FileAccessError(f"input is not readable: {path}")
    return canonical


# Backwards-compatible name used by Milestone 0 callers.
require_input_file = resolve_input_file


def resolve_output_dir(path: str | os.PathLike[str]) -> Path:
    """Canonicalise ``path`` and validate it as an existing, writable directory."""
    canonical = _canonical(path, "output directory")
    if not canonical.is_dir():
        raise FileAccessError(f"output directory is not a directory: {path}")
    if not os.access(canonical, os.W_OK | os.X_OK):
        raise FileAccessError(f"output directory is not writable: {path}")
    return canonical


def _validate_name(name: str) -> str:
    if not name or name in {".", ".."} or "/" in name or "\x00" in name:
        raise InvalidInputError(f"invalid output file name: {name!r}")
    return name


def candidate_name(stem: str, extension: str, index: int) -> str:
    """``stem.ext`` for index 0, else ``stem (index).ext``; an empty extension
    gives ``stem`` / ``stem (index)`` (folders, extension-less files).
    Validated as a single name."""
    ext = extension[1:] if extension.startswith(".") else extension
    if "/" in ext or "\x00" in ext or ext.startswith("."):
        raise InvalidInputError(f"invalid target extension: {extension!r}")
    suffix = f".{ext}" if ext else ""
    name = f"{stem}{suffix}" if index == 0 else f"{stem} ({index}){suffix}"
    return _validate_name(name)


def _candidate(base: Path, index: int) -> Path:
    if index == 0:
        return base
    return base.with_name(f"{base.stem} ({index}){base.suffix}")


def named_parent_dir(named: str | os.PathLike[str]) -> Path:
    """Canonical directory containing ``named`` *as the user wrote it*."""
    return resolve_output_dir(os.path.dirname(os.fspath(named)) or ".")


def default_output_path(
    source: Path, target_extension: str, output_dir: Path | None = None, *, stem: str | None = None
) -> Path:
    """``<output_dir or source.parent>/<stem>.<ext>`` without any normalisation.

    ``source`` and ``output_dir`` must already be canonical absolute paths
    (from :func:`resolve_input_file` / :func:`resolve_output_dir`). ``stem``
    defaults to the source's stem; pass the user-visible name's stem when the
    input was reached through a symlink.
    """
    ext = target_extension[1:] if target_extension.startswith(".") else target_extension
    if not ext or "/" in ext or "\x00" in ext or ext.startswith(".") or ext in {".", ".."}:
        raise InvalidInputError(f"invalid target extension: {target_extension!r}")
    directory = output_dir if output_dir is not None else source.parent
    if not directory.is_absolute() or not source.is_absolute():
        raise InvalidInputError("source and output directory must be canonical absolute paths")
    return directory / _validate_name(f"{source.stem if stem is None else stem}.{ext}")


def propose_output_path(
    source: Path, target_extension: str, output_dir: Path | None = None, *, stem: str | None = None
) -> Path:
    """First candidate name that does not exist (``lexists``: dangling symlinks count)."""
    base = default_output_path(source, target_extension, output_dir, stem=stem)
    for i in range(MAX_COLLISION_ATTEMPTS):
        candidate = _candidate(base, i)
        if not os.path.lexists(candidate):
            ensure_distinct(source, candidate)
            return candidate
    raise OutputExistsError(f"could not find a free output name near {base}")


def reserve_output_path(path: Path) -> Path:
    """Atomically create an empty placeholder at ``path`` or the next free variant.

    ``O_EXCL`` + ``O_NOFOLLOW`` guarantee we never open an existing file or a
    symlink planted at the final component. (Parent-directory components are
    *not* protected by this; see the module docstring.)
    """
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    for i in range(MAX_COLLISION_ATTEMPTS):
        candidate = _candidate(path, i)
        try:
            fd = os.open(candidate, flags, 0o644)
        except FileExistsError:
            continue
        except OSError as exc:
            raise FileAccessError(f"cannot create output file {candidate}: {exc.strerror}") from exc
        os.close(fd)
        return candidate
    raise OutputExistsError(f"could not reserve an output name near {path}")


def ensure_distinct(source: Path, destination: Path) -> None:
    """Refuse to use the source file (directly, via symlink, or via hard link) as the destination."""
    if os.fspath(source) == os.fspath(destination):
        raise OutputExistsError("output path is the same as the input file", hint="choose a different output name")
    try:
        if os.path.lexists(destination) and os.path.samefile(source, destination):
            raise OutputExistsError("output path refers to the input file")
    except FileNotFoundError:
        pass
