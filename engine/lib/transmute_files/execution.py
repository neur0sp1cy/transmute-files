"""Backend execution contract (Milestone 1A).

Preview and execution are deliberately separate:

* :meth:`Backend.plan` (preview) builds a human-readable dry run from
  *paths*. It is never executed and always reports ``execution_verified=False``.
* An :class:`ExecutableBackend` additionally implements:

  1. :meth:`~ExecutableBackend.verify_route` — input-independent capability
     checks (executable, decoder, encoder, policy). A job can only be prepared
     for a route whose verification passed.
  2. :meth:`~ExecutableBackend.inspect_input` — job-time checks of the actual,
     already-opened input (content signature, stream codecs).
  3. :meth:`~ExecutableBackend.build_command` — the argv to run. It receives
     **no user paths**: only the verified input *file descriptor* and a fixed
     relative output name inside the private staging directory. ``argv[0]``
     must be the absolute path of a resolved tool.
  4. :meth:`~ExecutableBackend.validate_output` — independent inspection of
     the staged result (e.g. ``ffprobe -count_packets``) before publication.
  5. :meth:`~ExecutableBackend.revalidate_route` (optional) — job-time
     re-check of facts that change independently of the binary (policy).

  Auxiliary subprocesses must use :func:`run_tool`, which applies the job's
  single deadline and cancellation token.

A tool merely existing never makes a route executable; see
``docs/ARCHITECTURE.md`` §6 and §8.6.
"""

from __future__ import annotations

import abc
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from transmute_core.errors import (
    CapabilityError,
    TransmuteError,
    JobCancelledError,
    TerminationUncertainError,
    ToolTimeoutError,
)
from transmute_core.runner import CancelToken, ProcessLimits, ProcessOutcome, ProcessSpec, controlled_env, run_process
from transmute_files.backend import ConversionRequest
from transmute_files.capabilities import CapabilityCheck, CapabilityProbe, ResolvedTool, RouteVerification
from transmute_files.formats import FileFormat

#: Default single deadline for a whole job (seconds).
DEFAULT_JOB_TIMEOUT = 3600.0

#: (stream name, line) -> optional progress dict such as {"fraction": 0.42}
ProgressParser = Callable[[str, str], "dict[str, Any] | None"]


@dataclass(frozen=True)
class ExecutionContext:
    """Per-job execution context. ``cancel`` and ``deadline`` (monotonic) are
    shared by **every** subprocess of the job — input inspection, the
    conversion and output validation — so one timeout and one cancellation
    cover the whole job."""

    tools: Mapping[str, ResolvedTool]
    input_fd: int
    input_extension: str
    output_name: str  # relative name in the staging cwd, e.g. "output.webp"
    timeout: float
    tmp_path: str
    cancel: CancelToken = field(default_factory=CancelToken)
    deadline: float = float("inf")
    limits: ProcessLimits = field(default_factory=ProcessLimits)
    term_grace: float = 2.0
    #: Multi-input jobs (archive creation): canonical top-level input paths;
    #: ``input_fd`` is -1 then.
    sources: tuple[str, ...] = ()

    def remaining(self) -> float:
        return self.deadline - time.monotonic()


def raise_for_interruption(outcome: ProcessOutcome, what: str) -> None:
    """Map cancellation, timeout and uncertain termination to job errors."""
    if outcome.cancelled:
        raise JobCancelledError("job cancelled", details=outcome.summary())
    if outcome.timed_out:
        raise ToolTimeoutError(f"{what} exceeded the job deadline", details=outcome.summary())
    if outcome.termination_uncertain:
        raise TerminationUncertainError(
            f"{what}: could not confirm that all of its processes ended", details=outcome.summary())


def run_tool(ctx: ExecutionContext, argv: tuple[str, ...], what: str, *, pass_fds: tuple[int, ...] = (),
             max_capture_bytes: int = 1024 * 1024, extra_env: Mapping[str, str] | None = None,
             stdin_data: bytes | None = None, cwd: str | None = None) -> ProcessOutcome:
    """Run an auxiliary tool (probe/validator) under the job's deadline,
    cancellation, limits and controlled environment. Raises on cancellation,
    timeout or uncertain termination; returns the outcome otherwise."""
    if ctx.cancel.cancelled:
        raise JobCancelledError("job cancelled")
    remaining = ctx.remaining()
    if remaining <= 0:
        raise ToolTimeoutError(f"job deadline reached before {what}")
    tool = next((t for t in ctx.tools.values() if t.path == argv[0]), None)
    if tool is None:
        raise CapabilityError(f"{what}: executable is not a verified tool of this route")
    outcome = run_process(
        ProcessSpec(argv=argv, env=controlled_env(tmpdir=ctx.tmp_path, extra=extra_env), pass_fds=pass_fds,
                    timeout=remaining, term_grace=ctx.term_grace, max_capture_bytes=max_capture_bytes,
                    limits=ctx.limits, expected_executable=tool.launch_identity, stdin_data=stdin_data, cwd=cwd),
        cancel=ctx.cancel,
    )
    raise_for_interruption(outcome, what)
    return outcome


@dataclass(frozen=True)
class InputInspection:
    checks: tuple[CapabilityCheck, ...]
    duration_s: float | None = None
    info: Mapping[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


@dataclass(frozen=True)
class JobCommand:
    argv: tuple[str, ...]
    description: str
    extra_env: Mapping[str, str] = field(default_factory=dict)
    progress: ProgressParser | None = None
    #: Facts the user should know about this conversion (e.g. discarded
    #: frames), reported in ``JobResult.warnings``: ``{"code", "message", ...}``.
    warnings: tuple[Mapping[str, Any], ...] = ()
    #: Optional: maps the finished tool's outcome to a specific error (e.g.
    #: LibreOffice exits 0 but prints that it could not load the document).
    #: Called after cancellation/timeout handling; ``None`` means no finding.
    diagnose: Callable[[ProcessOutcome], "TransmuteError | None"] | None = None
    #: Bytes for the tool's stdin (a password for its prompt); never in repr.
    stdin_data: bytes | None = field(default=None, repr=False)
    #: Working directory relative to the staging output directory ("" = it),
    #: e.g. "../tmp/tree" when a tool names entries after its working directory.
    cwd: str = ""


class ExecutableBackend(abc.ABC):
    """Mixin for backends that can run real conversions."""

    #: Tool names this backend executes (resolved and pinned by the probe).
    execution_tools: tuple[str, ...] = ()

    @abc.abstractmethod
    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        """Input-independent capability verification. Must fail closed."""

    @abc.abstractmethod
    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        """Job-time checks of the opened input (``ctx.input_fd``)."""

    @abc.abstractmethod
    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        """The argv to execute; reads ``ctx.input_fd``, writes ``ctx.output_name``."""

    @abc.abstractmethod
    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        """Independently inspect the staged output (read-only ``output_fd``)
        before publication. Every backend must implement this; an empty result
        or any failed/uncertain check prevents publication."""

    def extracted_output(self, request: ConversionRequest, ctx: ExecutionContext,
                         inspection: InputInspection) -> tuple[str, str, str]:
        """For jobs with ``extracts``: the staged item to publish (a path
        relative to the staging directory, a file or a directory), and its
        published stem and extension ("" for directories and bare names)."""
        raise NotImplementedError(f"{type(self).__name__} does not extract")

    def revalidate_route(self, route: RouteVerification, ctx: ExecutionContext,
                         probe: CapabilityProbe) -> tuple[CapabilityCheck, ...]:
        """Job-time re-check of route facts that can change independently of
        the tool binary (e.g. ImageMagick policy files). Default: none."""
        return ()
