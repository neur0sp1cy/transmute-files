"""Preparing archive jobs (M5): create one archive from several inputs, and
extract an archive or decompress a single-file archive.

Conversion between archive formats is an ordinary job
(:meth:`BackendRegistry.prepare_job` with ``operation=convert``). These two
build a :class:`PreparedJob` the same way — canonical paths, identity
snapshots, a route whose static checks passed — but with several sources
(create) or an extracted output (extract), which the runner supports
(``PreparedJob.sources`` / ``PreparedJob.extracts``).
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from transmute_core.errors import (
    CapabilityError,
    ConfirmationRequiredError,
    EncryptedArchiveError,
    InvalidInputError,
    NotSupportedError,
    PasswordRequiredError,
    UsageError,
)
from transmute_files.backends.sevenzip import DECRYPTABLE, ENCRYPTABLE
from transmute_files.secrets import ArchiveSecrets, Secret
from transmute_core.paths import resolve_input_file, resolve_input_path, resolve_output_dir
from transmute_core.publish import snapshot_dir, snapshot_file
from transmute_files import archives
from transmute_files.backend import ConversionRequest
from transmute_files.capabilities import CapabilityProbe, RouteVerification
from transmute_files.formats import FileFormat, MediaKind, detect_format, resolve_format
from transmute_files.jobs import PreparedJob, new_job_id
from transmute_files.registry import BackendRegistry


def _backend(registry: BackendRegistry, backend_id: str) -> Any:
    found = next((b for b in registry.backends if b.id == backend_id), None)
    if found is None:
        raise CapabilityError(f"the {backend_id} backend is not registered")
    return found


def _chosen(route: RouteVerification, what: str) -> RouteVerification:
    if not route.verified:
        failed = route.failures[0] if route.failures else None
        raise CapabilityError(f"{what} is not available on this machine"
                              + (f" ({failed.level.value} {failed.subject}: {failed.detail})" if failed else ""),
                              details={"routes": [route.to_dict()]})
    return route


def archive_target(target: str) -> FileFormat:
    fmt = resolve_format(target)
    if fmt.id not in archives.WRITABLE and fmt.id not in archives.SINGLE:
        raise UsageError(f"{fmt.name} is not an archive format TRANSMUTE writes",
                         hint="choose zip, 7z, tar, tar.gz, tar.bz2, tar.xz, tar.zst, gz, bz2, xz or zst")
    return fmt


def prepare_create(registry: BackendRegistry, inputs: Sequence[str | os.PathLike[str]], target: str, *,
                   probe: CapabilityProbe, output_dir: Path | None = None, name: str | None = None,
                   options: Mapping[str, Any] | None = None, secrets: ArchiveSecrets | None = None) -> PreparedJob:
    """One archive (or one compressed file) from ``inputs``; an AES-256 ZIP/7z
    (7-Zip) when ``secrets.new_password`` is set."""
    encrypt = secrets is not None and secrets.new_password is not None
    if not inputs:
        raise UsageError("nothing to archive")
    fmt = archive_target(target)
    sources = [resolve_input_path(p) for p in inputs]
    if len(set(sources)) != len(sources):
        raise UsageError("the same file or folder was given twice")
    single = fmt.id in archives.SINGLE
    if single and (len(sources) != 1 or not sources[0].is_file()):
        raise UsageError(f"{fmt.name} compresses exactly one file",
                         hint=f"to combine several files or folders, choose TAR.{fmt.name} or ZIP")
    out_dir = resolve_output_dir(output_dir) if output_dir is not None else archives.default_destination(sources)
    for src in sources:
        if src.is_dir() and (out_dir == src or src in out_dir.parents):
            raise UsageError(f"the archive cannot be saved inside {src}, which it would contain",
                             hint="choose another folder with --output-dir")
    opts = {**dict(options or {}), "operation": "create"}
    archives.validate_level(opts, fmt.id)
    if encrypt:
        if fmt.id not in ENCRYPTABLE:
            raise UsageError(f"{fmt.name} cannot be encrypted", hint="only ZIP and 7z support encryption (AES-256)")
        check_zip_password(fmt.id, secrets.new_password)
        opts["secrets"] = secrets
        backend = _backend(registry, "sevenzip")
        route = _chosen(backend.verify_operation("create", None, fmt, probe), f"creating an encrypted {fmt.name}")
    else:
        backend = _backend(registry, "compress" if single else "archive")
        route = _chosen(backend.verify_operation("create", None, fmt, probe), f"creating {fmt.name}")
    if single:
        stem, ext = (archives.validate_archive_name(name) if name else sources[0].name), fmt.extension
    else:
        stem, ext = archives.validate_archive_name(name or archives.default_archive_name(sources)), fmt.extension
        if stem.lower().endswith("." + ext):  # "photos.zip" typed as the name
            stem = stem[: -(len(ext) + 1)] or stem
    request = ConversionRequest(sources[0], _pseudo_source(sources[0]), fmt, out_dir / f"{stem}.{ext}", opts)
    return PreparedJob(
        job_id=new_job_id(), backend=backend, request=request, output_dir=out_dir, output_stem=stem,
        input_identity=snapshot_file(sources[0]) if sources[0].is_file() else _NO_FILE,
        output_dir_identity=snapshot_dir(out_dir), route=route,
        sources=tuple(sources),
        source_identities=tuple(snapshot_dir(s) if s.is_dir() else snapshot_file(s) for s in sources),
        output_extension=ext,
    )


def prepare_extract(registry: BackendRegistry, archive: str | os.PathLike[str], *, probe: CapabilityProbe,
                    output_dir: Path | None = None, secrets: ArchiveSecrets | None = None) -> PreparedJob:
    """Unpack ``archive`` into a new folder (or its single top-level item), or
    decompress a GZ/BZ2/XZ/ZST file, next to it or into ``output_dir``.
    Password-protected ZIP/7z/RAR go to 7-Zip with the password from
    ``secrets`` (``password_required`` without one)."""
    src = resolve_input_file(archive)
    try:
        fmt = detect_format(Path(os.fspath(archive)))
    except InvalidInputError as exc:
        raise NotSupportedError(f"{Path(os.fspath(archive)).name} is not an archive") from exc
    if fmt.id not in archives.READABLE and fmt.id not in archives.SINGLE:
        raise NotSupportedError(f"{fmt.name} is not an archive")
    options: dict[str, Any] = {"operation": "extract"}
    enc = probe_encryption(src, fmt, probe) if fmt.id in DECRYPTABLE else {"encrypted": False}
    if enc["encrypted"]:
        backend = _backend(registry, "sevenzip")
        route = backend.verify_operation("extract", fmt, None, probe)
        if not route.verified:
            raise seven_zip_unavailable(src.name, route)
        secrets = secrets or ArchiveSecrets()
        if secrets.for_input(os.fspath(archive)) is None and secrets.for_input(str(src)) is None:
            raise PasswordRequiredError(f"{src.name} is password-protected: a password is needed",
                                        hint="enter the archive's password", details={"encryption": _public(enc)})
        options.update(secrets=secrets, source_encrypted=True, input_as_given=os.fspath(archive))
    else:
        backend = _backend(registry, "compress" if fmt.id in archives.SINGLE else "archive")
        route = _chosen(backend.verify_operation("extract", fmt, None, probe), f"extracting {fmt.name}")
    out_dir = resolve_output_dir(output_dir) if output_dir is not None else src.parent
    stem = archives.archive_stem(Path(os.fspath(archive)))
    request = ConversionRequest(src, fmt, fmt, out_dir / stem, options)
    return PreparedJob(
        job_id=new_job_id(), backend=backend, request=request, output_dir=out_dir, output_stem=stem,
        input_identity=snapshot_file(src), output_dir_identity=snapshot_dir(out_dir), route=route, extracts=True,
    )


def prepare_convert(registry: BackendRegistry, archive: str | os.PathLike[str], target: str, *,
                    probe: CapabilityProbe, output_dir: Path | None = None,
                    options: Mapping[str, Any] | None = None, secrets: ArchiveSecrets | None = None) -> PreparedJob:
    """Archive → archive. Ordinary conversions stay with bsdtar
    (``prepare_job``); 7-Zip takes over when the source is password-protected
    or the new archive is encrypted. An encrypted source never becomes an
    unencrypted archive without ``secrets.allow_unencrypted``."""
    secrets = secrets or ArchiveSecrets()
    opts = {**dict(options or {}), "operation": "convert"}
    src = resolve_input_file(archive)
    fmt = detect_format(Path(os.fspath(archive)))
    dst = resolve_format(target)
    if dst.id not in archives.WRITABLE:
        # RAR (read-only) and non-archive targets: refused before any password
        # is used or anything is listed, decrypted or staged.
        raise NotSupportedError(f"TRANSMUTE cannot write {dst.name} archives",
                                hint="choose zip, 7z, tar, tar.gz, tar.bz2, tar.xz or tar.zst")
    enc = probe_encryption(src, fmt, probe) if fmt.id in DECRYPTABLE else {"encrypted": False}
    encrypt = secrets.new_password is not None
    if encrypt and dst.id not in ENCRYPTABLE:
        raise UsageError(f"{dst.name} cannot be encrypted", hint="only ZIP and 7z support encryption (AES-256)")
    check_zip_password(dst.id, secrets.new_password)
    if not enc["encrypted"] and not encrypt:
        return registry.prepare_job(Path(os.fspath(archive)), target, probe=probe, output_dir=output_dir, options=opts)
    if fmt.id == dst.id and not encrypt:  # re-encrypting (a new password) is a real conversion
        raise NotSupportedError(f"input is already {dst.name}")
    # Without 7-Zip, asking for a password or a confirmation would be useless:
    # say what is missing first (as prepare_extract does).
    backend = _backend(registry, "sevenzip")
    route = backend.verify_operation("convert", fmt, dst, probe, encrypt=encrypt, source_encrypted=enc["encrypted"])
    if not route.verified and enc["encrypted"]:
        raise seven_zip_unavailable(src.name, route)
    if enc["encrypted"] and not encrypt and not secrets.allow_unencrypted:
        raise ConfirmationRequiredError(
            f"{src.name} is password-protected; converting it to {dst.name} without a password would leave its "
            f"contents unprotected",
            hint="encrypt the new archive, or confirm that it may be unencrypted (--allow-unencrypted)")
    if enc["encrypted"] and secrets.for_input(os.fspath(archive)) is None and secrets.for_input(str(src)) is None:
        raise PasswordRequiredError(f"{src.name} is password-protected: a password is needed",
                                    hint="enter the archive's password", details={"encryption": _public(enc)})
    route = _chosen(route, f"converting to an {'encrypted ' if encrypt else ''}{dst.name}")
    archives.validate_level(opts, dst.id)
    opts.update(secrets=secrets, source_encrypted=bool(enc["encrypted"]), input_as_given=os.fspath(archive))
    out_dir = resolve_output_dir(output_dir) if output_dir is not None else src.parent
    stem = archives.archive_stem(Path(os.fspath(archive)))
    request = ConversionRequest(src, fmt, dst, out_dir / f"{stem}.{dst.extension}", opts)
    return PreparedJob(job_id=new_job_id(), backend=backend, request=request, output_dir=out_dir, output_stem=stem,
                       input_identity=snapshot_file(src), output_dir_identity=snapshot_dir(out_dir), route=route)


def seven_zip_unavailable(name: str, route: RouteVerification) -> EncryptedArchiveError:
    """Missing 7-Zip, or one too old to unpack safely (before 25.01)."""
    old = next((c for c in route.failures if c.subject == "7-Zip version"), None)
    if old is not None:
        found = old.detail.split(";")[0]
        return EncryptedArchiveError(
            f"{name} is password-protected; 7-Zip {found} is too old to open it safely (25.01 or newer has the "
            f"symbolic-link checks TRANSMUTE relies on, CVE-2025-55188)",
            hint="update 7-Zip to 25.01 or newer (sudo pacman -Syu)", details={"routes": [route.to_dict()]})
    return EncryptedArchiveError(f"{name} is password-protected and 7-Zip is not available",
                                 hint="install 7-Zip (pacman -S 7zip) to open password-protected archives")


def probe_encryption(src: Path, fmt: FileFormat, probe: CapabilityProbe, *, timeout: float = 60.0) -> dict[str, Any]:
    """Whether an archive is password-protected, without a password and
    without extracting: ``{"encrypted", "headers" (names hidden), "method",
    "known"}``. With 7-Zip: its technical listing (``Encrypted = +``; a listing
    that stops at the password prompt means encrypted headers). Without 7-Zip:
    ZIP entry flags, else unknown (reported as not encrypted, ``known: False``)."""
    from transmute_core.publish import open_verified_input
    from transmute_core.runner import ProcessSpec, controlled_env, run_process
    from transmute_files import signatures
    from transmute_files.backends.archive import zip_is_encrypted
    from transmute_files.backends.sevenzip import list_argv, parse_7z_listing

    fd = open_verified_input(src, snapshot_file(src))
    try:
        head = os.pread(fd, signatures.HEAD_BYTES, 0)
        try:
            seven = probe.resolve_tool("7z")
        except CapabilityError:
            seven = None
        if seven is None:
            enc = fmt.id == "zip" and zip_is_encrypted(fd)
            return {"encrypted": enc, "headers": False, "method": None, "known": fmt.id == "zip"}
        outcome = run_process(ProcessSpec(argv=list_argv(seven.path, fmt.id, head, fd), env=controlled_env(),
                                          pass_fds=(fd,), timeout=timeout, max_capture_bytes=64 * 1024 * 1024,
                                          expected_executable=seven.launch_identity))
    finally:
        os.close(fd)
    text = f"{outcome.stdout.tail}\n{outcome.stderr.tail}".lower()
    if outcome.returncode != 0:
        if "break signaled" in text or "enter password" in text or "encrypted" in text:
            return {"encrypted": True, "headers": True, "method": "AES-256" if fmt.id == "7z" else None, "known": True}
        return {"encrypted": False, "headers": False, "method": None, "known": False}
    inventory, enc = parse_7z_listing(outcome.stdout.tail)
    return {"encrypted": enc["encrypted"], "headers": False, "method": enc["method"], "known": True,
            "inventory": inventory}


def _public(enc: dict[str, Any]) -> dict[str, Any]:
    """Encryption facts safe for error details (no listing objects)."""
    return {k: enc.get(k) for k in ("encrypted", "headers", "method", "known")}


def check_zip_password(fmt_id: str, secret: Secret | None) -> None:
    """7-Zip refuses non-ASCII passwords for ZIP (E_INVALIDARG): say so before
    anything runs instead of failing at the end."""
    if fmt_id == "zip" and secret is not None and not secret.is_ascii():
        raise UsageError("ZIP passwords must use ASCII characters (7-Zip does not accept others for ZIP)",
                         hint="use a password without accents or symbols outside ASCII, or choose 7z")


def _pseudo_source(path: Path) -> FileFormat:
    """Create jobs have no single source format; the first input's is used
    only for display (``request.source_format``)."""
    try:
        return detect_format(path)
    except InvalidInputError:
        return FileFormat("file", "File", MediaKind.ARCHIVE, (path.suffix.lstrip(".") or "bin",),
                          "application/octet-stream")


class _NoFile:
    """Placeholder identity for create jobs whose first input is a folder
    (never used: create jobs open no input descriptor)."""

    dev = ino = size = mtime_ns = file_type = -1

    def differences(self, st: os.stat_result) -> dict[str, Any]:  # pragma: no cover - never called
        return {"identity": "folder input"}


_NO_FILE: Any = _NoFile()


def archive_facts(path: str | os.PathLike[str], probe: CapabilityProbe, *, timeout: float = 60.0,
                  listing_limit: int = 50) -> dict[str, Any]:
    """Read-only facts for ``info`` and the inspector: entry counts, unpacked
    size, ratio, encryption and a bounded listing, from ``bsdtar -tv`` on the
    verified descriptor (nothing is extracted). Single-file formats report
    only what is known without decompressing (``null`` otherwise)."""
    from transmute_core.publish import open_verified_input
    from transmute_core.runner import ProcessSpec, controlled_env, run_process
    from transmute_files import signatures
    from transmute_files.backends.archive import LIST_CAPTURE, encrypted_in, zip_is_encrypted

    src = resolve_input_file(path)
    fmt = detect_format(Path(os.fspath(path)))
    size = src.stat().st_size
    facts: dict[str, Any] = {"format": fmt.id, "single_file": fmt.id in archives.SINGLE, "files": None, "dirs": None,
                             "links": None, "unpacked_bytes": None, "ratio": None, "encrypted": False,
                             "top_level": None, "entries": None, "unsafe": None, "encryption_method": None,
                             "names_encrypted": False, "encryption_known": fmt.id in archives.SINGLE}
    fd = open_verified_input(src, snapshot_file(src))
    try:
        if not signatures.matches(fmt.extension, os.pread(fd, signatures.HEAD_BYTES, 0)):
            raise InvalidInputError(f"content does not look like .{fmt.extension}")
        if fmt.id in archives.SINGLE:
            facts.update(files=1, dirs=0, top_level=[archives.archive_stem(Path(os.fspath(path)))])
            return facts
        if fmt.id == "zip" and zip_is_encrypted(fd):
            facts["encrypted"] = True
        if fmt.id in DECRYPTABLE:
            enc = probe_encryption(src, fmt, probe)
            facts.update(encrypted=facts["encrypted"] or enc["encrypted"], encryption_method=enc["method"],
                         names_encrypted=enc["headers"], encryption_known=enc["known"])
            if enc["headers"]:
                return facts  # names are encrypted: nothing more is known without the password
            if enc["encrypted"] and enc.get("inventory") is not None:
                inv = enc["inventory"]  # names are readable: 7-Zip listed them without the password
                facts.update(archives.summarize(inv, size))
                facts.update(entries=inv.listing(listing_limit), entry_count=len(inv.entries),
                             unsafe=archives.safety_problems(inv)[:3])
                return facts
        tool = probe.resolve_tool("bsdtar")
        outcome = run_process(ProcessSpec(
            argv=(tool.path, "--passphrase", archives.NO_PASSPHRASE, "-tvf", f"/dev/fd/{fd}"),
            env=controlled_env(), pass_fds=(fd,), timeout=timeout, max_capture_bytes=LIST_CAPTURE,
            expected_executable=tool.launch_identity))
    finally:
        os.close(fd)
    if outcome.returncode != 0 or outcome.stdout.truncated:
        if encrypted_in(outcome.stderr.tail):
            facts["encrypted"] = True
            return facts
        raise InvalidInputError(f"{src.name} is damaged or not a readable archive")
    inv = archives.parse_listing(outcome.stdout.tail)
    facts.update(archives.summarize(inv, size))
    facts["entries"] = inv.listing(listing_limit)
    facts["entry_count"] = len(inv.entries)
    facts["unsafe"] = archives.safety_problems(inv)[:3]
    return facts
