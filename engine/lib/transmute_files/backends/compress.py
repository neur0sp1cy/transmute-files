"""Single-file compression: GZ, BZ2, XZ and ZST with gzip, bzip2, xz and zstd.

These formats hold exactly one file (they are not containers: several files
or a folder need TAR.GZ etc.). Both directions work on a private copy in the
staging directory, so the original is never touched and the tools never see
a user path::

    create:  <copy of the file as "output"> → gzip -n -6 output   → output.gz
    extract: <copy of the .gz as "output.gz"> → gzip -d output.gz → output

``report.txt`` compresses to ``report.txt.gz``; ``report.txt.gz`` decompresses
to ``report.txt`` (``name (1)`` etc. when taken). The compressed output is
tested (``-t``) before publication; decompression verifies the format's own
checksum. The size of a decompressed file is not known in advance (the
formats' size fields are unreliable or absent), so only the per-file size
limit of the job applies.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import Any

from transmute_core.errors import ExternalToolError, TransmuteError, UsageError
from transmute_core.runner import ProcessOutcome
from transmute_files import archives, signatures
from transmute_files.backend import Backend, Capability, ConversionRequest, Requirement
from transmute_files.capabilities import CapabilityCheck, CapabilityLevel, CapabilityProbe, RouteVerification, job_check
from transmute_files.execution import ExecutableBackend, ExecutionContext, InputInspection, JobCommand, run_tool
from transmute_files.formats import FileFormat

TOOLS = {"gz": "gzip", "bz2": "bzip2", "xz": "xz", "zst": "zstd"}
#: Extra flags: gzip must not store the staging name "output"; zstd keeps
#: its input unless told to remove it and is chatty without -q.
CREATE_FLAGS = {"gz": ("-n",), "bz2": (), "xz": (), "zst": ("-q", "--rm")}
EXTRACT_FLAGS = {"gz": ("-d",), "bz2": ("-d",), "xz": ("-d",), "zst": ("-d", "-q", "--rm")}
TEST_FLAGS = {"gz": ("-t",), "bz2": ("-t",), "xz": ("-t",), "zst": ("-t", "-q", "-f")}  # zstd: -f accepts /dev/fd


def command_argv(tool: str, op: str, fmt_id: str, level: str | None) -> tuple[str, ...]:
    if op == "create":
        levels = archives.SINGLE_LEVELS[fmt_id][level or "balanced"]
        return (tool, *levels, *CREATE_FLAGS[fmt_id], "output")
    return (tool, *EXTRACT_FLAGS[fmt_id], f"output.{fmt_id}")


def _copy(src_fd: int, dest: str) -> None:
    """Copy into staging with the source's permission bits (the tools carry
    them over to their output): a private file stays private."""
    mode = os.fstat(src_fd).st_mode & 0o777
    out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, mode)
    try:
        size, offset = os.fstat(src_fd).st_size, 0
        while offset < size:
            sent = os.sendfile(out, src_fd, offset, min(1 << 24, size - offset))
            if sent == 0:
                break
            offset += sent
    finally:
        os.close(out)


class CompressionBackend(Backend, ExecutableBackend):
    id = "compress"
    name = "Single-file compression"
    # Each tool is checked per format when an operation is verified; discovery
    # (doctor, formats) reports every one that is missing.
    requirements = tuple(Requirement(tool, f"{fmt.upper()} compression", package_hint=tool)
                         for fmt, tool in TOOLS.items())
    can_plan = False
    execution_tools = tuple(TOOLS.values())

    def capabilities(self) -> Iterable[Capability]:
        return ()  # operations (compress one file / decompress), not format conversions

    def verify_operation(self, op: str, source: FileFormat | None, target: FileFormat | None,
                         probe: CapabilityProbe) -> RouteVerification:
        fmt = target if op == "create" else source
        src_id, dst_id = (source.id if source else "file"), (target.id if target else "file")
        if fmt is None or fmt.id not in TOOLS:
            return RouteVerification(self.id, src_id, dst_id, (CapabilityCheck(
                CapabilityLevel.DECODER, "format", False, "not a single-file compression format"),))
        tool, exe = probe.executable_check(TOOLS[fmt.id])
        checks = [exe,
                  CapabilityCheck(CapabilityLevel.DECODER, f"{op} {fmt.id}", tool is not None, TOOLS[fmt.id]),
                  CapabilityCheck(CapabilityLevel.ENCODER, f"verify {fmt.id}", tool is not None, "integrity test (-t)"),
                  CapabilityCheck(CapabilityLevel.POLICY, "private copy", True, "works on a copy in staging")]
        return RouteVerification(self.id, src_id, dst_id, tuple(checks), (tool,) if tool else ())

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        return self.verify_operation("create", None, target, probe)

    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        op = request.options.get("operation", "create")
        archives.validate_level(request.options, request.target_format.id)
        out_dir = os.path.join(os.path.dirname(ctx.tmp_path), "out")
        if op == "create":
            if len(ctx.sources) != 1 or not os.path.isfile(ctx.sources[0]) or os.path.islink(ctx.sources[0]):
                fmt = request.target_format.name
                raise UsageError(f"{fmt} compresses exactly one file",
                                 hint=f"to combine several files or folders, choose TAR.{fmt} or ZIP")
            fd = os.open(ctx.sources[0], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                _copy(fd, os.path.join(out_dir, "output"))
            finally:
                os.close(fd)
            return InputInspection((job_check(CapabilityLevel.INPUT, "input", True, "one regular file"),),
                                   info={"operation": op})
        fmt_id = request.source_format.id
        ok = signatures.matches(fmt_id, os.pread(ctx.input_fd, signatures.HEAD_BYTES, 0))
        checks = (job_check(CapabilityLevel.INPUT, "signature", ok,
                            "content matches extension" if ok else f"content does not look like .{fmt_id}"),)
        if ok:
            _copy(ctx.input_fd, os.path.join(out_dir, f"output.{fmt_id}"))
        stem, ext = archives.split_name(archives.archive_stem(request.source))
        return InputInspection(checks, info={"operation": op, "extracted": ("output", stem, ext)})

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        op = inspection.info["operation"]
        fmt_id = request.target_format.id if op == "create" else request.source_format.id
        tool = ctx.tools[TOOLS[fmt_id]].path
        argv = command_argv(tool, op, fmt_id, archives.validate_level(request.options, fmt_id))
        name = request.source.name
        return JobCommand(argv, f"{'compress' if op == 'create' else 'decompress'} {fmt_id.upper()}",
                          diagnose=lambda outcome: diagnose(outcome, name))

    def extracted_output(self, request: ConversionRequest, ctx: ExecutionContext,
                         inspection: InputInspection) -> tuple[str, str, str]:
        return inspection.info["extracted"]

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        if inspection.info["operation"] != "create":
            return (job_check(CapabilityLevel.ENCODER, "decompressed", True,
                              f"{request.source_format.id} checksum verified while decompressing"),)
        fmt_id = request.target_format.id
        outcome = run_tool(ctx, (ctx.tools[TOOLS[fmt_id]].path, *TEST_FLAGS[fmt_id], f"/dev/fd/{output_fd}"),
                           "integrity test", pass_fds=(output_fd,))
        ok = outcome.returncode == 0
        return (job_check(CapabilityLevel.ENCODER, f"{fmt_id} integrity", ok,
                          "tested" if ok else (outcome.stderr.tail.strip().splitlines() or ["failed"])[-1][:200]),)


def diagnose(outcome: ProcessOutcome, name: str) -> TransmuteError | None:
    if outcome.returncode == 0:
        return None
    last = (outcome.stderr.tail.strip().splitlines() or [f"exit status {outcome.returncode}"])[-1]
    from transmute_core.errors import InvalidInputError
    if any(w in last.lower() for w in ("corrupt", "not in gzip format", "unexpected end", "crc", "data integrity",
                                       "file format not recognized", "unknown header", "truncated")):
        return InvalidInputError(f"{name} is damaged or incomplete: {last[:160]}", details=outcome.summary())
    return ExternalToolError(f"compression tool failed: {last[:200]}", details=outcome.summary())


__all__: list[Any] = ["CompressionBackend", "command_argv"]
