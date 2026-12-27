"""Archive backend (libarchive's ``bsdtar``): create, extract and convert archives.

Formats: ZIP, 7z, TAR, TAR.GZ, TAR.BZ2, TAR.XZ, TAR.ZST (read and write) and
RAR (read: extract and convert from, unencrypted RAR 4/5 as libarchive
supports). Single-file GZ/BZ2/XZ/ZST belong to the compression backend.

Commands (``bsdtar`` always gets ``--passphrase <dummy>`` when it reads an
archive, so encrypted entries fail instead of prompting)::

    create:  bsdtar -c <format> [--options <level>] -s ',^\\./,,' -f output.<ext> @../tmp/manifest.mtree
    convert: bsdtar -c <format> [--options <level>] -f output.<ext> @/dev/fd/N
    extract: bsdtar -x --no-same-owner --no-same-permissions --no-xattrs --no-acls
                    --no-fflags -f /dev/fd/N -C output

* The archive is listed first (``bsdtar -tv``) and refused if an entry is
  unsafe (absolute path, ``..``, link pointing outside, device/FIFO/socket),
  if it exceeds TRANSMUTE's limits, or if the unpacked size does not fit the
  free space of the destination. bsdtar's own defaults (no ``..``, no
  absolute paths, no writing through symlinks) apply as a second layer, and
  the extracted tree is checked again before it is published.
* Validation lists the produced archive and compares it with what was meant
  to go in (names, types, file sizes): a conversion must keep every entry.
"""

from __future__ import annotations

import os
import re
import stat
import zipfile
from collections.abc import Iterable, Mapping
from typing import Any

from transmute_core.errors import (
    CapabilityError,
    EncryptedArchiveError,
    ExternalToolError,
    InsufficientSpaceError,
    InvalidInputError,
    NotSupportedError,
    TransmuteError,
    UnsafeArchiveError,
    UsageError,
)
from transmute_core.paths import ensure_distinct
from transmute_core.runner import ProcessOutcome
from transmute_files import archives, signatures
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

#: libarchive components each format needs (from ``bsdtar --version``).
NEEDS = {"zip": "zlib", "7z": "liblzma", "tar.gz": "zlib", "tar.bz2": "bz2lib", "tar.xz": "liblzma",
         "tar.zst": "libzstd"}
OPERATIONS = ("create", "extract", "convert")
LIST_CAPTURE = 64 * 1024 * 1024

PLAN_WARNINGS = ("preview only: the archive is listed and checked when the operation runs",
                 "bsdtar (libarchive) parses the archive itself; this is not a sandbox")


def operation_of(options: Mapping[str, Any]) -> str:
    op = options.get("operation", "convert")
    if op not in OPERATIONS:
        raise UsageError(f"unknown archive operation {op!r}")
    return op


def write_argv(fmt_id: str, level: str | None) -> list[str]:
    args = list(archives.WRITE_ARGS[fmt_id])
    if level and fmt_id in archives.LEVEL_OPTIONS:
        args += ["--options", archives.LEVEL_OPTIONS[fmt_id][level]]
    return args


def command_argv(bsdtar: str, op: str, src_id: str, dst_id: str, input_ref: str, output_name: str,
                 level: str | None) -> tuple[str, ...]:
    """The one argv builder used by the preview and the job."""
    if op == "create":
        # The manifest names entries "./name" (mtree full paths); -s stores them as "name".
        return (bsdtar, "-c", *write_argv(dst_id, level), "-s", ",^\\./,,", "-f", output_name,
                "@../tmp/manifest.mtree")
    if op == "convert":
        return (bsdtar, "--passphrase", archives.NO_PASSPHRASE, "-c", *write_argv(dst_id, level),
                "-f", output_name, f"@{input_ref}")
    return (bsdtar, "--passphrase", archives.NO_PASSPHRASE, "-x", "--no-same-owner", "--no-same-permissions",
            "--no-xattrs", "--no-acls", "--no-fflags", "-f", input_ref, "-C", "output")


def list_archive(ctx: ExecutionContext, fd: int, what: str) -> tuple[ProcessOutcome, archives.Inventory | None]:
    outcome = run_tool(ctx, (ctx.tools["bsdtar"].path, "--passphrase", archives.NO_PASSPHRASE, "-tvf", f"/dev/fd/{fd}"),
                       what, pass_fds=(fd,), max_capture_bytes=LIST_CAPTURE)
    if outcome.returncode != 0 or outcome.stdout.truncated:
        return outcome, None
    return outcome, archives.parse_listing(outcome.stdout.tail)


def encrypted_in(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in archives.ENCRYPTION_MARKERS)


def zip_is_encrypted(fd: int) -> bool:
    from transmute_files.documents import open_package
    try:
        with open_package(fd) as zf:
            return any(info.flag_bits & 0x1 for info in zf.infolist())
    except (zipfile.BadZipFile, OSError, EOFError, ValueError):
        return False


def _kind(e: archives.Entry) -> str:
    return "file" if e.kind == "hardlink" else e.kind  # a hard link is a file with another name


def compare(expected: Iterable[archives.Entry], produced: archives.Inventory) -> list[str]:
    """What the produced archive lacks, adds or changed compared with what
    should be in it (names, types, file sizes). Every stored entry counts
    exactly: a name stored twice (TAR revisions) must be stored twice, no
    more, and its records must keep their order. A name the source does not
    have is a problem too. Folders may be implied by their contents or added;
    a hard link may become a file (same data under another name).

    Records are told apart by type and size only (contents are not read), so
    two same-size revisions that swap places go unnoticed."""
    def index(entries: Iterable[archives.Entry]) -> dict[str, list[archives.Entry]]:
        out: dict[str, list[archives.Entry]] = {}
        for e in entries:
            if e.kind != "dir":
                out.setdefault(archives._norm(e.name), []).append(e)
        return out

    def same(want: archives.Entry, got: archives.Entry) -> bool:
        return _kind(got) == _kind(want) and not (want.kind == "file" and got.kind == "file" and got.size != want.size)

    def reordered(entries: list[archives.Entry], got: list[archives.Entry]) -> bool:
        rest = list(got)
        for w in entries:
            match = next((g for g in rest if same(w, g)), None)
            if match is None:
                return False
            rest.remove(match)
        return True

    def shape(e: archives.Entry) -> str:
        return f"{e.size} bytes" if _kind(e) == "file" else e.kind

    want, have = index(expected), index(produced.entries)
    problems: list[str] = []
    for name, entries in want.items():
        got = have.get(name, [])
        if not got:
            problems.append(f"missing {name!r}")
            continue
        if len(got) != len(entries):
            problems.append(f"{name!r} is stored {len(got)} time(s), expected {len(entries)}")
            continue
        wrong = [i for i, (w, g) in enumerate(zip(entries, got)) if not same(w, g)]
        if not wrong:
            continue
        if len(entries) > 1 and reordered(entries, got):
            problems.append(f"{name!r} records are out of order: {', '.join(shape(g) for g in got)}; "
                            f"expected {', '.join(shape(w) for w in entries)}")
            continue
        w, g = entries[wrong[0]], got[wrong[0]]
        which = f"{name!r} record {wrong[0] + 1}" if len(entries) > 1 else repr(name)
        problems.append(f"{which} has {g.size} bytes, expected {w.size}" if _kind(g) == _kind(w)
                        else f"{which} is a {g.kind}, expected {w.kind}")
    problems += [f"unexpected {name!r}" for name in have if name not in want]
    have_dirs = {archives._norm(e.name) for e in produced.entries if e.kind == "dir"}
    have_dirs |= {"/".join(n.split("/")[:i]) for n in have for i in range(1, n.count("/") + 1)}
    for entry in expected:
        name = archives._norm(entry.name)
        if entry.kind == "dir" and name and name not in have_dirs:
            problems.append(f"missing folder {name!r}")
    return problems[:8]


class ArchiveBackend(Backend, ExecutableBackend):
    id = "archive"
    name = "Archives (bsdtar)"
    requirements = (Requirement("bsdtar", "archive creation, extraction and conversion", package_hint="libarchive"),)
    can_plan = True
    execution_tools = ("bsdtar",)

    def capabilities(self) -> Iterable[Capability]:
        # Convert routes; create/extract are operations, verified separately.
        yield from pairs(self.id, archives.READABLE, archives.WRITABLE)

    # -- verification ----------------------------------------------------------------

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        return self.verify_operation("convert", source, target, probe)

    def verify_operation(self, op: str, source: FileFormat | None, target: FileFormat | None,
                         probe: CapabilityProbe) -> RouteVerification:
        src_id, dst_id = (source.id if source else "files"), (target.id if target else "folder")
        checks: list[CapabilityCheck] = []
        tool, exe = probe.executable_check("bsdtar")
        checks.append(exe)
        if tool is None:
            return RouteVerification(self.id, src_id, dst_id, tuple(checks))
        try:
            version = probe.run(tool, ("--version",))
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "bsdtar --version", False, exc.message))
            return RouteVerification(self.id, src_id, dst_id, tuple(checks), (tool,))
        components = set(re.findall(r"(\w+)/[\d.]+", version))
        ok_read = op == "create" or (source is not None and source.id in archives.READABLE)
        checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"read {src_id}", ok_read and _has(source, components),
                                      "libarchive reads it" if ok_read else "not a readable archive format"))
        ok_write = op == "extract" or (target is not None and target.id in archives.WRITABLE)
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"write {dst_id}", ok_write and _has(target, components),
                                      "libarchive writes it" if ok_write else "not a writable archive format"))
        if op != "extract" and target is not None:
            sig = signatures.has_signature_check(target.extension)
            checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"verify .{target.extension}", sig,
                                          "output signature check available" if sig else "no output signature check"))
        checks.append(CapabilityCheck(CapabilityLevel.POLICY, "entry safety", True,
                                      "unsafe paths, outside links and special files refused before bsdtar runs"))
        return RouteVerification(self.id, src_id, dst_id, tuple(checks), (tool,))

    # -- preview ----------------------------------------------------------------------

    def plan(self, request: ConversionRequest) -> ConversionPlan:
        ensure_distinct(request.source, request.output)
        op = operation_of(request.options)
        level = archives.validate_level(request.options, request.target_format.id)
        argv = command_argv("bsdtar", op, request.source_format.id, request.target_format.id, "/dev/fd/<input-fd>",
                            f"output.{request.target_format.extension}", level)
        step = CommandStep(argv, f"{op} {request.target_format.name}: lists and checks {request.source}, then "
                                 f"writes into a private staging directory and publishes {request.output}")
        return ConversionPlan(self.id, request, (step,), warnings=PLAN_WARNINGS)

    # -- job ---------------------------------------------------------------------------

    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        op = operation_of(request.options)
        archives.validate_level(request.options, request.target_format.id)
        info: dict[str, Any] = {"operation": op}
        if op == "create":
            manifest = archives.build_manifest(ctx.sources)
            with open(os.path.join(ctx.tmp_path, "manifest.mtree"), "x", encoding="utf-8") as fh:
                fh.write(manifest.text)
            info.update(expected=manifest.entries, skipped=manifest.skipped, renamed=manifest.renamed)
            _check_space(ctx, sum(e.size for e in manifest.entries))
            return InputInspection((job_check(CapabilityLevel.INPUT, "inputs", True,
                                              f"{len(manifest.entries)} entries"),), info=info)

        head = os.pread(ctx.input_fd, signatures.HEAD_BYTES, 0)
        ext = request.source_format.extension
        ok = signatures.matches(ext, head)
        checks = [job_check(CapabilityLevel.INPUT, "signature", ok,
                            "content matches extension" if ok else f"content does not look like .{ext}")]
        if not ok:
            return InputInspection(tuple(checks), info=info)
        name = request.source.name
        if request.source_format.id == "zip" and zip_is_encrypted(ctx.input_fd):
            raise EncryptedArchiveError(f"{name} is password-protected",
                                        hint="TRANSMUTE does not decrypt archives; unpack it with the password elsewhere")
        outcome, inv = list_archive(ctx, ctx.input_fd, "archive listing")
        if inv is None:
            if encrypted_in(outcome.stderr.tail):
                raise EncryptedArchiveError(f"{name} is password-protected (or its headers are encrypted)",
                                            hint="TRANSMUTE does not decrypt archives")
            last = (outcome.stderr.tail.strip().splitlines() or ["unreadable"])[-1]
            raise InvalidInputError(f"{name} is damaged or not a readable {request.source_format.name} archive: "
                                    f"{last[:160]}", details=outcome.summary())
        problems = archives.safety_problems(inv)
        if problems:
            raise UnsafeArchiveError(f"{name} is not unpacked or converted: {problems[0]}",
                                     details={"problems": problems})
        info["inventory"] = inv
        if op == "convert":
            reject_unrepresentable(inv, request.target_format, name)
        repeated = archives.repeated_paths(inv)
        if op == "extract" and repeated:
            info["repeated"] = repeated
        if op == "extract":
            _check_space(ctx, inv.total_size)
            out_dir = os.path.join(os.path.dirname(ctx.tmp_path), "out", "output")
            os.mkdir(out_dir)  # umask applies: the published folder gets normal permissions
            top = inv.top_level()
            stem = archives.archive_stem(request.source)
            if len(top) == 1 and top[0][1] in ("dir", "file"):
                item, kind = top[0]
                pub_stem, pub_ext = (item, "") if kind == "dir" else archives.split_name(item)
                info["extracted"] = (f"output/{item}", pub_stem, pub_ext)
            else:
                info["extracted"] = ("output", stem, "")
        return InputInspection(tuple(checks), info=info)

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        op = inspection.info["operation"]
        level = archives.validate_level(request.options, request.target_format.id)
        argv = command_argv(ctx.tools["bsdtar"].path, op, request.source_format.id, request.target_format.id,
                            f"/dev/fd/{ctx.input_fd}", ctx.output_name, level)
        warnings: list[dict[str, Any]] = []
        if inspection.info.get("skipped"):
            n = len(inspection.info["skipped"])
            warnings.append({"code": "special_files_skipped", "count": n,
                             "message": f"{n} special file{'s' if n != 1 else ''} (FIFO, socket, device) not archived"})
        for old, new in inspection.info.get("renamed", []):
            warnings.append({"code": "duplicate_name_renamed", "message": f"two inputs are named {old!r}; one is "
                                                                          f"stored as {new!r}"})
        warnings.extend(repeated_warning(inspection.info.get("repeated", ())))
        if level and request.target_format.id not in archives.LEVEL_OPTIONS:
            warnings.append({"code": "level_not_applicable",
                             "message": f"{request.target_format.name} is not compressed; the level does not apply"})
        name = request.source.name
        return JobCommand(argv, f"{op} {request.target_format.name}", warnings=tuple(warnings),
                          diagnose=lambda outcome: diagnose(outcome, name))

    def extracted_output(self, request: ConversionRequest, ctx: ExecutionContext,
                         inspection: InputInspection) -> tuple[str, str, str]:
        return inspection.info["extracted"]

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        op = inspection.info["operation"]
        if op == "extract":
            return (extraction_check(inspection.info["inventory"], output_fd),)
        outcome, produced = list_archive(ctx, output_fd, "output listing")
        if produced is None:
            last = (outcome.stderr.tail.strip().splitlines() or ["unreadable"])[-1]
            return (job_check(CapabilityLevel.ENCODER, "output archive", False, f"cannot list it: {last[:160]}"),)
        expected = inspection.info["expected"] if op == "create" else inspection.info["inventory"].entries
        problems = compare(expected, produced)
        return (job_check(CapabilityLevel.ENCODER, "output archive", not problems,
                          "; ".join(problems) if problems else f"{produced.files} files, {produced.dirs} folders"),)


def reject_unrepresentable(inv: archives.Inventory, target: FileFormat, name: str) -> None:
    """The target-format check shared by every conversion route (bsdtar
    streaming and 7-Zip, encrypted or not), before anything is unpacked."""
    what = archives.unsupported_by_target(inv, target.id)
    if what is not None:
        raise NotSupportedError(f"{name} contains {what}, which {target.name} cannot store",
                                hint="convert to a TAR format instead")


def repeated_warning(repeated: Iterable[str]) -> list[dict[str, Any]]:
    names = list(repeated)
    if not names:
        return []
    return [{"code": "repeated_entries", "count": len(names),
             "message": f"{len(names)} name(s) are stored more than once (for example {names[0]!r}); a folder holds "
                        f"one file per name, so the last stored version was kept"}]


def extraction_check(inv: archives.Inventory, output_fd: int) -> CapabilityCheck:
    """An extracted folder or single file against the archive listing (shared
    by bsdtar and 7-Zip extraction)."""
    st = os.fstat(output_fd)
    if stat.S_ISDIR(st.st_mode):
        problems = archives.extracted_tree_problems(output_fd, inv)
    else:
        top = [e for e in inv.entries if e.kind == "file"]
        problems = [] if top and st.st_size == top[-1].size else ["extracted file has an unexpected size"]
    return job_check(CapabilityLevel.ENCODER, "extracted contents", not problems,
                     "; ".join(problems) if problems else f"{inv.files} files, {inv.dirs} folders")


def _has(fmt: FileFormat | None, components: set[str]) -> bool:
    need = NEEDS.get(fmt.id) if fmt else None
    return need is None or need in components


def _check_space(ctx: ExecutionContext, needed: int) -> None:
    if needed > archives.MAX_UNPACKED_BYTES:
        raise InsufficientSpaceError(f"the contents are {needed / 1024**3:.1f} GiB, above TRANSMUTE's "
                                     f"{archives.MAX_UNPACKED_BYTES // 1024**3} GiB limit")
    st = os.statvfs(ctx.tmp_path)
    free = st.f_bavail * st.f_frsize
    if needed + archives.FREE_SPACE_MARGIN > free:
        raise InsufficientSpaceError(f"not enough free space: {needed / 1024**2:.1f} MiB needed, "
                                     f"{free / 1024**2:.1f} MiB free (with a safety margin)")


def diagnose(outcome: ProcessOutcome, name: str) -> TransmuteError | None:
    if outcome.returncode == 0:
        return None
    err = outcome.stderr.tail
    if encrypted_in(err):
        return EncryptedArchiveError(f"{name} is password-protected", hint="TRANSMUTE does not decrypt archives",
                                     details=outcome.summary())
    last = (err.strip().splitlines() or [f"exit status {outcome.returncode}"])[-1]
    return ExternalToolError(f"bsdtar failed: {last[:200]}", details=outcome.summary())
