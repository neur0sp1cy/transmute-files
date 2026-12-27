"""LibreOffice (headless) backend: office documents, PDF export, Markdown/HTML.

How a job runs (``oosplash --convert-to``):

* **Executable.** The ``soffice`` on ``PATH`` is a shell wrapper; the runner
  pins and executes binaries by descriptor, so the backend runs the ELF
  launcher ``oosplash`` installed next to it (resolved and pinned the same
  way). ``oosplash`` starts ``soffice.bin`` in the same process group, so
  cancellation and timeouts stop the whole tree.
* **Input.** LibreOffice needs a file name, so the verified input descriptor
  is copied into the job's private ``tmp/`` as ``output.<ext>`` (no user path
  or name reaches LibreOffice; legacy 8-bit text is re-encoded to UTF-8). The
  import filter is forced with ``--infilter`` so content sniffing cannot pick
  another parser. LibreOffice writes ``output.<target>`` into the staging
  directory; nothing else may appear there.
* **Private profile.** Every job gets a fresh profile in ``tmp/`` (never the
  user's LibreOffice settings, and no clash with a running LibreOffice),
  pre-seeded with: macros disabled, active content (OLE/DDE) disabled, links
  from untrusted documents blocked, and all HTTP/HTTPS/FTP traffic sent to a
  proxy on 127.0.0.1:9 where nothing listens. That last setting is a
  best-effort network restriction verified with LibreOffice 26.8 (an HTML
  file's remote stylesheet is no longer requested); it is not a network
  sandbox, and LibreOffice still parses the document itself.
* **Images.** HTML output embeds images (``EmbedImages``) and Markdown output
  writes them as ``data:`` URIs, so a single self-contained file results.
  Images that a Markdown/HTML *input* links by path or URL are not read; the
  job warns how many were left out.
* **Errors.** LibreOffice exits 0 when it cannot load a document; the
  command's ``diagnose`` turns its message into a clear error.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from transmute_core.errors import CapabilityError, ExternalToolError, InvalidInputError, TransmuteError, UsageError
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
from transmute_files.capabilities import CapabilityCheck, CapabilityLevel, CapabilityProbe, RouteVerification, job_check
from transmute_files.execution import ExecutableBackend, ExecutionContext, InputInspection, JobCommand, run_tool
from transmute_files.formats import FileFormat

SOURCES = ("docx", "odt", "doc", "rtf", "markdown", "txt", "html")
# EPUB export exists in LibreOffice but fails headless (I/O error) with 26.8;
# DOC output is not offered (DOCX/ODT replace it).
TARGETS = ("pdf", "docx", "odt", "rtf", "txt", "html", "markdown")

#: Import filter per source, forced with --infilter.
IMPORT_FILTERS = {
    "docx": "MS Word 2007 XML", "odt": "writer8", "doc": "MS Word 97", "rtf": "Rich Text Format",
    "markdown": "Markdown", "txt": "Text (encoded)", "html": "HTML (StarWriter)",
}
#: Export filter and filter options per target.
EXPORT_FILTERS = {
    "pdf": ("writer_pdf_Export", ""), "docx": ("MS Word 2007 XML", ""), "odt": ("writer8", ""),
    "rtf": ("Rich Text Format", ""), "txt": ("Text (encoded)", "UTF8"),
    "html": ("HTML (StarWriter)", "EmbedImages"), "markdown": ("Markdown", ""),
}

#: How much structure a format can hold; converting to a lower level warns.
RICHNESS = {"txt": 0, "markdown": 1, "html": 2, "epub": 2, "rtf": 3, "doc": 3, "docx": 3, "odt": 3, "pdf": 3}

PROXY_PORT = "9"  # discard port on 127.0.0.1: connections are refused
PROFILE_SETTINGS = (
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution", "true"),
    ("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel", "3"),
    ("/org.openoffice.Office.Common/Security/Scripting", "BlockUntrustedRefererLinks", "true"),
    ("/org.openoffice.Office.Common/Security/Scripting", "DisableActiveContent", "true"),
    ("/org.openoffice.Inet/Settings", "ooInetProxyType", "1"),
    ("/org.openoffice.Inet/Settings", "ooInetHTTPProxyName", "127.0.0.1"),
    ("/org.openoffice.Inet/Settings", "ooInetHTTPProxyPort", PROXY_PORT),
    ("/org.openoffice.Inet/Settings", "ooInetHTTPSProxyName", "127.0.0.1"),
    ("/org.openoffice.Inet/Settings", "ooInetHTTPSProxyPort", PROXY_PORT),
    ("/org.openoffice.Inet/Settings", "ooInetFTPProxyName", "127.0.0.1"),
    ("/org.openoffice.Inet/Settings", "ooInetFTPProxyPort", PROXY_PORT),
    ("/org.openoffice.Inet/Settings", "ooInetNoProxy", ""),
)

PLAN_WARNINGS = (
    "preview only: LibreOffice's filters and the input are checked when the conversion runs",
    "LibreOffice parses the document itself in a private profile with macros and network access "
    "disabled (best effort); this is not a sandbox",
)

NOT_LOADED = "source file could not be loaded"


def profile_xcu() -> str:
    items = "\n".join(f'<item oor:path="{path}"><prop oor:name="{name}" oor:op="fuse"><value>{value}</value>'
                      f"</prop></item>" for path, name, value in PROFILE_SETTINGS)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
            'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
            f"{items}\n</oor:items>\n")


def convert_argv(launcher: str, profile_uri: str, src_id: str, dst_id: str, input_name: str) -> tuple[str, ...]:
    """The one argv builder used by the preview and the job."""
    export, opts = EXPORT_FILTERS[dst_id]
    ext = FORMAT_EXT[dst_id]
    return (launcher, f"-env:UserInstallation={profile_uri}", "--headless", "--invisible", "--norestore",
            "--nolockcheck", "--nologo", "--nodefault", f"--infilter={IMPORT_FILTERS[src_id]}",
            "--convert-to", f"{ext}:{export}" + (f":{opts}" if opts else ""), "--outdir", ".", input_name)


FORMAT_EXT = {"pdf": "pdf", "docx": "docx", "odt": "odt", "rtf": "rtf", "txt": "txt", "html": "html",
              "markdown": "md", "doc": "doc"}


@lru_cache(maxsize=4)
def _filters_in(registry_dir: str, stamp: tuple[tuple[str, int], ...]) -> frozenset[str]:
    names: set[str] = set()
    for name, _ in stamp:
        with open(os.path.join(registry_dir, name), encoding="utf-8", errors="replace") as fh:
            names.update(re.findall(r'<node oor:name="([^"]+)" oor:op="replace">', fh.read()))
    return frozenset(names)


def installed_filters(program_dir: str) -> frozenset[str]:
    """Filter names declared in LibreOffice's registry (``share/registry/*.xcd``)."""
    registry_dir = os.path.realpath(os.path.join(program_dir, os.pardir, "share", "registry"))
    try:
        stamp = tuple(sorted((n, os.stat(os.path.join(registry_dir, n)).st_mtime_ns)
                             for n in os.listdir(registry_dir) if n.endswith(".xcd")))
    except OSError as exc:
        raise CapabilityError(f"cannot read LibreOffice's filter registry: {exc.strerror}") from exc
    return _filters_in(registry_dir, stamp)


def validate_options(options: Mapping[str, Any]) -> None:
    if options.get("quality"):
        raise UsageError("--quality does not apply to documents")
    if options.get("strip"):
        raise UsageError("--strip is not available for documents")
    unknown = sorted(k for k in options if k not in ("quality", "strip"))
    if unknown:
        raise UsageError(f"unknown document option(s): {', '.join(unknown)}")


def fidelity_warnings(src_id: str, dst_id: str, linked: int) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    if dst_id in documents.FIDELITY_WARNINGS and RICHNESS.get(dst_id, 3) < RICHNESS.get(src_id, 3):
        warnings.append({"code": "formatting_lost", "message": documents.FIDELITY_WARNINGS[dst_id]})
    if linked:
        warnings.append({"code": "linked_images_not_included", "images": linked,
                         "message": f"{linked} linked image{'s' if linked != 1 else ''} not included: only the "
                                    f"file itself is converted (other files and URLs are never read)"})
    return warnings


def _copy_input(fd: int, dest: str, transcode_text: bool) -> bool:
    """Copy the verified input to ``dest`` (created exclusively). Text that is
    not UTF-8 is re-encoded from Windows-1252. Returns True if re-encoded."""
    size = os.fstat(fd).st_size
    out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        if transcode_text and size <= documents.MAX_TEXT_BYTES:
            data = os.pread(fd, size, 0)
            try:
                data.decode("utf-8")
                reencoded = False
            except UnicodeDecodeError:
                data = data.decode("cp1252", "replace").encode("utf-8")
                reencoded = True
            os.write(out, data)
            return reencoded
        offset = 0
        while offset < size:
            sent = os.sendfile(out, fd, offset, min(1 << 24, size - offset))
            if sent == 0:
                break
            offset += sent
        return False
    finally:
        os.close(out)


class LibreOfficeBackend(Backend, ExecutableBackend):
    id = "libreoffice"
    name = "LibreOffice"
    requirements = (Requirement("soffice", "office document conversion and PDF export",
                                package_hint="libreoffice-fresh"),)
    can_plan = True
    execution_tools = ("oosplash", "pdfinfo")

    def capabilities(self) -> Iterable[Capability]:
        yield from pairs(self.id, SOURCES, TARGETS)

    # -- preview --------------------------------------------------------------

    def plan(self, request: ConversionRequest) -> ConversionPlan:
        ensure_distinct(request.source, request.output)
        validate_options(request.options)
        src_id, dst_id = request.source_format.id, request.target_format.id
        argv = convert_argv("oosplash", "file:///<job-tmp>/profile", src_id, dst_id,
                            f"../tmp/src/output.{FORMAT_EXT[src_id]}")
        step = CommandStep(argv, f"convert to {request.target_format.name}: copies {request.source} into a private "
                                 f"job directory, converts it there with a throw-away LibreOffice profile, then "
                                 f"publishes {request.output} (or 'name (1)' etc. if taken)")
        notes = [w["message"] for w in fidelity_warnings(src_id, dst_id, 0)]
        return ConversionPlan(self.id, request, (step,), warnings=(*PLAN_WARNINGS, *notes))

    # -- execution contract -----------------------------------------------------

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        checks: list[CapabilityCheck] = []
        tool, exe = probe.executable_check("soffice")
        checks.append(exe)
        if tool is None:
            return RouteVerification(self.id, source.id, target.id, tuple(checks))
        try:
            launcher = probe.resolve_companion(tool, "oosplash")
            checks.append(CapabilityCheck(CapabilityLevel.EXECUTABLE, "oosplash", True, launcher.path))
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.EXECUTABLE, "oosplash", False, exc.message))
            return RouteVerification(self.id, source.id, target.id, tuple(checks))
        tools = [launcher]
        if not self.supports(source, target):
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"{source.id}->{target.id}", False,
                                          "route not declared by this backend"))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))
        try:
            filters = installed_filters(os.path.dirname(launcher.path))
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "filter registry", False, exc.message))
            return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))
        imp, (exp, _) = IMPORT_FILTERS[source.id], EXPORT_FILTERS[target.id]
        checks.append(CapabilityCheck(CapabilityLevel.DECODER, imp, imp in filters,
                                      "import filter installed" if imp in filters else "import filter missing"))
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, exp, exp in filters,
                                      "export filter installed" if exp in filters else "export filter missing"))
        sig_ok = signatures.has_signature_check(target.extension)
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"verify .{target.extension}", sig_ok,
                                      "output signature check available" if sig_ok else "no output signature check"))
        if target.id == "pdf":
            pdfinfo, check = probe.executable_check("pdfinfo")
            checks.append(CapabilityCheck(CapabilityLevel.ENCODER, "pdfinfo (PDF output validation)", check.ok,
                                          check.detail if check.ok else f"{check.detail} (install poppler)"))
            if pdfinfo is not None:
                tools.append(pdfinfo)
        checks.append(CapabilityCheck(CapabilityLevel.POLICY, "private profile", True,
                                      "fresh profile per job: macros, active content and network access disabled "
                                      "(best effort)"))
        return RouteVerification(self.id, source.id, target.id, tuple(checks), tuple(tools))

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
            src_dir = os.path.join(ctx.tmp_path, "src")
            os.mkdir(src_dir, 0o700)
            input_name = f"output.{FORMAT_EXT[src_id]}"
            info["reencoded"] = _copy_input(ctx.input_fd, os.path.join(src_dir, input_name),
                                            transcode_text=src_id in ("txt", "markdown"))
            info["input_name"] = f"../tmp/src/{input_name}"
            profile_user = os.path.join(ctx.tmp_path, "profile", "user")
            os.makedirs(profile_user, 0o700)
            with open(os.path.join(profile_user, "registrymodifications.xcu"), "x", encoding="utf-8") as fh:
                fh.write(profile_xcu())
        return InputInspection(tuple(checks), info=info)

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        src_id, dst_id = request.source_format.id, request.target_format.id
        profile_uri = Path(ctx.tmp_path, "profile").as_uri()
        argv = convert_argv(ctx.tools["oosplash"].path, profile_uri, src_id, dst_id, inspection.info["input_name"])
        warnings = fidelity_warnings(src_id, dst_id, inspection.info.get("linked_images", 0))
        if inspection.info.get("reencoded"):
            warnings.append({"code": "text_reencoded",
                             "message": "the text was not UTF-8 and was read as Windows-1252"})
        name = request.source.name
        env = {"XDG_CACHE_HOME": os.path.join(ctx.tmp_path, "cache"),
               "XDG_CONFIG_HOME": os.path.join(ctx.tmp_path, "config")}
        return JobCommand(argv, f"convert to {request.target_format.name}", extra_env=env,
                          warnings=tuple(warnings), diagnose=lambda outcome: diagnose(outcome, name))

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        dst_id = request.target_format.id
        problems = documents.validate_output(dst_id, output_fd)
        detail = "usable document"
        if not problems and dst_id == "pdf":
            pages, problem = pdf_pages(ctx, output_fd)
            if problem:
                problems.append(problem)
            else:
                detail = f"PDF with {pages} page{'s' if pages != 1 else ''}"
        return (job_check(CapabilityLevel.ENCODER, f"output {dst_id}", not problems,
                          "; ".join(problems) if problems else detail),)


def diagnose(outcome: ProcessOutcome, name: str) -> TransmuteError | None:
    text = f"{outcome.stdout.tail}\n{outcome.stderr.tail}"
    if NOT_LOADED in text:
        return InvalidInputError(f"LibreOffice could not open {name}: it is damaged, password-protected or not "
                                 f"the format its extension says", details=outcome.summary())
    error = next((line.strip() for line in text.splitlines() if line.strip().startswith("Error:")), None)
    if error:
        return ExternalToolError(f"LibreOffice failed: {error[6:].strip()[:200]}", details=outcome.summary())
    return None


def pdf_pages(ctx: ExecutionContext, fd: int) -> tuple[int | None, str | None]:
    """Page count of a PDF descriptor via ``pdfinfo``, or (None, problem)."""
    outcome = run_tool(ctx, (ctx.tools["pdfinfo"].path, f"/dev/fd/{fd}"), "pdfinfo", pass_fds=(fd,),
                       max_capture_bytes=64 * 1024)
    match = re.search(r"^Pages:\s+(\d+)", outcome.stdout.tail, re.MULTILINE)
    if outcome.returncode != 0 or not match:
        last = (outcome.stderr.tail.strip().splitlines() or ["no page count"])[-1]
        return None, f"pdfinfo: {last[:200]}"
    pages = int(match.group(1))
    return (pages, None) if pages > 0 else (None, "PDF has no pages")
