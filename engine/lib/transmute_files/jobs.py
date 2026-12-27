"""File conversion jobs: lifecycle, events and the safe job runner.

Lifecycle (transitions are enforced)::

    PENDING -> VALIDATING -> RUNNING -> VERIFYING -> PUBLISHING -> COMPLETED
       any state before PUBLISHING -> FAILED | CANCELLED;  PUBLISHING -> FAILED

* Cancellation is honoured until PUBLISHING starts.
* **COMPLETED if and only if the output was published.** Nothing that happens
  after publication (observer failures, cleanup failures, pathname checks) can
  turn a published result into FAILED, and nothing before it can produce
  COMPLETED.

Authoritative record vs. observers
----------------------------------
Every event is first appended to the job's **authoritative record**
(``JobResult.events``): ``seq`` strictly increases and there is exactly one
``result`` event, always last. Observer callbacks receive copies through a
separate dispatcher thread:

* callbacks never run in the supervision loop, so a slow or blocked callback
  cannot stall timeout/cancellation handling;
* ``state``/``result`` events are always queued; ``progress``/``log`` events
  are dropped when more than ``observer_queue`` are pending (counted);
* exceptions raised by a callback are caught and recorded in
  ``JobResult.observer`` (count + first few messages); they never change the
  job's outcome;
* ``run()`` waits at most ``observer_drain_timeout`` for delivery to finish
  and reports whether it did (``observer["drained"]``).

Output pathname
---------------
Publication is relative to the verified destination directory descriptor. The
returned ``output`` is a pathname only when it was checked to refer to the
published file: ``output_path_status`` is ``"verified"`` (the reported
directory path), ``"relocated"`` (the directory was renamed; its current path,
re-checked by identity) or ``"unavailable"`` (``output`` is ``None``; the file
exists in the directory that was verified, identified by
``output_identity``/``output_name``). Nothing is moved or deleted to make a
pathname "work".
"""

from __future__ import annotations

import collections
import json
import os
import secrets
import stat
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from transmute_core.errors import (
    CapabilityError,
    DestinationChangedError,
    ExternalToolError,
    InputChangedError,
    InternalError,
    InvalidInputError,
    JobCancelledError,
    ToolTimeoutError,
    TransmuteError,
    VerificationError,
)
from transmute_core.publish import (
    DirIdentity,
    FileIdentity,
    StagingArea,
    check_input_unchanged,
    open_verified_dir,
    open_verified_input,
    publish_dir_noreplace,
    publish_noreplace,
)
from transmute_core.runner import CancelToken, ProcessLimits, ProcessSpec, controlled_env, run_process
from transmute_files import signatures
from transmute_files.backend import Backend, ConversionRequest
from transmute_files.capabilities import CapabilityLevel, CapabilityProbe, ResolvedTool, RouteVerification
from transmute_files.execution import DEFAULT_JOB_TIMEOUT, ExecutableBackend, ExecutionContext, raise_for_interruption


class JobState(str, Enum):
    PENDING = "pending"
    VALIDATING = "validating"
    RUNNING = "running"
    VERIFYING = "verifying"
    PUBLISHING = "publishing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def terminal(self) -> bool:
        return self in TERMINAL_STATES


TERMINAL_STATES = frozenset({JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED})

TRANSITIONS: Mapping[JobState, frozenset[JobState]] = {
    JobState.PENDING: frozenset({JobState.VALIDATING, JobState.FAILED, JobState.CANCELLED}),
    JobState.VALIDATING: frozenset({JobState.RUNNING, JobState.FAILED, JobState.CANCELLED}),
    JobState.RUNNING: frozenset({JobState.VERIFYING, JobState.FAILED, JobState.CANCELLED}),
    JobState.VERIFYING: frozenset({JobState.PUBLISHING, JobState.FAILED, JobState.CANCELLED}),
    JobState.PUBLISHING: frozenset({JobState.COMPLETED, JobState.FAILED}),
    JobState.COMPLETED: frozenset(),
    JobState.FAILED: frozenset(),
    JobState.CANCELLED: frozenset(),
}

ESSENTIAL_EVENTS = frozenset({"state", "result"})


@dataclass(frozen=True)
class JobEvent:
    job_id: str
    seq: int
    time: float
    kind: str  # "state" | "progress" | "log" | "result"
    state: JobState
    data: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"event": self.kind, "job": self.job_id, "seq": self.seq, "time": round(self.time, 6),
                "state": self.state.value, **self.data}

    def to_json_line(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))


EventCallback = Callable[[JobEvent], None]


@dataclass(frozen=True)
class PreparedJob:
    """Everything decided before execution; produced only by
    :meth:`BackendRegistry.prepare_job` for a route whose checks passed."""

    job_id: str
    backend: Backend
    request: ConversionRequest
    output_dir: Path  # canonical
    output_stem: str
    input_identity: FileIdentity
    output_dir_identity: DirIdentity
    route: RouteVerification
    # --- archives (M5); defaults keep the one-file-in, one-file-out model ---
    #: Several inputs (files and directories) instead of one input file: their
    #: canonical paths and identities, re-checked when the job starts and ends.
    #: No input descriptor is opened (``ctx.input_fd`` is -1).
    sources: tuple[Path, ...] = ()
    source_identities: tuple[FileIdentity | DirIdentity, ...] = ()
    #: Published extension when it is not the target format's (``report.txt``
    #: compressed is ``report.txt.gz``: stem ``report.txt``, extension ``gz``).
    output_extension: str | None = None
    #: The output is whatever the backend extracted — a file or a directory,
    #: named by ``ExecutableBackend.extracted_output`` — not ``output.<ext>``.
    extracts: bool = False

    @property
    def tools(self) -> dict[str, ResolvedTool]:
        return {t.name: t for t in self.route.tools}


@dataclass(frozen=True)
class JobResult:
    job_id: str
    state: JobState
    output: Path | None  # only a pathname checked to refer to the published file
    error: dict[str, Any] | None
    published: bool = False
    output_name: str | None = None
    output_path_status: str | None = None  # "verified" | "relocated" | "unavailable"
    output_identity: dict[str, int] | None = None
    warnings: tuple[dict[str, Any], ...] = ()
    observer: Mapping[str, Any] = field(default_factory=dict)
    events: tuple[JobEvent, ...] = ()

    @property
    def ok(self) -> bool:
        return self.state is JobState.COMPLETED

    def to_dict(self) -> dict[str, Any]:
        return {
            "job": self.job_id,
            "state": self.state.value,
            "published": self.published,
            "output": str(self.output) if self.output else None,
            "output_name": self.output_name,
            "output_path_status": self.output_path_status,
            "output_identity": self.output_identity,
            "error": self.error,
            "warnings": list(self.warnings),
            "observer": dict(self.observer),
        }


@dataclass(frozen=True)
class JobOptions:
    timeout: float = DEFAULT_JOB_TIMEOUT  # one monotonic deadline for the whole job
    max_output_bytes: int = 16 * 1024**3
    capture_bytes: int = 64 * 1024
    term_grace: float = 2.0
    progress_interval: float = 0.25
    max_log_events: int = 200
    observer_queue: int = 256
    observer_drain_timeout: float = 5.0


def new_job_id() -> str:
    return secrets.token_hex(8)


class _ObserverDispatcher:
    """Delivers events to a callback on its own daemon thread, isolating the
    job from slow, blocking or failing observers."""

    MAX_RECORDED_ERRORS = 5

    def __init__(self, callback: EventCallback, max_pending: int) -> None:
        self.callback = callback
        self.max_pending = max_pending
        self.queue: collections.deque[JobEvent] = collections.deque()
        self.cond = threading.Condition()
        self.closed = False
        self.delivered = 0
        self.dropped = 0
        self.error_count = 0
        self.errors: list[str] = []
        self.thread = threading.Thread(target=self._loop, name="transmute-job-observer", daemon=True)
        self.thread.start()

    def offer(self, event: JobEvent) -> None:
        with self.cond:
            if event.kind not in ESSENTIAL_EVENTS and len(self.queue) >= self.max_pending:
                self.dropped += 1
                return
            self.queue.append(event)
            self.cond.notify()

    def _loop(self) -> None:
        while True:
            with self.cond:
                while not self.queue and not self.closed:
                    self.cond.wait()
                if not self.queue:
                    return
                event = self.queue.popleft()
            try:
                self.callback(event)
                self.delivered += 1
            except BaseException as exc:  # noqa: BLE001 - observers must never affect the job
                self.error_count += 1
                if len(self.errors) < self.MAX_RECORDED_ERRORS:
                    self.errors.append(f"seq {event.seq}: {type(exc).__name__}: {exc}"[:300])

    def close(self, timeout: float) -> dict[str, Any]:
        with self.cond:
            self.closed = True
            self.cond.notify()
        self.thread.join(timeout)
        with self.cond:
            pending = len(self.queue)
        return {"delivered": self.delivered, "dropped": self.dropped, "pending": pending,
                "errors": list(self.errors), "error_count": self.error_count,
                "drained": not self.thread.is_alive() and pending == 0}


class _Record:
    """The authoritative event log of one job."""

    def __init__(self, job_id: str, dispatcher: _ObserverDispatcher | None) -> None:
        self.job_id = job_id
        self.dispatcher = dispatcher
        self.events: list[JobEvent] = []
        self.state = JobState.PENDING
        self.lock = threading.Lock()
        self.log_events = 0
        self.last_progress = 0.0

    def emit(self, kind: str, data: Mapping[str, Any] | None = None) -> None:
        with self.lock:
            event = JobEvent(self.job_id, len(self.events) + 1, time.time(), kind, self.state, dict(data or {}))
            self.events.append(event)
        if self.dispatcher is not None:
            self.dispatcher.offer(event)

    def transition(self, new: JobState) -> None:
        if new not in TRANSITIONS[self.state]:
            raise InternalError(f"illegal job transition {self.state.value} -> {new.value}")
        self.state = new
        self.emit("state")


@dataclass
class _Publication:
    name: str
    identity: tuple[int, int]
    output: Path | None = None
    path_status: str = "unavailable"


class JobRunner:
    """Runs prepared jobs. Thread-safe: independent jobs may run concurrently."""

    def __init__(self, probe: CapabilityProbe, options: JobOptions | None = None) -> None:
        self.probe = probe
        self.options = options or JobOptions()

    # ------------------------------------------------------------------ run

    def run(self, job: PreparedJob, *, on_event: EventCallback | None = None,
            cancel: CancelToken | None = None) -> JobResult:
        opts = self.options
        dispatcher = _ObserverDispatcher(on_event, opts.observer_queue) if on_event is not None else None
        rec = _Record(job.job_id, dispatcher)
        cancel = cancel or CancelToken()
        deadline = time.monotonic() + opts.timeout
        warnings: list[dict[str, Any]] = []
        error: TransmuteError | None = None
        published: _Publication | None = None
        input_fd = dest_fd = None
        staging: StagingArea | None = None

        rec.emit("state")  # pending
        try:
            published, input_fd, dest_fd, staging = self._execute(job, rec, cancel, deadline, warnings)
        except _Partial as partial:  # failure with resources to clean up
            error, input_fd, dest_fd, staging, published = partial.error, partial.input_fd, partial.dest_fd, \
                partial.staging, partial.published
        # ---- cleanup: every step attempted, failures recorded, never raised ----
        if staging is not None:
            try:
                staging.cleanup()
            except OSError as exc:
                warnings.append({"code": "cleanup_failed", "message": f"could not remove staging directory "
                                 f"{staging.name}: {exc.strerror or exc}", "path": str(job.output_dir / staging.name)})
        for fd in (input_fd, dest_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError as exc:  # pragma: no cover - EBADF would be a bug
                    warnings.append({"code": "cleanup_failed", "message": f"close failed: {exc}"})

        # ---- terminal state: COMPLETED iff published ----
        if published is not None:
            if error is not None:  # something failed after publication: report, don't flip
                warnings.append({"code": "post_publish_error", **error.to_dict()})
                error = None
            final_state = JobState.COMPLETED
        else:
            if error is None:  # pragma: no cover - defensive: never COMPLETED without publication
                error = InternalError("job ended without publication or error")
            final_state = JobState.CANCELLED if isinstance(error, JobCancelledError) else JobState.FAILED
        if rec.state is not final_state:
            if final_state not in TRANSITIONS[rec.state]:
                final_state = JobState.FAILED  # e.g. cancel observed during PUBLISHING
            rec.state = final_state
            rec.emit("state")

        result_fields = {
            "output": str(published.output) if published and published.output else None,
            "published": published is not None,
            "output_name": published.name if published else None,
            "output_path_status": published.path_status if published else None,
            "error": error.to_dict() if error else None,
            "warnings": warnings,
        }
        rec.emit("result", result_fields)
        observer = dispatcher.close(opts.observer_drain_timeout) if dispatcher else {}
        return JobResult(
            job_id=job.job_id,
            state=final_state,
            output=published.output if published else None,
            error=error.to_dict() if error else None,
            published=published is not None,
            output_name=published.name if published else None,
            output_path_status=published.path_status if published else None,
            output_identity={"dev": published.identity[0], "ino": published.identity[1]} if published else None,
            warnings=tuple(warnings),
            observer=observer,
            events=tuple(rec.events),
        )

    # -------------------------------------------------------------- phases

    def _execute(self, job: PreparedJob, rec: _Record, cancel: CancelToken, deadline: float,
                 warnings: list[dict[str, Any]]):
        opts = self.options
        input_fd = dest_fd = None
        staging: StagingArea | None = None
        published: _Publication | None = None
        try:
            self._checkpoint(cancel, deadline)
            rec.transition(JobState.VALIDATING)
            backend = job.backend
            if not isinstance(backend, ExecutableBackend):
                raise CapabilityError(f"backend {backend.id} cannot execute conversions")
            job.route.raise_unless_verified()
            for tool in job.route.tools:
                if not tool.still_valid():
                    raise CapabilityError(f"{tool.name} changed on disk since the route was verified",
                                          details={"tool": tool.path})
            request = job.request
            if job.sources:
                self._check_sources(job)
            else:
                input_fd = open_verified_input(request.source, job.input_identity)
            try:
                dest_fd = open_verified_dir(job.output_dir, job.output_dir_identity)
            except InputChangedError as exc:
                raise DestinationChangedError(exc.message, details=exc.details) from exc
            staging = StagingArea(dest_fd, str(job.output_dir))
            target_ext = request.target_format.extension
            limits = ProcessLimits(file_size_bytes=opts.max_output_bytes)
            ctx = ExecutionContext(
                tools=job.tools, input_fd=-1 if input_fd is None else input_fd,
                input_extension=request.source.suffix.lower().lstrip("."),
                sources=tuple(str(p) for p in job.sources),
                output_name=f"output.{target_ext}", timeout=opts.timeout, tmp_path=staging.tmp_path,
                cancel=cancel, deadline=deadline, limits=limits, term_grace=opts.term_grace,
            )
            inspection = backend.inspect_input(request, ctx, self.probe)
            if not inspection.ok:
                failed = next(c for c in inspection.checks if not c.ok)
                if failed.level is CapabilityLevel.INPUT:  # the file itself is the problem
                    raise InvalidInputError(failed.detail, details={"check": failed.to_dict()})
                raise CapabilityError(f"input check failed: {failed.subject}: {failed.detail}",
                                      details=job.route.with_checks(inspection.checks).to_dict())
            command = backend.build_command(request, ctx, inspection)
            # Facts about the conversion (e.g. "formatting is lost") only
            # matter for an output that exists: attached once it is published.
            command_warnings = [dict(w) for w in command.warnings]
            tool = next((t for t in job.route.tools if command.argv and t.path == command.argv[0]), None)
            if tool is None:
                raise InternalError("backend command does not use a verified executable")
            # Re-check facts that change independently of the binary (policy)
            # as late as possible, i.e. right before the conversion starts. The
            # binary itself is pinned by the launcher (expected_executable).
            revalidation = backend.revalidate_route(job.route, ctx, self.probe)
            if not all(c.ok for c in revalidation):
                failed = next(c for c in revalidation if not c.ok)
                raise CapabilityError(f"route re-check failed: {failed.subject}: {failed.detail}",
                                      details=job.route.with_checks(revalidation).to_dict())

            self._checkpoint(cancel, deadline)
            rec.transition(JobState.RUNNING)
            if input_fd is not None:
                os.lseek(input_fd, 0, os.SEEK_SET)
            outcome = run_process(
                ProcessSpec(
                    argv=command.argv,
                    env=controlled_env(tmpdir=staging.tmp_path, extra=command.extra_env),
                    cwd=staging.child_cwd() + (f"/{command.cwd}" if command.cwd else ""),
                    pass_fds=(staging.out_fd,) if input_fd is None else (input_fd, staging.out_fd),
                    timeout=max(0.001, deadline - time.monotonic()),
                    term_grace=opts.term_grace,
                    max_capture_bytes=opts.capture_bytes,
                    limits=limits,
                    expected_executable=tool.launch_identity,
                    stdin_data=command.stdin_data,
                ),
                cancel=cancel,
                on_line=lambda stream, line: self._on_line(rec, command.progress, stream, line),
            )
            raise_for_interruption(outcome, job.backend.name)
            diagnosis = command.diagnose(outcome) if command.diagnose else None
            if diagnosis is not None:
                raise diagnosis
            if outcome.returncode != 0:
                raise ExternalToolError(f"{job.backend.name} failed (exit status {outcome.returncode})",
                                        details=outcome.summary())

            rec.transition(JobState.VERIFYING)
            if input_fd is None:
                self._check_sources(job)
            else:
                check_input_unchanged(input_fd, job.input_identity, str(request.source))
            if job.extracts:
                staged, pub_stem, pub_ext = backend.extracted_output(request, ctx, inspection)
                identity, is_dir = self._verify_extracted(staging, staged)
                self._validate_output(backend, request, ctx, inspection, staging, job, staged, is_dir)
            else:
                staged, pub_stem = ctx.output_name, job.output_stem
                pub_ext, is_dir = (target_ext if job.output_extension is None else job.output_extension), False
                identity = self._verify_output(staging, ctx.output_name, target_ext)
                self._validate_output(backend, request, ctx, inspection, staging, job)

            self._checkpoint(cancel, deadline)  # last point at which cancellation is honoured
            rec.transition(JobState.PUBLISHING)
            self._check_destination_path(job, dest_fd)
            if is_dir:
                final_name = publish_dir_noreplace(staging.out_fd, staged, dest_fd, pub_stem)
            else:
                final_name = publish_noreplace(staging.out_fd, staged, dest_fd, pub_stem, pub_ext)
            published = _Publication(final_name, identity)
            warnings.extend(command_warnings)
            # ---- published: from here on nothing may turn this into a failure ----
            try:
                self._resolve_output_path(job, dest_fd, published)
            except Exception as exc:  # noqa: BLE001
                warnings.append({"code": "output_path_check_failed", "message": f"{type(exc).__name__}: {exc}"})
            if published.path_status != "verified":
                warnings.append({"code": "output_path_" + published.path_status,
                                 "message": "the destination directory was moved after publication",
                                 "output_name": final_name})
            rec.transition(JobState.COMPLETED)
            return published, input_fd, dest_fd, staging
        except TransmuteError as exc:
            raise _Partial(exc, input_fd, dest_fd, staging, published) from exc
        except Exception as exc:  # noqa: BLE001 - always end with a structured result
            err = InternalError(f"internal error: {type(exc).__name__}", details={"repr": repr(exc)[:500]})
            raise _Partial(err, input_fd, dest_fd, staging, published) from exc

    # -------------------------------------------------------------- helpers

    @staticmethod
    def _checkpoint(cancel: CancelToken, deadline: float) -> None:
        if cancel.cancelled:
            raise JobCancelledError("job cancelled")
        if time.monotonic() >= deadline:
            raise ToolTimeoutError("job deadline reached")

    def _on_line(self, rec: _Record, parser: Any, stream: str, line: str) -> None:
        # Runs in the supervision loop: only appends to the record and offers
        # to the dispatcher (non-blocking); never calls observers directly.
        if parser is not None:
            data = parser(stream, line)
            if data is not None:
                now = time.monotonic()
                if data.get("fraction") == 1.0 or now - rec.last_progress >= self.options.progress_interval:
                    rec.last_progress = now
                    rec.emit("progress", data)
                return
        if stream == "stderr" and rec.log_events < self.options.max_log_events:
            rec.log_events += 1
            rec.emit("log", {"stream": stream, "line": line})

    def _verify_output(self, staging: StagingArea, name: str, extension: str) -> tuple[int, int]:
        entries = staging.entries()
        if entries != [name]:
            raise VerificationError(
                "the tool did not produce exactly the expected output file",
                details={"expected": name, "found": entries[:20], "found_count": len(entries)},
            )
        st = staging.lstat(name)
        if not stat.S_ISREG(st.st_mode):
            raise VerificationError("the output is not a regular file", details={"mode": oct(st.st_mode)})
        if st.st_nlink != 1:
            raise VerificationError("the output has unexpected hard links", details={"nlink": st.st_nlink})
        if st.st_size == 0:
            raise VerificationError("the output file is empty")
        if st.st_size > self.options.max_output_bytes:
            raise VerificationError("the output exceeds the size limit", details={"size": st.st_size})
        if not signatures.matches(extension, staging.read_head(name, signatures.HEAD_BYTES)):
            raise VerificationError(f"the output does not look like a .{extension} file")
        staging.fsync(name)
        return st.st_dev, st.st_ino

    @staticmethod
    def _check_sources(job: PreparedJob) -> None:
        """Each top-level input of a multi-input job is still what was checked
        when the job was prepared (same kind, device and inode; files also
        unchanged in size and time)."""
        for path, expected in zip(job.sources, job.source_identities):
            try:
                st = os.lstat(path)
            except OSError as exc:
                raise InputChangedError(f"input disappeared: {path}") from exc
            if isinstance(expected, DirIdentity):
                ok = stat.S_ISDIR(st.st_mode) and (st.st_dev, st.st_ino) == (expected.dev, expected.ino)
            else:
                ok = stat.S_ISREG(st.st_mode) and not expected.differences(st)
            if not ok:
                raise InputChangedError(f"input changed since the job was prepared: {path}")

    @staticmethod
    def _verify_extracted(staging: StagingArea, name: str) -> tuple[tuple[int, int], bool]:
        """An extracted output: exactly one top-level entry in staging, and the
        published item (it or an entry inside it) a real file or directory."""
        top = name.split("/", 1)[0]
        entries = staging.entries()
        if entries != [top]:
            raise VerificationError("the tool did not produce exactly the expected output",
                                    details={"expected": top, "found": entries[:20], "found_count": len(entries)})
        try:
            st = staging.lstat(name)
        except OSError as exc:
            raise VerificationError(f"the extracted output is missing: {exc.strerror}") from exc
        if stat.S_ISDIR(st.st_mode):
            return (st.st_dev, st.st_ino), True
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise VerificationError("the extracted output is not a regular file or directory",
                                    details={"mode": oct(st.st_mode), "nlink": st.st_nlink})
        staging.fsync(name)
        return (st.st_dev, st.st_ino), False

    @staticmethod
    def _validate_output(backend: ExecutableBackend, request: ConversionRequest, ctx: ExecutionContext,
                         inspection: Any, staging: StagingArea, job: PreparedJob, name: str | None = None,
                         is_dir: bool = False) -> None:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | (os.O_DIRECTORY if is_dir else 0)
        fd = os.open(name or ctx.output_name, flags, dir_fd=staging.out_fd)
        try:
            checks = backend.validate_output(request, ctx, inspection, fd)
        finally:
            os.close(fd)
        if not checks or not all(c.ok for c in checks):
            failed = next((c for c in checks if not c.ok), None)
            raise VerificationError(
                "output validation failed" + (f": {failed.subject}: {failed.detail}" if failed else
                                              ": backend returned no validation checks"),
                details={"checks": [c.to_dict() for c in checks]},
            )

    @staticmethod
    def _check_destination_path(job: PreparedJob, dest_fd: int) -> None:
        """Just before publishing: the reported directory path must still be the
        verified directory, otherwise we would publish somewhere the caller
        cannot find under the name we would report."""
        fst = os.fstat(dest_fd)
        try:
            st = os.stat(job.output_dir)
        except OSError as exc:
            raise DestinationChangedError(f"output directory path no longer exists: {job.output_dir}") from exc
        if (st.st_dev, st.st_ino) != (fst.st_dev, fst.st_ino):
            raise DestinationChangedError(f"output directory was moved or replaced before publication: "
                                          f"{job.output_dir}")

    @staticmethod
    def _resolve_output_path(job: PreparedJob, dest_fd: int, pub: _Publication) -> None:
        st = os.stat(pub.name, dir_fd=dest_fd, follow_symlinks=False)
        if (st.st_dev, st.st_ino) != pub.identity:  # pragma: no cover - would be a kernel/fs anomaly
            pub.path_status = "unavailable"
            return
        for status, directory in (("verified", str(job.output_dir)), ("relocated", _fd_path(dest_fd))):
            if directory is None:
                continue
            candidate = Path(directory) / pub.name
            try:
                cst = os.stat(candidate, follow_symlinks=False)
            except OSError:
                continue
            if (cst.st_dev, cst.st_ino) == pub.identity:
                pub.output, pub.path_status = candidate, status
                return
        pub.output, pub.path_status = None, "unavailable"


def _fd_path(fd: int) -> str | None:
    """Current path of an open directory, if the kernel can still name it."""
    try:
        target = os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        return None
    if not target.startswith("/") or target.endswith(" (deleted)"):
        return None
    return target


class _Partial(Exception):
    """Internal: carries a job error together with resources needing cleanup."""

    def __init__(self, error: TransmuteError, input_fd, dest_fd, staging, published) -> None:
        super().__init__(error.message)
        self.error, self.input_fd, self.dest_fd, self.staging, self.published = \
            error, input_fd, dest_fd, staging, published
