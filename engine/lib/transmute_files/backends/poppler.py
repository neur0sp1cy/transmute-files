"""Poppler backend: PDF text extraction (PDF → TXT) with ``pdftotext``.

This is *text extraction*, not document conversion: the words are written in
reading order as UTF-8 plain text; layout, images, fonts and tables are not
kept. A PDF without a text layer (scanned pages) yields no text and fails
with ``no_extractable_text``; OCR is not offered. Password-protected PDFs
(user password) fail with ``encrypted_document`` before extraction.

``pdfinfo`` reads the page count and detects encryption first; both tools
read the verified input descriptor through ``/dev/fd/N``.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from typing import Any

from transmute_core.errors import EncryptedDocumentError, InvalidInputError, NoExtractableTextError, TransmuteError
from transmute_core.runner import ProcessOutcome
from transmute_core.paths import ensure_distinct
from transmute_files import documents, signatures
from transmute_files.backend import Backend, Capability, CommandStep, ConversionPlan, ConversionRequest, Requirement
from transmute_files.backends.libreoffice import validate_options
from transmute_files.capabilities import CapabilityCheck, CapabilityLevel, CapabilityProbe, RouteVerification, job_check
from transmute_files.execution import ExecutableBackend, ExecutionContext, InputInspection, JobCommand, run_tool
from transmute_files.formats import FileFormat

EXTRACTION_WARNING = ("text extraction: only the words are kept, in reading order; layout, images, fonts and "
                      "tables are not (multi-column pages may read out of order)")


def extract_argv(pdftotext: str, fd: int | str, output_name: str) -> tuple[str, ...]:
    return (pdftotext, "-enc", "UTF-8", "-nopgbrk", f"/dev/fd/{fd}", output_name)


class PopplerBackend(Backend, ExecutableBackend):
    id = "poppler"
    name = "Poppler"
    requirements = (Requirement("pdftotext", "PDF text extraction", package_hint="poppler"),
                    Requirement("pdfinfo", "PDF page count and encryption check", package_hint="poppler"))
    can_plan = True
    execution_tools = ("pdftotext", "pdfinfo")

    def capabilities(self) -> Iterable[Capability]:
        yield Capability("pdf", "txt", self.id, notes="text extraction")

    def plan(self, request: ConversionRequest) -> ConversionPlan:
        ensure_distinct(request.source, request.output)
        validate_options(request.options)
        step = CommandStep(extract_argv("pdftotext", "<input-fd>", "output.txt"),
                           f"extract the text of {request.source} through a verified open descriptor, then publish "
                           f"{request.output} (or 'name (1)' etc. if taken)")
        return ConversionPlan(self.id, request, (step,), warnings=(EXTRACTION_WARNING,))

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        checks: list[CapabilityCheck] = []
        tools = []
        for name in self.execution_tools:
            tool, check = probe.executable_check(name)
            checks.append(check)
            if tool is not None:
                tools.append(tool)
        supported = self.supports(source, target)
        checks.append(CapabilityCheck(CapabilityLevel.DECODER, "pdf", supported,
                                      "Poppler reads PDF" if supported else "route not declared by this backend"))
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, "UTF-8 text", supported and target.id == "txt",
                                      "pdftotext writes UTF-8 text"))
        checks.append(CapabilityCheck(CapabilityLevel.POLICY, "no external resources", True,
                                      "pdftotext and pdfinfo only read the input; no scripts, no network"))
        return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))

    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        validate_options(request.options)
        head = os.pread(ctx.input_fd, signatures.HEAD_BYTES, 0)
        ok = signatures.matches("pdf", head)
        checks = [job_check(CapabilityLevel.INPUT, "signature", ok,
                            "content matches extension" if ok else "content does not look like a PDF")]
        info: dict[str, Any] = {}
        if ok:
            info["pages"] = pdf_info(ctx, ctx.input_fd, request.source.name)
        return InputInspection(tuple(checks), info=info)

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        argv = extract_argv(ctx.tools["pdftotext"].path, ctx.input_fd, ctx.output_name)
        # The staged output lives in the job directory next to tmp/.
        staged = os.path.join(os.path.dirname(ctx.tmp_path), "out", ctx.output_name)
        name = request.source.name

        def diagnose(outcome: ProcessOutcome) -> TransmuteError | None:
            try:
                empty = outcome.returncode == 0 and os.stat(staged).st_size == 0
            except OSError:
                return None
            return no_text_error(name) if empty else None

        return JobCommand(argv, "extract text", warnings=({"code": "text_extraction", "message": EXTRACTION_WARNING},),
                          diagnose=diagnose)

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        problems = documents.validate_output("txt", output_fd)
        if problems:
            return (job_check(CapabilityLevel.ENCODER, "output txt", False, "; ".join(problems)),)
        text = documents.read_text(output_fd)
        if text is not None and not text.strip():
            raise no_text_error(request.source.name)
        return (job_check(CapabilityLevel.ENCODER, "output txt", True, "UTF-8 text extracted"),)


def no_text_error(name: str) -> NoExtractableTextError:
    return NoExtractableTextError(f"{name} has no extractable text: its pages are probably scanned images",
                                  hint="OCR (reading text from images) is not supported")


def pdf_info(ctx: ExecutionContext, fd: int, name: str) -> int:
    """Page count via ``pdfinfo``; raises for password-protected or unreadable PDFs."""
    outcome = run_tool(ctx, (ctx.tools["pdfinfo"].path, f"/dev/fd/{fd}"), "pdfinfo", pass_fds=(fd,),
                       max_capture_bytes=64 * 1024)
    err = outcome.stderr.tail
    if outcome.returncode != 0:
        if "Incorrect password" in err:
            raise EncryptedDocumentError(f"{name} is password-protected",
                                         hint="open it with the password, save an unprotected copy and convert that")
        raise InvalidInputError(f"{name} is damaged or not a readable PDF", details=outcome.summary())
    match = re.search(r"^Pages:\s+(\d+)", outcome.stdout.tail, re.MULTILINE)
    if not match:
        raise InvalidInputError(f"{name} is damaged or not a readable PDF", details=outcome.summary())
    return int(match.group(1))
