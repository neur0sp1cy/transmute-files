"""File identity verification, private staging and non-replacing publication.

All operations after validation are **file-descriptor relative**: once the
input file and destination directory have been opened and their identity
(device + inode) confirmed, later steps use those descriptors, not paths. A
path component renamed or replaced afterwards cannot redirect them.

Publication never replaces an existing name:

1. ``linkat(2)`` (``os.link`` with ``src_dir_fd``/``dst_dir_fd``,
   ``follow_symlinks=False``) creates the final name as a hard link to the
   verified staged file. It fails with ``EEXIST`` if *anything* — a file, a
   directory, a symlink, a dangling symlink — already has that name; the next
   candidate (``name (1).ext`` ...) is then tried.
2. If the filesystem does not support hard links (``EPERM``/``EOPNOTSUPP``/
   ``EMLINK``, e.g. some FAT/FUSE mounts), ``renameat2(2)`` with
   ``RENAME_NOREPLACE`` is used instead (glibc, via ctypes).
3. If neither is supported the job fails (``publish_failed``). There is no
   fallback to an unconditional ``rename``/``os.replace``.

The staging area is created *inside* the verified destination directory so
link/rename never cross filesystems.

Durability: the staged file is ``fsync``\\ ed before publication and the
destination directory is ``fsync``\\ ed after. After a crash or power loss
the final name either does not exist or names the complete, verified file;
a leftover hidden ``.transmute-job-*`` directory may remain and is safe to
delete. Filesystems that do not honour ``fsync`` weaken this.
"""

from __future__ import annotations

import ctypes
import errno
import os
import secrets
import stat
from dataclasses import dataclass
from typing import Any

from transmute_core.errors import FileAccessError, InputChangedError, PublishError
from transmute_core.paths import MAX_COLLISION_ATTEMPTS, candidate_name

STAGING_PREFIX = ".transmute-job-"
RENAME_NOREPLACE = 1  # <linux/fs.h>
_LINK_UNSUPPORTED = {errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EMLINK, errno.ENOSYS}


@dataclass(frozen=True)
class FileIdentity:
    """What "the same file" means for a job: same inode on the same device,
    same type, size and modification time (nanoseconds).

    ``ctime`` is deliberately excluded (it changes on chmod/link without
    content changes). A same-user process can still alter content and restore
    mtime; this check detects accidents and races, not a hostile same-user
    adversary."""

    dev: int
    ino: int
    size: int
    mtime_ns: int
    file_type: int

    @classmethod
    def from_stat(cls, st: os.stat_result) -> FileIdentity:
        return cls(st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, stat.S_IFMT(st.st_mode))

    def differences(self, st: os.stat_result) -> dict[str, Any]:
        other = FileIdentity.from_stat(st)
        return {
            name: {"expected": getattr(self, name), "actual": getattr(other, name)}
            for name in ("dev", "ino", "size", "mtime_ns", "file_type")
            if getattr(self, name) != getattr(other, name)
        }

    def to_dict(self) -> dict[str, int]:
        return {"dev": self.dev, "ino": self.ino, "size": self.size, "mtime_ns": self.mtime_ns}


@dataclass(frozen=True)
class DirIdentity:
    dev: int
    ino: int

    @classmethod
    def from_stat(cls, st: os.stat_result) -> DirIdentity:
        return cls(st.st_dev, st.st_ino)


def snapshot_file(path: str | os.PathLike[str]) -> FileIdentity:
    return FileIdentity.from_stat(os.stat(path))


def snapshot_dir(path: str | os.PathLike[str]) -> DirIdentity:
    return DirIdentity.from_stat(os.stat(path))


def open_verified_input(path: str | os.PathLike[str], expected: FileIdentity) -> int:
    """Open the canonical input and confirm it is still the expected file.

    ``O_NOFOLLOW`` refuses a symlink at the final component; ``O_NONBLOCK``
    prevents a FIFO swapped in at that name from blocking the open. The type
    and identity are then checked on the *open descriptor* (``fstat``), so
    the result refers to exactly the inode that was verified.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY
    try:
        fd = os.open(path, flags)
    except FileNotFoundError as exc:
        raise InputChangedError(f"input file disappeared: {path}") from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise InputChangedError(f"input path is now a symlink: {path}") from exc
        raise FileAccessError(f"cannot open input {path}: {exc.strerror}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise InputChangedError(f"input is no longer a regular file: {path}")
        diff = expected.differences(st)
        if diff:
            raise InputChangedError(
                f"input file changed since the job was prepared: {path}",
                details={"changed": diff},
            )
        os.set_blocking(fd, True)
        return fd
    except BaseException:
        os.close(fd)
        raise


def check_input_unchanged(fd: int, expected: FileIdentity, path: str) -> None:
    """Re-check the open input after the tool ran (detects modification during conversion)."""
    diff = expected.differences(os.fstat(fd))
    if diff:
        raise InputChangedError(f"input file was modified during conversion: {path}", details={"changed": diff})


def open_verified_dir(path: str | os.PathLike[str], expected: DirIdentity) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise InputChangedError(f"output directory is no longer accessible: {path} ({exc.strerror})") from exc
    st = os.fstat(fd)
    if (st.st_dev, st.st_ino) != (expected.dev, expected.ino):
        os.close(fd)
        raise InputChangedError(f"output directory changed since the job was prepared: {path}")
    if not os.access(path, os.W_OK | os.X_OK):
        os.close(fd)
        raise FileAccessError(f"output directory is not writable: {path}")
    return fd


class StagingArea:
    """A private ``0700`` job directory inside the destination directory::

        <dest>/.transmute-job-<random>/
            out/   <- the tool's working directory; only the result may appear here
            tmp/   <- TMPDIR for the tool; never inspected or published

    Created and removed relative to ``dest_fd``; never exposed under a
    user-visible name.
    """

    def __init__(self, dest_fd: int, dest_path: str) -> None:
        self.dest_fd = dest_fd
        self.name = STAGING_PREFIX + secrets.token_hex(8)
        os.mkdir(self.name, 0o700, dir_fd=dest_fd)
        self._closed = False
        try:
            self.job_fd = os.open(self.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                  dir_fd=dest_fd)
            os.mkdir("out", 0o700, dir_fd=self.job_fd)
            os.mkdir("tmp", 0o700, dir_fd=self.job_fd)
            self.out_fd = os.open("out", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                  dir_fd=self.job_fd)
        except BaseException:
            self.cleanup()
            raise
        self.tmp_path = os.path.join(dest_path, self.name, "tmp")

    def child_cwd(self) -> str:
        """Path the *child* uses as cwd. Resolved through the inherited
        ``out_fd`` (must be in ``pass_fds``), so it is pinned to this directory
        even if a path component is renamed."""
        return f"/proc/self/fd/{self.out_fd}"

    def entries(self) -> list[str]:
        # Rewind first (lseek to 0 is rewinddir). ``out_fd`` was opened before
        # the tool created its output, and btrfs snapshots a directory's
        # entries when it is opened, refreshing them only on a seek: without
        # the rewind the first listing is empty and every conversion into a
        # btrfs directory failed verification. tmpfs/ext4 don't need it.
        os.lseek(self.out_fd, 0, os.SEEK_SET)
        return sorted(os.listdir(self.out_fd))

    def lstat(self, name: str) -> os.stat_result:
        return os.stat(name, dir_fd=self.out_fd, follow_symlinks=False)

    def read_head(self, name: str, size: int = 64) -> bytes:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.out_fd)
        try:
            return os.pread(fd, size, 0)
        finally:
            os.close(fd)

    def fsync(self, name: str) -> None:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.out_fd)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def cleanup(self) -> None:
        """Remove the staging directory. Idempotent. Raises ``OSError`` if it
        could not be removed completely (callers record this; it never affects
        a publication that already happened)."""
        if self._closed:
            return
        self._closed = True
        errors: list[OSError] = []
        for attr in ("out_fd", "job_fd"):
            fd = getattr(self, attr, None)
            if fd is not None:
                try:
                    os.close(fd)
                except OSError as exc:  # pragma: no cover - EBADF would be a bug
                    errors.append(exc)
        try:
            remove_tree(self.dest_fd, self.name)
        except FileNotFoundError:
            pass
        except OSError as exc:
            errors.append(exc)
        if errors:
            raise errors[0]

    def __enter__(self) -> StagingArea:
        return self

    def __exit__(self, *exc: object) -> None:
        self.cleanup()


def remove_tree(parent_fd: int, name: str) -> None:
    """Remove ``name`` (relative to ``parent_fd``) recursively without ever
    following a symlink. Directories are opened with ``O_NOFOLLOW`` and given
    owner ``rwx`` (``fchmod``) before listing, so content a tool left
    read-only can still be removed. Raises the first ``OSError`` encountered
    after attempting everything else."""
    first_error: OSError | None = None
    try:
        st = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(st.st_mode):
        os.unlink(name, dir_fd=parent_fd)
        return
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
    try:
        try:
            os.fchmod(fd, stat.S_IRWXU)
        except OSError as exc:
            first_error = exc
        for entry in list(os.scandir(fd)):
            try:
                if entry.is_dir(follow_symlinks=False):
                    remove_tree(fd, entry.name)
                else:
                    os.unlink(entry.name, dir_fd=fd)
            except OSError as exc:
                first_error = first_error or exc
    finally:
        os.close(fd)
    try:
        os.rmdir(name, dir_fd=parent_fd)
    except OSError as exc:
        raise first_error or exc from None
    if first_error is not None:  # pragma: no cover - rmdir would have failed
        raise first_error


def _renameat2_noreplace(src_dir_fd: int, src: str, dst_dir_fd: int, dst: str) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    func = getattr(libc, "renameat2", None)
    if func is None:
        raise OSError(errno.ENOSYS, "renameat2 not available")
    func.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    func.restype = ctypes.c_int
    if func(src_dir_fd, os.fsencode(src), dst_dir_fd, os.fsencode(dst), RENAME_NOREPLACE) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def publish_noreplace(
    src_dir_fd: int,
    src_name: str,
    dst_dir_fd: int,
    stem: str,
    extension: str,
    *,
    max_attempts: int = MAX_COLLISION_ATTEMPTS,
) -> str:
    """Publish ``src_name`` under the first free ``stem[ (n)].ext`` in ``dst_dir_fd``.

    Returns the final name. Never replaces an existing entry of any kind.
    """
    use_rename = False
    for index in range(max_attempts):
        candidate = candidate_name(stem, extension, index)
        try:
            if use_rename:
                _renameat2_noreplace(src_dir_fd, src_name, dst_dir_fd, candidate)
            else:
                os.link(src_name, candidate, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd, follow_symlinks=False)
        except FileExistsError:
            continue
        except OSError as exc:
            if not use_rename and exc.errno in _LINK_UNSUPPORTED:
                use_rename = True
                try:
                    _renameat2_noreplace(src_dir_fd, src_name, dst_dir_fd, candidate)
                except FileExistsError:
                    continue
                except OSError as exc2:
                    raise _unsupported(exc2) from exc2
            elif use_rename and exc.errno in {errno.EINVAL, errno.ENOSYS}:
                raise _unsupported(exc) from exc
            else:
                raise PublishError(f"cannot publish output: {exc.strerror}", details={"errno": exc.errno}) from exc
        try:
            os.fsync(dst_dir_fd)
        except OSError:
            pass  # durability best effort; the name is already published atomically
        return candidate
    raise PublishError(f"no free output name for {stem}.{extension} after {max_attempts} attempts")


def publish_dir_noreplace(
    src_dir_fd: int,
    src_name: str,
    dst_dir_fd: int,
    stem: str,
    *,
    max_attempts: int = MAX_COLLISION_ATTEMPTS,
) -> str:
    """Publish the staged directory ``src_name`` under the first free
    ``stem[ (n)]`` in ``dst_dir_fd`` with ``renameat2(RENAME_NOREPLACE)``
    (directories cannot be hard-linked). Never replaces an existing entry.
    Staging lives inside the destination directory, so this is one atomic
    rename on the same file system."""
    for index in range(max_attempts):
        candidate = candidate_name(stem, "", index)
        try:
            _renameat2_noreplace(src_dir_fd, src_name, dst_dir_fd, candidate)
        except FileExistsError:
            continue
        except OSError as exc:
            if exc.errno in {errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOTSUP}:
                raise _unsupported(exc) from exc
            raise PublishError(f"cannot publish output: {exc.strerror}", details={"errno": exc.errno}) from exc
        try:
            os.fsync(dst_dir_fd)
        except OSError:
            pass
        return candidate
    raise PublishError(f"no free output name for {stem} after {max_attempts} attempts")


def _unsupported(exc: OSError) -> PublishError:
    if exc.errno in {errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOTSUP}:
        return PublishError(
            "the destination filesystem supports neither hard links nor non-replacing rename",
            hint="choose an output directory on a local Linux filesystem (ext4, btrfs, xfs, tmpfs)",
            details={"errno": exc.errno},
        )
    return PublishError(f"cannot publish output: {exc.strerror}", details={"errno": exc.errno})
