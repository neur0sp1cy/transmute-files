"""Archives (M5): shared rules for the bsdtar and single-file compression backends.

Three operations, each a normal TRANSMUTE job (staging, one deadline and
cancel token, validation, no-replace publication):

* **create** — several files/directories → one archive (``PreparedJob.sources``).
  The inputs are described to ``bsdtar`` by an mtree manifest that TRANSMUTE
  writes (:func:`build_manifest`): archive names are chosen here (relative
  structure kept, duplicate top-level names renamed), directories are listed
  explicitly so empty ones survive, symlinks are stored as links (never
  followed), FIFOs/devices/sockets are skipped. GZ/BZ2/XZ/ZST compress exactly
  one regular file.
* **extract** — one archive → a folder (or its single top-level file/folder),
  published without replacing anything (``PreparedJob.extracts``).
* **convert** — archive → archive with ``bsdtar -c @archive`` (entries are
  streamed from one archive into the other; nothing is unpacked to disk).

Before ``bsdtar`` extracts or converts, the archive is listed
(``bsdtar -tv``) and :func:`safety_problems` refuses it if an entry has an
absolute path or a ``..`` component, a link leads outside the archive (followed
through every other link, see :class:`LinkResolver`), or an entry is a
device/FIFO/socket. An unpacked folder is checked the same way against the real
files before it is published or packed again (:func:`iter_tree_problems`). Encrypted archives are refused
(``encrypted_archive``): bsdtar always gets a fixed dummy passphrase so it
fails instead of prompting.
"""

from __future__ import annotations

import os
import posixpath
import re
import stat
from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from transmute_core.errors import FileAccessError, InvalidInputError, UsageError
from transmute_files.formats import SINGLE_FILE_COMPRESSION, compound_extension, detect_format

#: Containers bsdtar writes, in GUI order; RAR is read-only (libarchive reads RAR 4/5, unencrypted).
WRITABLE = ("zip", "7z", "tar", "tar.gz", "tar.bz2", "tar.xz", "tar.zst")
READABLE = WRITABLE + ("rar",)
SINGLE = tuple(sorted(SINGLE_FILE_COMPRESSION, key=["gz", "bz2", "xz", "zst"].index))

#: bsdtar format and filter flags per container.
WRITE_ARGS: dict[str, tuple[str, ...]] = {
    "zip": ("--format", "zip"), "7z": ("--format", "7zip"), "tar": ("--format", "pax"),
    "tar.gz": ("--format", "pax", "--gzip"), "tar.bz2": ("--format", "pax", "--bzip2"),
    "tar.xz": ("--format", "pax", "--xz"), "tar.zst": ("--format", "pax", "--zstd"),
}

LEVELS = ("fast", "balanced", "maximum")
#: libarchive write options per container and preset. TAR has no compression.
LEVEL_OPTIONS: dict[str, dict[str, str]] = {
    "zip": {"fast": "zip:compression-level=1", "balanced": "zip:compression-level=6",
            "maximum": "zip:compression-level=9"},
    "7z": {"fast": "7zip:compression=lzma2,7zip:compression-level=1",
           "balanced": "7zip:compression=lzma2,7zip:compression-level=5",
           "maximum": "7zip:compression=lzma2,7zip:compression-level=9"},
    "tar.gz": {"fast": "gzip:compression-level=1", "balanced": "gzip:compression-level=6",
               "maximum": "gzip:compression-level=9"},
    "tar.bz2": {"fast": "bzip2:compression-level=1", "balanced": "bzip2:compression-level=6",
                "maximum": "bzip2:compression-level=9"},
    "tar.xz": {"fast": "xz:compression-level=1,xz:threads=0", "balanced": "xz:compression-level=6,xz:threads=0",
               "maximum": "xz:compression-level=9,xz:threads=0"},
    "tar.zst": {"fast": "zstd:compression-level=1,zstd:threads=0", "balanced": "zstd:compression-level=3,zstd:threads=0",
                "maximum": "zstd:compression-level=19,zstd:threads=0"},
}
#: Command-line level flags of the single-file tools.
SINGLE_LEVELS: dict[str, dict[str, tuple[str, ...]]] = {
    "gz": {"fast": ("-1",), "balanced": ("-6",), "maximum": ("-9",)},
    "bz2": {"fast": ("-1",), "balanced": ("-6",), "maximum": ("-9",)},
    "xz": {"fast": ("-1", "-T0"), "balanced": ("-6", "-T0"), "maximum": ("-9", "-T0")},
    "zst": {"fast": ("-1", "-T0"), "balanced": ("-3", "-T0"), "maximum": ("-19", "-T0")},
}

#: Passed to every bsdtar run so an encrypted archive fails instead of prompting.
NO_PASSPHRASE = "transmute-does-not-decrypt"
ENCRYPTION_MARKERS = ("passphrase", "encrypted", "decryption")

#: Practical limits for extraction (and the inventory listing).
MAX_ENTRIES = 200_000
MAX_UNPACKED_BYTES = 64 * 1024**3
FREE_SPACE_MARGIN = 256 * 1024**2
#: Links followed for one path before it counts as a loop (Linux: 40).
MAX_LINK_HOPS = 40
#: Longest path looked up for a link (Linux: PATH_MAX).
MAX_LINK_PATH = 4096
#: Path components looked at while checking all links of one archive.
MAX_LINK_STEPS = 2_000_000


def levels_apply(target_id: str) -> bool:
    return target_id in LEVEL_OPTIONS or target_id in SINGLE_LEVELS


def validate_level(options: dict[str, Any] | Any, target_id: str | None) -> str | None:
    level = options.get("level")
    if level is None:
        return None
    if level not in LEVELS:
        raise UsageError(f"unknown compression level {level!r}", hint=f"choose one of: {', '.join(LEVELS)}")
    return level


def archive_stem(path: Path) -> str:
    """``photos`` for ``photos.tar.gz``, ``report.txt`` for ``report.txt.gz``."""
    ext = compound_extension(path)
    name = path.name
    return name[: -(len(ext) + 1)] if ext and name.lower().endswith("." + ext) and len(name) > len(ext) + 1 else name


def split_name(name: str) -> tuple[str, str]:
    """Publish stem and extension of a file name (``report.pdf`` → report, pdf;
    ``.bashrc`` and ``README`` keep the whole name as stem)."""
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or "/" in ext:
        return name, ""
    return stem, ext


# --- listing ------------------------------------------------------------------------

@dataclass(frozen=True)
class Entry:
    kind: str  # file | dir | symlink | hardlink | fifo | char | block | socket | other
    name: str  # as stored (may be unsafe)
    size: int
    link: str | None = None


@dataclass
class Inventory:
    entries: list[Entry] = field(default_factory=list)

    @property
    def files(self) -> int:
        return sum(1 for e in self.entries if e.kind in ("file", "hardlink"))

    @property
    def dirs(self) -> int:
        return len({_norm(e.name) for e in self.entries if e.kind == "dir"} - {""})

    @property
    def links(self) -> int:
        return sum(1 for e in self.entries if e.kind == "symlink")

    @property
    def total_size(self) -> int:
        return sum(e.size for e in self.entries if e.kind == "file")

    def top_level(self) -> list[tuple[str, str]]:
        """(name, kind) of the archive's top-level items, in order; implied
        parent directories count as directories."""
        seen: dict[str, str] = {}
        for e in self.entries:
            parts = _norm(e.name).split("/")
            if parts == [""]:
                continue
            head = parts[0]
            kind = e.kind if len(parts) == 1 else "dir"
            if head not in seen or kind == "dir":
                seen[head] = kind
        return list(seen.items())

    def listing(self, limit: int = 200) -> list[dict[str, Any]]:
        return [{"name": _norm(e.name) + ("/" if e.kind == "dir" else ""), "kind": e.kind, "size": e.size,
                 **({"link": e.link} if e.link else {})} for e in self.entries[:limit] if _norm(e.name)]


_KINDS = {"-": "file", "d": "dir", "l": "symlink", "h": "hardlink", "p": "fifo", "c": "char", "b": "block",
          "s": "socket"}
_LINE = re.compile(r"^(\S{10})\s+\d+\s+\S+\s+\S+\s+(\d+)\s+\S+\s+\d+\s+\S+\s(.*)$")


def parse_listing(text: str) -> Inventory:
    """Parse ``bsdtar -tv`` (ls-style: mode, links, uid, gid, size, date, name
    [-> symlink target | link to hard link target]). Unparseable lines fail."""
    inv = Inventory()
    for raw in text.splitlines():
        if not raw.strip():
            continue
        match = _LINE.match(raw)
        if not match:
            raise InvalidInputError(f"unreadable archive listing line: {raw[:120]!r}")
        mode, size, rest = match.group(1), int(match.group(2)), match.group(3)
        kind = _KINDS.get(mode[0], "other")
        link = None
        if kind == "symlink" and " -> " in rest:
            rest, link = rest.rsplit(" -> ", 1)
        elif kind == "hardlink" and " link to " in rest:
            rest, link = rest.rsplit(" link to ", 1)
        inv.entries.append(Entry(kind, rest, size, link))
        if len(inv.entries) > MAX_ENTRIES:
            raise InvalidInputError(f"the archive has more than {MAX_ENTRIES:,} entries; TRANSMUTE's limit")
    return inv


def _norm(name: str) -> str:
    """A stored name without leading ``./`` and trailing ``/``."""
    while name.startswith("./"):
        name = name[2:]
    return name.rstrip("/") if name != "." else ""


def _escapes(path: str) -> bool:
    return path.startswith("/") or ".." in path.split("/")


def _parts(path: str) -> list[str]:
    return [p for p in path.split("/") if p not in ("", ".")]


OUTSIDE = "points outside"
TOO_COMPLEX = "cannot be checked: the archive's links are too complex"


class LinkResolver:
    """Follows symbolic links one path component at a time, as the kernel
    does: a link is replaced by its target *before* a following ``..`` is
    applied. Normalising the text of a target is not enough: with
    ``sub/up -> ..``, the target ``sub/up/..`` reads like ``sub`` but is the
    folder above the root.

    ``lookup(path)`` says what is stored at a path below the root whose parent
    folders are real folders: ``("symlink", target)``, ``("dir", "")``,
    ``("ambiguous", why)``, or anything else for a file or nothing. The
    root is the archive's (or the unpacked folder's) top; a step above it is
    an escape even if the path would come back in, because the folder is
    renamed when it is published."""

    def __init__(self, lookup: Callable[[str], tuple[str, str]]) -> None:
        self._lookup = lookup
        self._steps = 0

    def problem(self, path: str, target: str) -> str | None:
        """Why the link ``path -> target`` is refused (None: it stays inside).
        A link to something missing is fine as long as it needs no ``..``
        beyond the missing name; loops and undecidable targets are refused."""
        if target.startswith("/"):
            return OUTSIDE
        todo = [*reversed(_parts(target)), *reversed(_parts(path)[:-1])]
        at: list[str] = []
        hops = 1
        unresolved = False  # `at` is a file or does not exist
        while todo:
            self._steps += 1
            if self._steps > MAX_LINK_STEPS:
                return TOO_COMPLEX
            part = todo.pop()
            if part == "..":
                if unresolved:
                    return "cannot be resolved ('..' after something that is not a folder)"
                if not at:
                    return OUTSIDE
                at.pop()
                continue
            if unresolved:
                continue
            at.append(part)
            here = "/".join(at)
            if len(here) > MAX_LINK_PATH:
                return "cannot be resolved (the path is too long)"
            kind, value = self._lookup(here)
            if kind == "symlink":
                hops += 1
                if hops > MAX_LINK_HOPS:
                    return "is part of a loop or of too long a chain of links"
                if value.startswith("/"):
                    return OUTSIDE
                at.pop()
                todo.extend(reversed(_parts(value)))
            elif kind == "ambiguous":
                return f"cannot be resolved ({here!r} {value})"
            elif kind != "dir":
                unresolved = True
        return None

    def hard_link_problem(self, path: str, target: str) -> str | None:
        """Why the hard link ``path`` to the stored entry ``target`` is
        refused. A hard link to a symlink is the same symlink at another
        place, where its target may lead elsewhere."""
        if _escapes(_norm(target)):
            return OUTSIDE
        parts = _parts(target)
        for i in range(1, len(parts) + 1):
            self._steps += 1
            if self._steps > MAX_LINK_STEPS:
                return TOO_COMPLEX
            here = "/".join(parts[:i])
            if len(here) > MAX_LINK_PATH:
                return "cannot be resolved (the path is too long)"
            kind, value = self._lookup(here)
            if kind == "ambiguous":
                return f"cannot be resolved ({here!r} {value})"
            if kind == "symlink":
                return self.problem(path, value) if i == len(parts) else f"cannot be resolved ({here!r} is a link)"
            if kind != "dir":
                break
        return None


def _inventory_lookup(inv: Inventory) -> Callable[[str], tuple[str, str]]:
    """What the archive stores at a path, for :class:`LinkResolver`. Parent
    folders may be implied. A hard link to a symlink is that symlink again, at
    another place. A name stored as different things is ambiguous: which one
    counts depends on the program that unpacks it."""
    targets: dict[str, set[str]] = {}
    dirs: set[str] = set()
    others: set[str] = set()
    for e in inv.entries:
        path = "/".join(_parts(e.name))
        original = targets.get("/".join(_parts(e.link or ""))) if e.kind == "hardlink" else None
        if e.kind == "dir":
            dirs.add(path)
        elif e.kind == "symlink" and e.link is not None:
            targets.setdefault(path, set()).add(e.link)
        elif original:
            targets.setdefault(path, set()).update(original)
        else:
            others.add(path)
    names = sorted({*targets, *dirs, *others})

    def is_dir(path: str) -> bool:
        i = bisect_left(names, path + "/")
        return path in dirs or (i < len(names) and names[i].startswith(path + "/"))

    def lookup(path: str) -> tuple[str, str]:
        found = targets.get(path)
        if found is None:
            return ("dir", "") if is_dir(path) else ("other", "")
        if len(found) > 1 or path in others or is_dir(path):
            return "ambiguous", "is stored more than once, as different things"
        return "symlink", next(iter(found))

    return lookup


def _tree_lookup(root_fd: int) -> Callable[[str], tuple[str, str]]:
    """What is on disk at a path below ``root_fd``, for :class:`LinkResolver`
    (which passes only paths whose parents are real folders)."""
    def lookup(path: str) -> tuple[str, str]:
        try:
            mode = os.stat(path, dir_fd=root_fd, follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                return "symlink", os.readlink(path, dir_fd=root_fd)
        except FileNotFoundError:
            return "missing", ""
        except OSError as exc:
            return "ambiguous", f"cannot be read: {exc.strerror}"
        return ("dir", "") if stat.S_ISDIR(mode) else ("other", "")

    return lookup


#: How ``bsdtar -tv`` separates a link's name from its target.
_LINK_SEPARATOR = {"symlink": " -> ", "hardlink": " link to "}


def safety_problems(inv: Inventory) -> list[str]:
    """Why extracting or converting this archive is refused (empty: no
    problem found). Decided from the listing alone; an unpacked folder is
    checked again on disk (:func:`iter_tree_problems`)."""
    problems: list[str] = []
    links = LinkResolver(_inventory_lookup(inv))
    for e in inv.entries:
        name = _norm(e.name) if not e.name.startswith("/") else e.name
        if _escapes(name):
            problems.append(f"entry {e.name!r} would be written outside the destination folder")
        elif e.kind in ("fifo", "char", "block", "socket", "other"):
            problems.append(f"entry {e.name!r} is a {e.kind} (special file), which TRANSMUTE does not unpack")
        elif e.link is not None and _LINK_SEPARATOR.get(e.kind, "\0") in e.name:
            # "a -> b -> c": the listing does not say where the name ends.
            problems.append(f"link {e.name!r} -> {e.link!r} cannot be read reliably (its name or target contains "
                            f"{_LINK_SEPARATOR[e.kind].strip()!r})")
        elif e.kind in _LINK_SEPARATOR and e.link is not None:
            hard = e.kind == "hardlink"
            why = links.hard_link_problem(name, e.link) if hard else links.problem(name, e.link)
            if why:
                problems.append(f"{'hard link' if hard else 'link'} {e.name[:200]!r} -> {e.link[:200]!r} {why}"
                                + (" the archive" if why == OUTSIDE else ""))
        if len(problems) >= 5:
            break
    return problems


def repeated_paths(inv: Inventory) -> list[str]:
    """Names stored more than once (non-folder entries; a TAR may hold several
    revisions of one file), or both as a folder and as a file/link. A folder
    on disk keeps only one of them."""
    seen: dict[str, int] = {}
    for e in inv.entries:
        if e.kind != "dir":
            name = _norm(e.name)
            seen[name] = seen.get(name, 0) + 1
    dirs = {_norm(e.name) for e in inv.entries if e.kind == "dir"}
    dirs |= {"/".join(n.split("/")[:i]) for n in seen for i in range(1, n.count("/") + 1)}
    return [n for n, count in seen.items() if n and (count > 1 or n in dirs)]


def distinct_paths(inv: Inventory) -> int:
    """How many files and links an extraction can produce: one per stored
    name (a repeated name ends up as one file)."""
    return len({_norm(e.name) for e in inv.entries if e.kind in ("file", "hardlink", "symlink")} - {""})


def unsupported_by_target(inv: Inventory, target_id: str) -> str | None:
    """Why ``target_id`` cannot store this archive's entries faithfully (None:
    it can). Applies to every conversion route, encrypted or not."""
    if target_id in ("zip", "7z") and any(e.kind == "hardlink" for e in inv.entries):
        return "hard links"
    return None


def count_tree(root_fd: int) -> tuple[int, int, int]:
    """(regular files, symlinks, folders) below ``root_fd``, without following
    links. A symlink to a folder is a link (``os.fwalk`` lists it among the
    folder names), never descended into."""
    files = links = dirs = 0
    for _, dirnames, filenames, dirfd in os.fwalk(".", dir_fd=root_fd, follow_symlinks=False):
        for name in dirnames + filenames:
            mode = os.stat(name, dir_fd=dirfd, follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                links += 1
            elif stat.S_ISDIR(mode):
                dirs += 1
            elif stat.S_ISREG(mode):
                files += 1
    return files, links, dirs


def extracted_tree_problems(root_fd: int, inv: Inventory) -> list[str]:
    """An extracted folder against its archive listing: only safe entry types
    (:func:`iter_tree_problems`), and one file or link for every stored name."""
    problems = iter_tree_problems(root_fd)
    if not problems:
        files, links, _ = count_tree(root_fd)
        expected = distinct_paths(inv)
        if files + links < expected:
            problems.append(f"only {files + links} of {expected} files and links were extracted")
    return problems


# --- create: manifest ---------------------------------------------------------------------

def _mtree_escape(text: str) -> str:
    """mtree names/paths: every byte outside [A-Za-z0-9._/+-] as \\ooo."""
    return "".join(chr(b) if (48 <= b <= 57 or 65 <= b <= 90 or 97 <= b <= 122 or b in b"._/+-") else f"\\{b:03o}"
                   for b in os.fsencode(text))


@dataclass
class Manifest:
    text: str
    entries: list[Entry]
    skipped: list[str]
    renamed: list[tuple[str, str]]


def _unique(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    stem, ext = split_name(name)
    n = 1
    while True:
        candidate = f"{stem} ({n})" + (f".{ext}" if ext else "")
        if candidate not in taken:
            return candidate
        n += 1


def walk_sources(sources: Sequence[str]) -> Iterable[tuple[str, str, os.stat_result | None]]:
    """(path, archive name, lstat) for every item of ``sources``, folders
    recursively in sorted order, symlinks not followed. Each source becomes a
    top-level item; a repeated top-level name gets " (1)" etc. The renamed
    pairs are yielded once as (old, new, None) after the item."""
    taken: set[str] = set()

    def walk(path: str, name: str) -> Iterable[tuple[str, str, os.stat_result | None]]:
        try:
            st = os.lstat(path)
        except OSError as exc:
            raise FileAccessError(f"cannot read {path}: {exc.strerror}") from exc
        yield path, name, st
        if stat.S_ISDIR(st.st_mode):
            try:
                children = sorted(os.listdir(path))
            except OSError as exc:
                raise FileAccessError(f"cannot read folder {path}: {exc.strerror}") from exc
            for child in children:
                yield from walk(os.path.join(path, child), f"{name}/{child}")

    for source in sources:
        base = os.path.basename(source.rstrip("/")) or "root"
        name = _unique(base, taken)
        taken.add(name)
        yield from walk(source, name)
        if name != base:
            yield base, name, None


def build_manifest(sources: Sequence[str]) -> Manifest:
    """An mtree manifest for bsdtar: each source becomes a top-level item
    (directories recursively, without following symlinks). Names are chosen
    here, never interpreted by bsdtar."""
    lines = ["#mtree"]
    entries: list[Entry] = []
    skipped: list[str] = []
    renamed: list[tuple[str, str]] = []

    def meta(st: os.stat_result) -> str:
        return f"uid={st.st_uid} gid={st.st_gid} time={st.st_mtime_ns // 1_000_000_000}.{st.st_mtime_ns % 1_000_000_000:09d}"

    for path, name, st in walk_sources(sources):
        if st is None:
            renamed.append((path, name))
            continue
        mode = f"mode={stat.S_IMODE(st.st_mode):04o}"
        if stat.S_ISDIR(st.st_mode):
            lines.append(f"./{_mtree_escape(name)} type=dir {mode} {meta(st)}")
            entries.append(Entry("dir", name, 0))
        elif stat.S_ISREG(st.st_mode):
            if not os.access(path, os.R_OK):
                raise FileAccessError(f"cannot read {path}: permission denied")
            lines.append(f"./{_mtree_escape(name)} type=file {mode} {meta(st)} size={st.st_size} "
                         f"contents={_mtree_escape(path)}")
            entries.append(Entry("file", name, st.st_size))
        elif stat.S_ISLNK(st.st_mode):
            target = os.readlink(path)
            lines.append(f"./{_mtree_escape(name)} type=link {mode} {meta(st)} link={_mtree_escape(target)}")
            entries.append(Entry("symlink", name, 0, target))
        else:
            skipped.append(name)  # FIFO, socket, device: never archived
    return Manifest("\n".join(lines) + "\n", entries, skipped, renamed)


def materialize(sources: Sequence[str], root: str) -> Manifest:
    """Copy ``sources`` into the private folder ``root`` with the same names,
    links (not followed) and skipped special files as :func:`build_manifest`,
    for tools that name entries after their working directory (7-Zip). Files
    are copied by descriptor; permissions and modification times are kept."""
    entries: list[Entry] = []
    skipped: list[str] = []
    renamed: list[tuple[str, str]] = []
    dir_times: list[tuple[str, int]] = []
    for path, name, st in walk_sources(sources):
        if st is None:
            renamed.append((path, name))
            continue
        dest = os.path.join(root, name)
        if stat.S_ISDIR(st.st_mode):
            os.mkdir(dest, 0o700)
            dir_times.append((dest, st.st_mtime_ns))
            entries.append(Entry("dir", name, 0))
            os.chmod(dest, stat.S_IMODE(st.st_mode) | 0o700)
        elif stat.S_ISREG(st.st_mode):
            src = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
                try:
                    size, offset = os.fstat(src).st_size, 0
                    while offset < size:
                        sent = os.sendfile(out, src, offset, min(1 << 24, size - offset))
                        if sent == 0:
                            break
                        offset += sent
                finally:
                    os.close(out)
            finally:
                os.close(src)
            os.chmod(dest, stat.S_IMODE(st.st_mode))
            os.utime(dest, ns=(st.st_atime_ns, st.st_mtime_ns))
            entries.append(Entry("file", name, st.st_size))
        elif stat.S_ISLNK(st.st_mode):
            target = os.readlink(path)
            os.symlink(target, dest)
            entries.append(Entry("symlink", name, 0, target))
        else:
            skipped.append(name)
    for dest, mtime in reversed(dir_times):
        os.utime(dest, ns=(mtime, mtime))
    return Manifest("", entries, skipped, renamed)


def default_archive_name(sources: Sequence[Path]) -> str:
    """One input: its name (``photos`` for a folder, ``report`` for
    ``report.pdf``). Several inputs in one folder: that folder's name.
    Otherwise ``Archive``."""
    if len(sources) == 1:
        src = sources[0]
        return src.name if src.is_dir() else (split_name(src.name)[0] or src.name)
    parents = {p.parent for p in sources}
    if len(parents) == 1:
        parent = parents.pop()
        if parent.name:
            return parent.name
    return "Archive"


def default_destination(sources: Sequence[Path]) -> Path:
    """Where a new archive goes by default: the inputs' common folder, or
    the folder of the first input when they come from different folders."""
    parents = {p.parent for p in sources}
    return parents.pop() if len(parents) == 1 else sources[0].parent


def validate_archive_name(name: str) -> str:
    name = name.strip()
    if not name or name in (".", "..") or "/" in name or "\x00" in name:
        raise UsageError(f"invalid archive name {name!r}", hint="use a plain file name without '/'")
    return name


def kind_of(path: Path) -> str:
    """archive | compressed (single file) | other."""
    try:
        fmt = detect_format(path)
    except Exception:  # noqa: BLE001 - unknown extensions are 'other'
        return "other"
    if fmt.id in SINGLE_FILE_COMPRESSION:
        return "compressed"
    return "archive" if fmt.id in READABLE else "other"


def summarize(inv: Inventory, compressed_bytes: int | None) -> dict[str, Any]:
    total = inv.total_size
    ratio = round(compressed_bytes / total, 4) if compressed_bytes is not None and total > 0 else None
    return {"files": inv.files, "dirs": inv.dirs, "links": inv.links, "unpacked_bytes": total,
            "ratio": ratio, "top_level": [n for n, _ in inv.top_level()][:20]}


def iter_tree_problems(root_fd: int) -> list[str]:
    """Problems in an unpacked tree: anything that is not a regular file, a
    folder or a symlink that stays inside the tree when followed through the
    links really on disk (:class:`LinkResolver`), and folders that cannot be
    looked into. Runs after the tool has finished: it decides what is
    published or packed again, not what the tool may write meanwhile."""
    problems: list[str] = []
    links = LinkResolver(_tree_lookup(root_fd))

    def unreadable(exc: OSError) -> None:
        problems.append(f"folder {exc.filename!r} cannot be checked: {exc.strerror}")

    for dirpath, dirnames, filenames, dirfd in os.fwalk(".", dir_fd=root_fd, follow_symlinks=False,
                                                        onerror=unreadable):
        for name in dirnames + filenames:
            rel = posixpath.normpath(posixpath.join(dirpath, name))
            st = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                why = links.problem(rel, os.readlink(name, dir_fd=dirfd))
                if why:
                    problems.append(f"link {rel} {why}" + (" the folder" if why == OUTSIDE else ""))
            elif not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
                problems.append(f"{rel} is a special file")
            if len(problems) >= 5:
                return problems
    return problems
