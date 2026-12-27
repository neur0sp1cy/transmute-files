"""Bounded, cancellable external process execution (Linux).

:func:`run_process` is the only place TRANSMUTE starts an external tool.
Guarantees, each covered by tests:

* **No shell.** ``argv`` is a sequence; ``argv[0]`` must be an *absolute*
  path to an executable regular file (not setuid/setgid, not world-writable).
* **Controlled environment.** The child gets exactly ``spec.env``; nothing is
  inherited from ``os.environ``. :func:`controlled_env` builds the standard one.
* **Limits before exec.** The tool is started through a small trusted launcher
  (``_launcher.py``, run as ``python -I -S -B``) that sets and verifies the
  required ``setrlimit`` values and ``PR_SET_PDEATHSIG`` in a fresh
  single-threaded process, then execs the tool (same PID/group/env). A
  close-on-exec status pipe reports success (``READY`` + EOF) or failure; on
  failure the tool never runs and :class:`ResourceLimitError` is raised.
* **Own process group**, terminated as a whole on timeout/cancel (``SIGTERM``,
  then ``SIGKILL`` after a grace period).
* **PID safety.** Group signals go through a pidfd opened right after spawn
  (``pidfd_send_signal`` with ``PIDFD_SIGNAL_PROCESS_GROUP``, Linux >= 6.9).
  A pidfd pins the original process, so a signal can never reach an
  unrelated group even if someone else reaped the leader and its PID was
  reused. On older kernels we fall back to ``killpg`` and only signal while
  the leader is unreaped (alive or zombie). In both cases remaining group
  members get ``SIGKILL`` *before* the leader is reaped, and nothing is
  signalled once the leader's status is lost (``ChildProcessError``).
* **Cleanup ownership from the moment of spawn.** Every path — launcher
  failure, selector setup failure, callback exception, timeout, cancellation —
  goes through the same finalizer; each close is attempted independently and
  the original exception is preserved (cleanup errors are attached as notes).
* **Bounded capture** (tail of each stream) and capped line callbacks.

Limits (documented, not hidden):

* A descendant that calls ``setsid()`` leaves the group and is not killed. If
  it keeps our pipes open we stop after ``drain_timeout`` and report
  ``termination_uncertain``; such an outcome is never ``ok``.
* ``PR_SET_PDEATHSIG`` fires when the *thread* that spawned the tool exits;
  ``run_process`` keeps that thread blocked until the tool is gone.
* No memory cgroup, namespaces or seccomp: none of this makes a decoder safe
  against malicious input. It bounds hangs, runaway output and crashes.
"""

from __future__ import annotations

import os
import re
import select
import selectors
import sys
import signal
import stat
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from transmute_core.errors import (
    DependencyMissingError,
    ExecutableChangedError,
    LaunchError,
    ResourceLimitError,
    UsageError,
)
from transmute_core.process import validate_argv

#: Interpreter and script for the trusted launcher (see ``_launcher.py``).
LAUNCHER_PYTHON = os.path.realpath(sys.executable)
LAUNCHER_SCRIPT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "_launcher.py")
LAUNCH_TIMEOUT = 10.0
DEFAULT_MAX_CAPTURE_BYTES = 64 * 1024
DEFAULT_MAX_LINE_BYTES = 8 * 1024
SAFE_PATH = "/usr/bin:/bin"
_ENV_KEY = re.compile(r"^[A-Z_][A-Z0-9_]*$")

LineCallback = Callable[[str, str], None]  # (stream name, decoded line)
STDIN_MAX = 4096  # bytes a tool may get on stdin (passwords, not data)


class CancelToken:
    """Thread-safe cancellation flag shared between a UI/caller and a job."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True)
class ProcessLimits:
    """Limits applied by the trusted launcher **before** the tool executes.

    Every limit given here is required: if the launcher cannot set and verify
    it, the tool is not executed (:class:`ResourceLimitError`)."""

    cpu_seconds: int | None = None
    file_size_bytes: int | None = None  # RLIMIT_FSIZE: largest file the child may write
    address_space_bytes: int | None = None
    open_files: int | None = None
    core_dumps: bool = False  # False => RLIMIT_CORE=0
    parent_death_signal: bool = True  # PR_SET_PDEATHSIG=SIGKILL


@dataclass(frozen=True)
class ProcessSpec:
    argv: tuple[str, ...]
    env: Mapping[str, str]
    cwd: str | None = None
    pass_fds: tuple[int, ...] = ()
    timeout: float | None = None
    term_grace: float = 2.0
    drain_timeout: float = 1.0
    max_capture_bytes: int = DEFAULT_MAX_CAPTURE_BYTES
    max_line_bytes: int = DEFAULT_MAX_LINE_BYTES
    limits: ProcessLimits = field(default_factory=ProcessLimits)
    #: (dev, ino, size, mtime_ns) of argv[0] as verified; the launcher refuses
    #: to run anything else and executes the checked descriptor itself.
    expected_executable: tuple[int, int, int, int] | None = None
    #: Bytes for the tool's stdin (a password a tool reads from its prompt).
    #: Written into a pipe before the tool starts (kernel buffer only, never a
    #: file), at most STDIN_MAX bytes; never shown in repr. None: /dev/null.
    stdin_data: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class StreamCapture:
    tail: str
    total_bytes: int
    truncated: bool


@dataclass(frozen=True)
class ProcessOutcome:
    argv: tuple[str, ...]
    pid: int
    returncode: int  # negative = killed by that signal
    stdout: StreamCapture
    stderr: StreamCapture
    timed_out: bool
    cancelled: bool
    duration: float
    pipes_held_open: bool
    status_lost: bool = False

    @property
    def termination_uncertain(self) -> bool:
        """A descendant escaped the group and held our pipes, or the leader's
        status was collected by someone else: we cannot vouch that everything
        the tool started has ended."""
        return self.pipes_held_open or self.status_lost

    @property
    def ok(self) -> bool:
        return (self.returncode == 0 and not self.timed_out and not self.cancelled
                and not self.termination_uncertain)

    def summary(self, tail_chars: int = 2000) -> dict[str, object]:
        """JSON-serialisable diagnostics with a bounded stderr tail."""
        return {
            "executable": self.argv[0],
            "returncode": self.returncode,
            "signal": _signal_name(self.returncode),
            "timed_out": self.timed_out,
            "cancelled": self.cancelled,
            "duration_s": round(self.duration, 3),
            "stderr_tail": self.stderr.tail[-tail_chars:],
            "stderr_truncated": self.stderr.truncated or len(self.stderr.tail) > tail_chars,
            "stdout_bytes": self.stdout.total_bytes,
            "stderr_bytes": self.stderr.total_bytes,
            "termination_uncertain": self.termination_uncertain,
        }


def _signal_name(returncode: int) -> str | None:
    if returncode >= 0:
        return None
    try:
        return signal.Signals(-returncode).name
    except ValueError:
        return f"SIG{-returncode}"


def controlled_env(*, tmpdir: str | None = None, extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Minimal deterministic environment for tools.

    ``HOME`` points nowhere so per-user tool configuration (e.g.
    ``~/.config/ImageMagick``) cannot change behaviour or policy; ``PATH`` is
    fixed; locale is C.UTF-8. Nothing else from the caller's environment
    (``LD_PRELOAD``, ``MAGICK_*``, proxies...) is passed through.
    """
    env = {
        "PATH": SAFE_PATH,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": "/nonexistent",
        "TMPDIR": tmpdir or "/nonexistent",
    }
    for key, value in (extra or {}).items():
        env[key] = value
    return validate_env(env)


def validate_env(env: Mapping[str, str]) -> dict[str, str]:
    clean: dict[str, str] = {}
    for key, value in env.items():
        if not isinstance(key, str) or not _ENV_KEY.match(key):
            raise UsageError(f"invalid environment variable name: {key!r}")
        if not isinstance(value, str) or "\x00" in value:
            raise UsageError(f"invalid environment value for {key}")
        clean[key] = value
    return clean


def check_executable(path: str) -> os.stat_result:
    """An explicit executable must be an absolute path to a regular, executable,
    non-setuid/setgid file that is not world-writable."""
    if not os.path.isabs(path):
        raise UsageError(f"executable must be an absolute path: {path!r}")
    try:
        st = os.stat(path)
    except FileNotFoundError as exc:
        raise DependencyMissingError(f"executable not found: {path}") from exc
    if not stat.S_ISREG(st.st_mode) or not os.access(path, os.X_OK):
        raise DependencyMissingError(f"not an executable file: {path}")
    if st.st_mode & (stat.S_ISUID | stat.S_ISGID):
        raise UsageError(f"refusing to run a setuid/setgid executable: {path}")
    if st.st_mode & stat.S_IWOTH:
        raise UsageError(f"refusing to run a world-writable executable: {path}")
    return st


class _Stream:
    def __init__(self, name: str, max_bytes: int, max_line: int, on_line: LineCallback | None) -> None:
        self.name = name
        self.max_bytes = max_bytes
        self.max_line = max_line
        self.on_line = on_line
        self.buf = bytearray()
        self.total = 0
        self.truncated = False
        self._partial = bytearray()

    def feed(self, data: bytes) -> None:
        self.total += len(data)
        self.buf += data
        if len(self.buf) > self.max_bytes:
            del self.buf[: len(self.buf) - self.max_bytes]
            self.truncated = True
        if self.on_line is None:
            return
        self._partial += data
        while True:
            nl = self._partial.find(b"\n")
            if nl < 0:
                if len(self._partial) > self.max_line:  # unterminated huge line
                    self._emit(bytes(self._partial[: self.max_line]))
                    self._partial.clear()
                return
            line = bytes(self._partial[:nl])
            del self._partial[: nl + 1]
            self._emit(line[: self.max_line])

    def finish(self) -> None:
        if self.on_line is not None and self._partial:
            self._emit(bytes(self._partial[: self.max_line]))
            self._partial.clear()

    def _emit(self, line: bytes) -> None:
        assert self.on_line is not None
        self.on_line(self.name, line.decode("utf-8", errors="replace").rstrip("\r"))

    def capture(self) -> StreamCapture:
        return StreamCapture(bytes(self.buf).decode("utf-8", errors="replace"), self.total, self.truncated)


PIDFD_SIGNAL_PROCESS_GROUP = 4  # <linux/pidfd.h>, Linux >= 6.9
_pidfd_group_supported: bool | None = None


def pidfd_group_signals_supported() -> bool:
    """Whether this kernel can signal a process group through a pidfd."""
    global _pidfd_group_supported
    if _pidfd_group_supported is None:
        try:
            fd = os.pidfd_open(os.getpid())
        except (AttributeError, OSError):
            _pidfd_group_supported = False
        else:
            try:
                # Signal 0 to "our group": ESRCH (we are not a group leader) or
                # success both mean the flag is understood; EINVAL means it is not.
                signal.pidfd_send_signal(fd, 0, None, PIDFD_SIGNAL_PROCESS_GROUP)
                _pidfd_group_supported = True
            except ProcessLookupError:
                _pidfd_group_supported = True
            except (AttributeError, OSError):
                _pidfd_group_supported = False
            finally:
                os.close(fd)
    return _pidfd_group_supported


class _Child:
    """Lifetime of one spawned leader process and its process group.

    The group is signalled only while the leader is known to be unreaped
    (running, or exited but not waited for). The signal itself is sent through
    a pidfd when the kernel supports it, so even if another waiter in this
    process reaps the leader behind our back (outside the supported contract),
    the signal reaches only the original group or nothing (``ESRCH``), never
    a group that reused the number. Without pidfd support we fall back to
    ``killpg`` under the same state rule.
    """

    RUNNING, EXITED, REAPED, LOST = "running", "exited", "reaped", "lost"

    def __init__(self, proc: subprocess.Popen[bytes]) -> None:
        self.proc = proc
        self.pid = proc.pid
        self.state = self.RUNNING
        self.swept = False
        self.pidfd: int | None = None
        if pidfd_group_signals_supported():
            try:
                self.pidfd = os.pidfd_open(proc.pid)
            except OSError:  # already reaped by someone else: never signal
                self.state = self.LOST

    def poll_exit(self, block: bool = False) -> bool:
        """Observe exit WITHOUT reaping (``WNOWAIT``). Returns True once exited."""
        if self.state != self.RUNNING:
            return True
        flags = os.WEXITED | os.WNOWAIT | (0 if block else os.WNOHANG)
        try:
            info = os.waitid(os.P_PID, self.pid, flags)
        except ChildProcessError:
            self.state = self.LOST
            return True
        except InterruptedError:  # pragma: no cover - PEP 475 retries; defensive
            return False
        if info is None:
            return False
        self.state = self.EXITED
        return True

    @property
    def group_signal_safe(self) -> bool:
        return self.state in (self.RUNNING, self.EXITED)

    def signal_group(self, sig: int) -> None:
        if not self.group_signal_safe:
            return
        try:
            if self.pidfd is not None:
                signal.pidfd_send_signal(self.pidfd, sig, None, PIDFD_SIGNAL_PROCESS_GROUP)
            else:
                os.killpg(self.pid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:  # pragma: no cover - only if the group was taken over
            pass

    def sweep(self) -> None:
        """SIGKILL whatever remains in the group while the leader is a zombie."""
        if self.state == self.EXITED and not self.swept:
            self.signal_group(signal.SIGKILL)
            self.swept = True

    def finish(self) -> None:
        """Bring the child to REAPED (or LOST): kill if still running, wait for
        exit without reaping, sweep the group, and only then reap."""
        try:
            self.poll_exit()  # notice an exit (or a foreign reap -> LOST) before signalling
            if self.state == self.RUNNING:
                self.signal_group(signal.SIGKILL)
                self.poll_exit(block=True)
            self.sweep()
            if self.state == self.EXITED:
                self.proc.wait()
                self.state = self.REAPED
            elif self.state == self.LOST:
                # Status already collected elsewhere: never signal, just let Popen
                # settle (returns immediately on ECHILD).
                try:
                    self.proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:  # pragma: no cover - would need a racing reaper
                    pass
        finally:
            if self.pidfd is not None:
                os.close(self.pidfd)
                self.pidfd = None


def _launcher_argv(spec: ProcessSpec, argv: tuple[str, ...], status_fd: int) -> tuple[str, ...]:
    limits = spec.limits
    opts = ["--status-fd", str(status_fd)]
    if not limits.core_dumps:
        opts += ["--limit", "core=0"]
    for name, value in (("fsize", limits.file_size_bytes), ("cpu", limits.cpu_seconds),
                        ("as", limits.address_space_bytes), ("nofile", limits.open_files)):
        if value is not None:
            opts += ["--limit", f"{name}={int(value)}"]
    if limits.parent_death_signal:
        opts.append("--pdeathsig")
    if spec.expected_executable is not None:
        opts += ["--expect", ":".join(str(int(x)) for x in spec.expected_executable)]
    return (LAUNCHER_PYTHON, "-I", "-S", "-B", LAUNCHER_SCRIPT, *opts, "--", *argv)


def _read_status(child: _Child, status_r: int, deadline: float, cancel: CancelToken | None) -> bytes:
    """Read the launcher status pipe until EOF (exec or failure)."""
    data = b""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LaunchError("launcher did not report status in time", details={"received": data[:200].decode(
                "utf-8", "replace")})
        if cancel is not None and cancel.cancelled:
            return data  # caller handles cancellation; child is killed in finish()
        ready, _, _ = select.select([status_r], [], [], min(0.05, remaining))
        if ready:
            chunk = os.read(status_r, 4096)
            if not chunk:
                return data
            data += chunk
            if len(data) > 4096:
                raise LaunchError("launcher status message too large")


def _launch_error(executable: str, status: bytes) -> LaunchError:
    text = status.decode("utf-8", "replace").strip()
    kind, message = "none", text or "launcher exited without reporting status"
    if "ERR " in text:
        _, _, rest = text.partition("ERR ")
        kind, _, message = rest.partition(" ")
    details = {"launcher_status": text[:500], "kind": kind}
    if kind == "identity":
        return ExecutableChangedError(f"refusing to run {executable}: {message}", details=details)
    if kind in {"limit", "pdeathsig"}:
        return ResourceLimitError(f"could not launch {executable} with required limits: {message}", details=details)
    return LaunchError(f"could not launch {executable}: {message}", details=details)


def _close_all(closers: list[tuple[str, Callable[[], object]]]) -> list[BaseException]:
    """Run every closer independently; collect (not raise) their failures."""
    errors: list[BaseException] = []
    for _name, close in closers:
        try:
            close()
        except BaseException as exc:  # noqa: BLE001 - finalizers must all be attempted
            errors.append(exc)
    return errors


def run_process(
    spec: ProcessSpec,
    *,
    cancel: CancelToken | None = None,
    on_line: LineCallback | None = None,
) -> ProcessOutcome:
    """Run ``spec`` to completion, timeout or cancellation.

    Tool failure is reported in the returned :class:`ProcessOutcome`, never
    raised. Raises :class:`UsageError`/:class:`DependencyMissingError` for an
    invalid spec, :class:`LaunchError` (subclasses :class:`ResourceLimitError`,
    :class:`ExecutableChangedError`) if the launcher could not start exactly
    the verified tool with the required limits (the tool is then never
    executed), and re-raises any
    exception from ``on_line`` — in every case only after the child and its
    process group have been terminated and the leader reaped.

    ``on_line`` runs synchronously in the supervision loop; it must be fast.
    Slow observers belong behind a dispatcher (see ``transmute_files.jobs``).
    """
    argv = tuple(validate_argv(spec.argv))
    check_executable(argv[0])
    check_executable(LAUNCHER_PYTHON)
    if not os.path.isfile(LAUNCHER_SCRIPT):
        raise LaunchError(f"launcher script missing: {LAUNCHER_SCRIPT}")
    env = validate_env(spec.env)
    if spec.max_capture_bytes <= 0 or spec.max_line_bytes <= 0:
        raise UsageError("capture limits must be positive")

    stdin: int = subprocess.DEVNULL
    stdin_r = -1
    if spec.stdin_data is not None:
        if len(spec.stdin_data) > STDIN_MAX:
            raise UsageError(f"stdin data is limited to {STDIN_MAX} bytes")
        # Fits the pipe buffer (>= 4 KiB on Linux), so it is written before the
        # tool runs and the write end is closed: the tool reads it, then EOF.
        stdin_r, stdin_w = os.pipe2(os.O_CLOEXEC)
        try:
            os.write(stdin_w, spec.stdin_data)
        finally:
            os.close(stdin_w)
        stdin = stdin_r
    status_r, status_w = os.pipe2(os.O_CLOEXEC)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(  # noqa: S603 - argv list, shell=False, explicit executable
            _launcher_argv(spec, argv, status_w),
            executable=LAUNCHER_PYTHON,
            shell=False,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=spec.cwd,
            pass_fds=(*spec.pass_fds, status_w),
            close_fds=True,
            start_new_session=True,
        )
    except BaseException as exc:
        for fd in (status_r, status_w):
            os.close(fd)
        if stdin_r >= 0:
            os.close(stdin_r)
        if isinstance(exc, FileNotFoundError):
            raise DependencyMissingError(f"cannot start launcher: {exc.strerror}") from exc
        raise
    # ---- cleanup ownership of the child starts HERE, before anything else ----
    child = _Child(proc)
    if stdin_r >= 0:
        os.close(stdin_r)  # the child holds its own copy
    sel: selectors.BaseSelector | None = None
    streams: dict[int, _Stream] = {}
    timed_out = cancelled = False
    pipes_held_open = False
    primary: BaseException | None = None
    try:
        os.close(status_w)
        status_w = -1
        deadline = started + spec.timeout if spec.timeout is not None else None
        status = _read_status(child, status_r, min(deadline or float("inf"), started + LAUNCH_TIMEOUT), cancel)
        if not (cancel is not None and cancel.cancelled):
            if status != b"READY\n":
                raise _launch_error(argv[0], status)

        sel = selectors.DefaultSelector()
        for pipe, name in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
            assert pipe is not None
            fd = pipe.fileno()
            streams[fd] = _Stream(name, spec.max_capture_bytes, spec.max_line_bytes, on_line)
            os.set_blocking(fd, False)
            sel.register(fd, selectors.EVENT_READ)

        term_sent_at: float | None = None
        killed = False
        exited_at: float | None = None
        while True:
            for key, _ in sel.select(timeout=0.05):
                try:
                    data = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if data:
                    streams[key.fd].feed(data)
                else:
                    sel.unregister(key.fd)

            now = time.monotonic()
            if exited_at is None and child.poll_exit():
                exited_at = now
            if exited_at is None:
                if term_sent_at is None:
                    if deadline is not None and now >= deadline:
                        timed_out = True
                    elif cancel is not None and cancel.cancelled:
                        cancelled = True
                    if timed_out or cancelled:
                        child.signal_group(signal.SIGTERM)
                        term_sent_at = now
                elif not killed and now - term_sent_at >= spec.term_grace:
                    child.signal_group(signal.SIGKILL)
                    killed = True
                continue
            child.sweep()  # leader is a zombie: group signal still safe
            if not sel.get_map():
                break
            if now - exited_at >= spec.drain_timeout:
                pipes_held_open = True  # an escaped descendant holds our pipes
                break
    except BaseException as exc:  # noqa: BLE001 - re-raised below after cleanup
        primary = exc

    cleanup_errors = _close_all([
        ("child", child.finish),
        ("streams", lambda: [s.finish() for s in streams.values()]),
        ("selector", lambda: sel.close() if sel is not None else None),
        ("stdout", lambda: proc.stdout.close() if proc.stdout else None),
        ("stderr", lambda: proc.stderr.close() if proc.stderr else None),
        ("status_r", lambda: os.close(status_r)),
        ("status_w", lambda: os.close(status_w) if status_w >= 0 else None),
    ])
    if primary is not None:
        for err in cleanup_errors:
            if hasattr(primary, "add_note"):
                primary.add_note(f"additionally, cleanup failed: {err!r}")
        raise primary
    if cleanup_errors:
        raise cleanup_errors[0]

    out, err = (s.capture() for s in streams.values())
    return ProcessOutcome(
        argv=argv,
        pid=proc.pid,
        returncode=proc.returncode if proc.returncode is not None else -1,
        stdout=out,
        stderr=err,
        timed_out=timed_out,
        cancelled=cancelled,
        duration=time.monotonic() - started,
        pipes_held_open=pipes_held_open,
        status_lost=child.state == _Child.LOST,
    )


def run_probe(
    argv: Sequence[str], *, env: Mapping[str, str] | None = None, timeout: float = 20.0,
    max_capture_bytes: int = 1024 * 1024, expected_executable: tuple[int, int, int, int] | None = None,
) -> ProcessOutcome:
    """Convenience for short capability probes (``-list format``, ``-encoders``)."""
    return run_process(ProcessSpec(
        argv=tuple(argv), env=env if env is not None else controlled_env(), timeout=timeout,
        max_capture_bytes=max_capture_bytes, expected_executable=expected_executable,
    ))
