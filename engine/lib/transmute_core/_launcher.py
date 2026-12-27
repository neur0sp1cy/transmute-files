"""Trusted launcher: apply resource limits, then exec the external tool.

Run by :mod:`transmute_core.runner` as::

    <python> -I -S -B _launcher.py --status-fd N [--limit NAME=VALUE ...] [--pdeathsig]
        [--expect DEV:INO:SIZE:MTIME_NS] -- /abs/tool args...

Why: limits must be in place *before* the converter executes. ``preexec_fn``
is unsafe in a multithreaded parent, and ``prlimit`` from the parent after
spawn leaves a window. This launcher runs in a fresh, single-threaded process
started in the tool's own session, so ``setrlimit`` is safe; the tool then
replaces it via ``execv`` (same PID, same process group, same environment).

Status protocol over ``--status-fd`` (marked close-on-exec before ``execv``):

* writes ``READY\\n`` once every limit is set *and verified*, then execs; a
  successful exec closes the fd, so the parent reads exactly ``READY\\n``+EOF;
* on any failure writes ``ERR <kind> <message>\\n`` (kind: ``usage``,
  ``limit``, ``pdeathsig``, ``identity``, ``exec``) and exits 127 without
  executing the tool; if exec itself fails the parent reads
  ``READY\\nERR exec ...``.

Executable pinning (``--expect``): the target is opened once
(``O_NOFOLLOW``), checked on the open descriptor (regular file, not
setuid/setgid, not world-writable, and device/inode/size/mtime equal to the
identity verified by the capability probe), and then **that descriptor** is
executed — ``fexecve`` for binaries, ``/proc/self/fd/N`` for ``#!`` scripts
(the descriptor is left inheritable so the interpreter can read it). What
runs is the inode that was checked. A script's interpreter is not pinned.

Anything other than exactly ``READY\\n`` followed by EOF is a failure.

This file must stay stdlib-only and must not import TRANSMUTE modules (it is
executed by path with ``-I -S``, i.e. without site-packages).
"""

import ctypes
import os
import resource
import signal
import stat
import sys

LIMITS = {
    "core": resource.RLIMIT_CORE,
    "fsize": resource.RLIMIT_FSIZE,
    "cpu": resource.RLIMIT_CPU,
    "as": resource.RLIMIT_AS,
    "nofile": resource.RLIMIT_NOFILE,
}
PR_SET_PDEATHSIG = 1


def _fail(status_fd, message, kind="usage"):
    try:
        os.write(status_fd, (f"ERR {kind} " + message.replace("\n", " ") + "\n").encode("utf-8", "replace"))
    except OSError:
        pass
    os._exit(127)


def main(argv):
    status_fd = -1
    try:
        if "--" not in argv:
            raise ValueError("missing -- separator")
        sep = argv.index("--")
        opts, target = argv[:sep], argv[sep + 1:]
        limits = []
        pdeathsig = False
        expect = None
        i = 0
        while i < len(opts):
            if opts[i] == "--status-fd":
                status_fd = int(opts[i + 1])
                i += 2
            elif opts[i] == "--limit":
                name, _, value = opts[i + 1].partition("=")
                if name not in LIMITS:
                    raise ValueError(f"unknown limit {name!r}")
                limits.append((name, int(value)))
                i += 2
            elif opts[i] == "--pdeathsig":
                pdeathsig = True
                i += 1
            elif opts[i] == "--expect":
                expect = tuple(int(x) for x in opts[i + 1].split(":"))
                if len(expect) != 4:
                    raise ValueError("--expect needs DEV:INO:SIZE:MTIME_NS")
                i += 2
            else:
                raise ValueError(f"unknown launcher option {opts[i]!r}")
        if status_fd < 0:
            raise ValueError("missing --status-fd")
        if not target or not os.path.isabs(target[0]):
            raise ValueError("target executable must be an absolute path")
    except (ValueError, IndexError) as exc:
        _fail(status_fd if status_fd >= 0 else 2, f"launcher usage: {exc}")

    for name, value in limits:
        res = LIMITS[name]
        try:
            resource.setrlimit(res, (value, value))
        except (ValueError, OSError) as exc:
            _fail(status_fd, f"cannot set limit {name}={value}: {exc}", "limit")
        if resource.getrlimit(res) != (value, value):
            _fail(status_fd, f"limit {name}={value} did not take effect: {resource.getrlimit(res)}", "limit")

    if pdeathsig:
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
                raise OSError(ctypes.get_errno(), "prctl failed")
            if os.getppid() == 1:  # parent already gone before prctl took effect
                _fail(status_fd, "parent exited during launch", "pdeathsig")
        except (OSError, AttributeError) as exc:
            _fail(status_fd, f"cannot set parent-death signal: {exc}", "pdeathsig")

    exe_fd = -1
    script = False
    if expect is not None:
        try:
            exe_fd = os.open(target[0], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NOCTTY)
            st = os.fstat(exe_fd)
        except OSError as exc:
            _fail(status_fd, f"cannot open {target[0]}: {exc.strerror}", "identity")
        if not stat.S_ISREG(st.st_mode):
            _fail(status_fd, f"{target[0]} is not a regular file", "identity")
        if st.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_IWOTH):
            _fail(status_fd, f"{target[0]} is setuid/setgid or world-writable", "identity")
        actual = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        if actual != expect:
            _fail(status_fd, f"{target[0]} changed since it was verified (expected {expect}, found {actual})",
                  "identity")
        script = os.pread(exe_fd, 2, 0) == b"#!"
        if script:
            os.set_inheritable(exe_fd, True)  # the interpreter opens /proc/self/fd/N

    try:
        os.set_inheritable(status_fd, False)  # closes on successful exec
        os.write(status_fd, b"READY\n")
        if exe_fd < 0:
            os.execv(target[0], target)
        elif script:
            os.execve(f"/proc/self/fd/{exe_fd}", target, os.environ)
        else:
            os.execve(exe_fd, target, os.environ)  # fexecve: exactly the checked inode
    except OSError as exc:
        _fail(status_fd, f"exec {target[0]} failed: {exc.strerror}", "exec")


if __name__ == "__main__":
    main(sys.argv[1:])
