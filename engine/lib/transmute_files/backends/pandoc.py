"""Pandoc backend: structured document conversion, and EPUB in and out.

Routes: Markdown, HTML, DOCX, ODT and EPUB → Markdown, HTML, DOCX, ODT, EPUB
and TXT (no identity routes). Pandoc is preferred for these, except where
LibreOffice keeps office layout better (DOCX ↔ ODT, DOCX/ODT → TXT): there
Pandoc is only the fallback when LibreOffice is missing
(:meth:`PandocBackend.preference`). PDF export, DOC/RTF/TXT inputs and RTF
output stay with LibreOffice; Pandoc never produces PDF here (no TeX).

How a job runs::

    pandoc [--sandbox] --from R --to W [--standalone] [--wrap=none]
           --lua-filter <TRANSMUTE's transmute.lua> -M transmute-…=…
           --resource-path ../tmp/empty -o output.<ext> /dev/fd/N

* **Input** is the verified descriptor; the reader is forced (``--from``).
  User filters, templates and defaults are never used: ``HOME`` points
  nowhere and ``XDG_DATA_HOME`` is private, so no user data directory exists.
* **One input, nothing else.** TRANSMUTE's own Lua filter replaces images that
  are not part of the input (paths, URLs) by their caption, removes raw HTML
  that references resources and metadata that names files (cover image, CSS),
  and, for Markdown/HTML/TXT targets, turns the input's own images into
  ``data:`` URIs so the output is a single file. DOCX/ODT/EPUB outputs package
  the input's images inside the file.
* **Sandbox where possible.** ``--sandbox`` (no file or network access beyond
  the named files) is used for Markdown, HTML and TXT targets. Arch's Pandoc
  reads its writer data files (DOCX/ODT templates, EPUB stylesheet) from
  ``/usr/share/haskell-pandoc``, which ``--sandbox`` refuses, so DOCX, ODT and
  EPUB targets run without it. There the filter has already removed every
  reference to external resources, ``--resource-path`` is an empty private
  directory, and HTTP(S) proxies point at 127.0.0.1:9 (best effort; not a
  network sandbox).
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterable, Mapping
from typing import Any

from transmute_core.errors import CapabilityError, ExternalToolError, TransmuteError
from transmute_core.paths import ensure_distinct
from transmute_core.runner import ProcessOutcome
from transmute_files import documents, signatures
from transmute_files.backend import (
    Backend,
    Capability,
    CommandStep,
    ConversionPlan,
    ConversionRequest,
    Requirement,
    pairs,
)
from transmute_files.backends.libreoffice import fidelity_warnings, validate_options
from transmute_files.capabilities import CapabilityCheck, CapabilityLevel, CapabilityProbe, RouteVerification, job_check
from transmute_files.execution import ExecutableBackend, ExecutionContext, InputInspection, JobCommand
from transmute_files.formats import FileFormat

SOURCES = ("markdown", "html", "docx", "odt", "epub")
TARGETS = ("markdown", "html", "docx", "odt", "epub", "txt")

READERS = {"markdown": "markdown", "html": "html", "docx": "docx", "odt": "odt", "epub": "epub"}
WRITERS = {"markdown": "gfm", "html": "html5", "docx": "docx", "odt": "odt", "epub": "epub3", "txt": "plain"}
#: Targets written as plain text files: sandboxed, images embedded as data: URIs.
EMBED_TARGETS = frozenset({"markdown", "html", "txt"})
STANDALONE = frozenset({"html", "docx", "odt", "epub"})
OFFICE = frozenset({"docx", "odt"})
MIN_VERSION = (3, 0)  # gfm writer, pandoc.mediabag.make_data_uri, Pandoc-level Lua filters

FILTER_FILE = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir,
                                            "data", "pandoc", "transmute.lua"))
PROXY = "http://127.0.0.1:9"

PLAN_WARNINGS = (
    "preview only: Pandoc's readers/writers and the input are checked when the conversion runs",
    "Pandoc parses the document itself; only the input file is used (no other files or URLs), "
    "with --sandbox for Markdown/HTML/TXT targets; this is not a sandbox for DOCX/ODT/EPUB targets",
)


def convert_argv(pandoc: str, src_id: str, dst_id: str, input_ref: str, output_name: str,
                 title: str) -> tuple[str, ...]:
    """The one argv builder used by the preview and the job."""
    argv = [pandoc]
    if dst_id in EMBED_TARGETS:
        argv.append("--sandbox")
    argv += ["--from", READERS[src_id], "--to", WRITERS[dst_id]]
    if dst_id in STANDALONE:
        argv.append("--standalone")
    if dst_id in ("markdown", "txt"):
        argv.append("--wrap=none")
    argv += ["--lua-filter", FILTER_FILE,
             "-M", f"transmute-images={'embed' if dst_id in EMBED_TARGETS else 'keep'}",
             "-M", f"transmute-target={dst_id}", "-M", f"transmute-title={title}",
             "--resource-path", "../tmp/empty", "-o", output_name, input_ref]
    return tuple(argv)


def parse_version(text: str) -> tuple[int, ...] | None:
    match = re.match(r"pandoc(?:\.exe)?\s+(\d+)\.(\d+)", text.strip())
    return (int(match.group(1)), int(match.group(2))) if match else None


def _filter_check() -> CapabilityCheck:
    try:
        st = os.stat(FILTER_FILE)
    except OSError as exc:
        return CapabilityCheck(CapabilityLevel.POLICY, "transmute Lua filter", False, f"missing: {exc.strerror}")
    safe = stat.S_ISREG(st.st_mode) and not st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    return CapabilityCheck(CapabilityLevel.POLICY, "transmute Lua filter", safe,
                           FILTER_FILE if safe else "not a regular file or writable by group/others")


class PandocBackend(Backend, ExecutableBackend):
    id = "pandoc"
    name = "Pandoc"
    requirements = (Requirement("pandoc", "structured document conversion and EPUB", package_hint="pandoc-cli"),)
    can_plan = True
    execution_tools = ("pandoc",)

    def capabilities(self) -> Iterable[Capability]:
        yield from pairs(self.id, SOURCES, TARGETS)

    def preference(self, source: FileFormat, target: FileFormat) -> int:
        # LibreOffice keeps office layout better between office formats and
        # for their plain text; Pandoc is the fallback there.
        if source.id in OFFICE and (target.id in OFFICE or target.id == "txt"):
            return -1
        return 0

    def plan(self, request: ConversionRequest) -> ConversionPlan:
        ensure_distinct(request.source, request.output)
        validate_options(request.options)
        src_id, dst_id = request.source_format.id, request.target_format.id
        output_name = f"output.{request.target_format.extension}"
        argv = convert_argv("pandoc", src_id, dst_id, "/dev/fd/<input-fd>", output_name, request.source.stem)
        step = CommandStep(argv, f"convert to {request.target_format.name}: reads {request.source} through a "
                                 f"verified open descriptor, writes {output_name} in a private staging directory, "
                                 f"then publishes {request.output} (or 'name (1)' etc. if taken)")
        notes = [w["message"] for w in fidelity_warnings(src_id, dst_id, 0)]
        return ConversionPlan(self.id, request, (step,), warnings=(*PLAN_WARNINGS, *notes))

    # -- execution contract -----------------------------------------------------

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        checks: list[CapabilityCheck] = []
        tool, exe = probe.executable_check("pandoc")
        checks.append(exe)
        if tool is None:
            return RouteVerification(self.id, source.id, target.id, tuple(checks))
        if not self.supports(source, target):
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"{source.id}->{target.id}", False,
                                          "route not declared by this backend"))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), (tool,))
        try:
            version = parse_version(probe.run(tool, ("--version",)))
            readers = set(probe.run(tool, ("--list-input-formats",)).split())
            writers = set(probe.run(tool, ("--list-output-formats",)).split())
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "pandoc probe", False, exc.message))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), (tool,))
        version_ok = version is not None and version >= MIN_VERSION
        checks.append(CapabilityCheck(CapabilityLevel.EXECUTABLE, "pandoc version", version_ok,
                                      f"{'.'.join(map(str, version))}" if version else "unknown version"))
        reader, writer = READERS[source.id], WRITERS[target.id]
        checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"reader {reader}", reader in readers,
                                      "available" if reader in readers else "not built in"))
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"writer {writer}", writer in writers,
                                      "available" if writer in writers else "not built in"))
        sig_ok = signatures.has_signature_check(target.extension)
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"verify .{target.extension}", sig_ok,
                                      "output signature check available" if sig_ok else "no output signature check"))
        checks.append(_filter_check())
        return RouteVerification(self.id, source.id, target.id, tuple(checks), (tool,))

    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        validate_options(request.options)
        src_id = request.source_format.id
        documents.check_input(src_id, ctx.input_fd, request.source.name)
        head = os.pread(ctx.input_fd, signatures.HEAD_BYTES, 0)
        ok = signatures.matches(ctx.input_extension, head)
        checks = [job_check(CapabilityLevel.INPUT, "signature", ok,
                            "content matches extension" if ok else f"content does not look like .{ctx.input_extension}")]
        info: dict[str, Any] = {}
        if ok:
            info["linked_images"] = documents.linked_images(src_id, ctx.input_fd)
            os.mkdir(os.path.join(ctx.tmp_path, "empty"), 0o700)  # --resource-path: nothing to find
        return InputInspection(tuple(checks), info=info)

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        src_id, dst_id = request.source_format.id, request.target_format.id
        argv = convert_argv(ctx.tools["pandoc"].path, src_id, dst_id, f"/dev/fd/{ctx.input_fd}", ctx.output_name,
                            request.source.stem)
        env = {"XDG_DATA_HOME": os.path.join(ctx.tmp_path, "data"),
               "HTTP_PROXY": PROXY, "HTTPS_PROXY": PROXY, "NO_PROXY": ""}
        warnings = fidelity_warnings(src_id, dst_id, inspection.info.get("linked_images", 0))
        return JobCommand(argv, f"convert to {request.target_format.name}", extra_env=env,
                          warnings=tuple(warnings), diagnose=diagnose)

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        dst_id = request.target_format.id
        problems = documents.validate_output(dst_id, output_fd)
        if not problems and dst_id in ("markdown", "html"):
            dangling = documents.linked_images(dst_id, output_fd)
            if dangling:
                problems.append(f"{dangling} image reference(s) point outside the file")
        return (job_check(CapabilityLevel.ENCODER, f"output {dst_id}", not problems,
                          "; ".join(problems) if problems else "usable, self-contained document"),)


def diagnose(outcome: ProcessOutcome) -> TransmuteError | None:
    if outcome.returncode == 0:
        return None
    last = (outcome.stderr.tail.strip().splitlines() or [f"exit status {outcome.returncode}"])[-1]
    return ExternalToolError(f"Pandoc failed: {last[:200]}", details=outcome.summary())
