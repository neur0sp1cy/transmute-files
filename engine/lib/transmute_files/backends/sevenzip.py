"""7-Zip backend (official ``7z``, Arch package ``7zip``): password-protected archives.

Used only where encryption is involved; everything else stays with bsdtar.

* **create** an AES-256 ZIP or 7z (7z: file names/headers encrypted too,
  ``-mhe=on``, unless turned off). The inputs are copied into the job's
  private ``tmp/tree`` (same names, links and skipped special files as
  bsdtar's manifest), and 7-Zip packs that folder.
* **extract** a password-protected ZIP (AES or legacy ZipCrypto), 7z or RAR.
* **convert** from an encrypted archive, or into an encrypted ZIP/7z: the
  source is unpacked into ``tmp/tree`` (7-Zip with the password, or bsdtar for
  an unencrypted source), checked like any extraction, then packed by 7-Zip
  (encrypted output) or bsdtar (unencrypted output, only when that was
  explicitly allowed).

**Passwords** reach 7-Zip only on stdin (``ProcessSpec.stdin_data``): ``7z a
-p`` (switch without value) prompts and reads one line; ``7z x``/``l`` prompt
when they meet encryption (``-p`` must not be given there: an empty ``-p``
means "empty password"). Never in argv, the environment or a file. Without a
password the prompt reads EOF and 7-Zip stops ("Break signaled").

**Safety** is the same as for bsdtar: the archive is listed first (with the
password for encrypted headers) and refused for absolute paths, ``..``,
special files, repeated names a folder cannot hold, entries the target cannot
store and its unpacked size; everything is unpacked inside the private
staging directory; the unpacked tree is checked (only files, folders and
links that stay inside) before anything is packed or published.

7-Zip stores a symlink's target as (encrypted) data, so TRANSMUTE cannot
check link targets before 7-Zip unpacks. It relies on 7-Zip's own link
checks there, which upstream rewrote in 25.01 (CVE-2025-55188: "7-Zip before
25.01 does not always properly handle symbolic links during extraction";
``-snld20`` would bypass them and is never passed). Unpacking with 7-Zip
therefore needs 7-Zip 25.01 or newer (:data:`SAFE_LINKS_VERSION`); the tree
check after unpacking stays as a second layer.

7-Zip never gets a path derived from the destination: unpacking runs in the
job's verified private ``tmp`` folder (pinned by descriptor) with the fixed
relative output folder ``tree`` (``-o`` would expand ``*`` in a path).
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterable
from typing import Any

from transmute_core.errors import (
    CapabilityError,
    ConfirmationRequiredError,
    ExternalToolError,
    IncorrectPasswordError,
    InvalidInputError,
    NotSupportedError,
    PasswordRequiredError,
    TransmuteError,
    UnsafeArchiveError,
    UsageError,
)
from transmute_core.runner import ProcessOutcome
from transmute_files import archives, signatures
from transmute_files.backend import Backend, Capability, ConversionRequest, Requirement
from transmute_files.backends import archive as bsdtar_backend
from transmute_files.capabilities import CapabilityCheck, CapabilityLevel, CapabilityProbe, RouteVerification, job_check
from transmute_files.execution import ExecutableBackend, ExecutionContext, InputInspection, JobCommand, run_tool
from transmute_files.formats import FileFormat
from transmute_files.secrets import ArchiveSecrets, Secret

ENCRYPTABLE = ("zip", "7z")
DECRYPTABLE = ("zip", "7z", "rar")
LEVEL_FLAGS = {"fast": "-mx=1", "balanced": "-mx=5", "maximum": "-mx=9"}
QUIET = ("-bso0", "-bsp0")
#: First 7-Zip with the rewritten extraction-link checks (CVE-2025-55188).
SAFE_LINKS_VERSION = (25, 1)
#: Oldest 7-Zip TRANSMUTE uses only to *create* archives (nothing unpacked).
CREATE_VERSION = (17, 0)
#: The only output folders 7-Zip is given: fixed, relative, no wildcards.
UNPACK_DIRS = ("output", "tree")
LIST_CAPTURE = 64 * 1024 * 1024
WRONG = ("wrong password", "cannot open encrypted archive")
NO_PASSWORD = ("break signaled", "enter password")


def type_flag(fmt_id: str, head: bytes = b"") -> str:
    """Forced 7-Zip archive type (no content sniffing)."""
    if fmt_id == "rar":
        return "-trar5" if head.startswith(b"Rar!\x1a\x07\x01\x00") else "-trar"
    return {"zip": "-tzip", "7z": "-t7z"}[fmt_id]


def create_argv(seven: str, fmt_id: str, level: str | None, encrypt_names: bool, output: str) -> tuple[str, ...]:
    """Pack the working directory's top-level items listed in ``../list``."""
    args = [seven, "a", type_flag(fmt_id), LEVEL_FLAGS[level or "balanced"]]
    if fmt_id == "zip":
        args.append("-mem=AES256")  # never ZipCrypto
    else:
        args += ["-m0=lzma2", "-mhe=on" if encrypt_names else "-mhe=off"]
    return (*args, "-p", "-spd", "-snl", *QUIET, output, "@../list")


def extract_argv(seven: str, fmt_id: str, head: bytes, fd: int | str, out_dir: str) -> tuple[str, ...]:
    """``out_dir`` is one of :data:`UNPACK_DIRS`, relative to the working
    directory: 7-Zip replaces ``*`` in ``-o`` with the archive name, so a path
    from the destination could redirect the output."""
    if out_dir not in UNPACK_DIRS:
        raise ValueError(f"7-Zip output folder must be one of {UNPACK_DIRS}")
    return (seven, "x", type_flag(fmt_id, head), *QUIET, f"-o{out_dir}", f"/dev/fd/{fd}")


def list_argv(seven: str, fmt_id: str, head: bytes, fd: int | str) -> tuple[str, ...]:
    return (seven, "l", "-slt", "-ba", type_flag(fmt_id, head), f"/dev/fd/{fd}")


def test_argv(seven: str, fmt_id: str, fd: int | str) -> tuple[str, ...]:
    """Decrypt and check every entry (CRC) without writing anything."""
    return (seven, "t", type_flag(fmt_id), *QUIET, f"/dev/fd/{fd}")


def version_of(info: str) -> tuple[int, int] | None:
    found = re.search(r"7-Zip (?:\[\d+\] )?(\d+)\.(\d+)", info)
    return (int(found.group(1)), int(found.group(2))) if found else None


def unpacks_with_7zip(op: str, source_encrypted: bool) -> bool:
    return op == "extract" or (op == "convert" and source_encrypted)


# --- listing ----------------------------------------------------------------------------

def parse_7z_listing(text: str) -> tuple[archives.Inventory, dict[str, Any]]:
    """``7z l -slt -ba`` blocks → inventory plus encryption facts
    (``encrypted``: any entry; ``method``; ``members``: per entry
    ``(name, kind, size, encrypted, method)``)."""
    inv = archives.Inventory()
    methods: set[str] = set()
    encrypted = False
    members: list[tuple[str, str, int, bool, str]] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        fields = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
        if "Path" not in fields:
            continue
        attrs = fields.get("Attributes", "")
        unix = attrs.split()[-1] if " " in attrs else ""
        kind = {"d": "dir", "-": "file", "l": "symlink", "p": "fifo", "c": "char", "b": "block",
                "s": "socket"}.get(unix[:1], "dir" if attrs.startswith("D") or fields.get("Folder") == "+" else "file")
        size = int(fields.get("Size") or 0) if (fields.get("Size") or "0").isdigit() else 0
        inv.entries.append(archives.Entry(kind, fields["Path"], size if kind == "file" else 0))
        if len(inv.entries) > archives.MAX_ENTRIES:
            raise InvalidInputError(f"the archive has more than {archives.MAX_ENTRIES:,} entries; TRANSMUTE's limit")
        members.append((fields["Path"], kind, size, fields.get("Encrypted") == "+", fields.get("Method", "")))
        if fields.get("Encrypted") == "+":
            encrypted = True
            methods.add(fields.get("Method", ""))
    return inv, {"encrypted": encrypted, "method": method_label(methods), "members": members}


def encryption_problems(fmt_id: str, members: Iterable[tuple[str, str, int, bool, str]]) -> list[str]:
    """Entries of a new archive that lack the requested AES-256 encryption.
    ZIP: every entry except folders (7-Zip encrypts empty files and links
    too). 7z: every entry with data (files and links; empty files and folders
    have no data stream to encrypt)."""
    problems: list[str] = []
    for name, kind, size, encrypted, method in members:
        if kind == "dir" or (fmt_id == "7z" and size == 0):
            continue
        if not encrypted:
            problems.append(f"{name!r} is not encrypted")
        elif not (("7zAES" in method) if fmt_id == "7z" else ("AES-256" in method)):
            problems.append(f"{name!r} uses {method or 'an unknown method'}, not AES-256")
        if len(problems) >= 5:
            break
    return problems


def method_label(methods: Iterable[str]) -> str | None:
    text = " ".join(methods)
    if "7zAES" in text:
        return "AES-256"
    if "AES-256" in text:
        return "AES-256"
    if "AES-192" in text or "AES-128" in text:
        return "AES (" + ("192" if "AES-192" in text else "128") + "-bit)"
    if "ZipCrypto" in text:
        return "ZipCrypto (legacy)"
    if "AES" in text:
        return "AES"
    return None if not text.strip() else "encrypted"


def classify_failure(outcome: ProcessOutcome, name: str, had_password: bool) -> TransmuteError:
    text = f"{outcome.stdout.tail}\n{outcome.stderr.tail}".lower()
    if any(w in text for w in WRONG) and had_password:
        return IncorrectPasswordError(f"the password does not open {name}", hint="check the password and try again")
    if any(w in text for w in NO_PASSWORD) or any(w in text for w in WRONG):
        return PasswordRequiredError(f"{name} is password-protected: a password is needed",
                                     hint="enter the archive's password")
    last = next((ln.strip() for ln in reversed(text.splitlines()) if ln.strip()), f"exit status {outcome.returncode}")
    return InvalidInputError(f"{name} is damaged or not readable by 7-Zip: {last[:160]}", details=outcome.summary())


def secrets_of(request: ConversionRequest) -> ArchiveSecrets:
    found = request.options.get("secrets")
    return found if isinstance(found, ArchiveSecrets) else ArchiveSecrets()


class SevenZipBackend(Backend, ExecutableBackend):
    id = "sevenzip"
    name = "7-Zip"
    requirements = (Requirement("7z", "encrypted ZIP/7z archives and password-protected extraction",
                                package_hint="7zip"),)
    can_plan = False
    execution_tools = ("7z", "bsdtar")

    def capabilities(self) -> Iterable[Capability]:
        return ()  # chosen by archive_jobs when encryption is involved

    def verify_route(self, source: FileFormat, target: FileFormat, probe: CapabilityProbe) -> RouteVerification:
        return self.verify_operation("convert", source, target, probe)

    def verify_operation(self, op: str, source: FileFormat | None, target: FileFormat | None, probe: CapabilityProbe,
                         *, encrypt: bool = True, source_encrypted: bool = True) -> RouteVerification:
        src_id, dst_id = (source.id if source else "files"), (target.id if target else "folder")
        checks: list[CapabilityCheck] = []
        seven, exe = probe.executable_check("7z")
        checks.append(exe)
        if seven is None:
            return RouteVerification(self.id, src_id, dst_id, tuple(checks))
        tools = [seven]
        try:
            info = probe.run(seven, ("i",))
        except CapabilityError as exc:
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "7z i", False, exc.message))
            return RouteVerification(self.id, src_id, dst_id, tuple(checks), tuple(tools))
        version = version_of(info)
        floor = SAFE_LINKS_VERSION if unpacks_with_7zip(op, source_encrypted) else CREATE_VERSION
        found = f"{version[0]}.{version[1]:02d}" if version else "unknown"
        need = f"{floor[0]}.{floor[1]:02d}"
        checks.append(CapabilityCheck(
            CapabilityLevel.EXECUTABLE, "7-Zip version", bool(version and version >= floor),
            found if version and version >= floor else
            f"{found}; {need} or newer is needed" + (" to unpack safely (symbolic-link checks, CVE-2025-55188)"
                                                     if floor == SAFE_LINKS_VERSION else "")))
        has_aes = "7zAES" in info
        checks.append(CapabilityCheck(CapabilityLevel.ENCODER, "AES", has_aes, "7zAES codec" if has_aes else "no AES codec"))
        if op in ("extract", "convert") and source is not None and source_encrypted:
            ok = source.id in DECRYPTABLE and re.search(rf"\b{'Rar' if source.id == 'rar' else source.id}\b", info, re.I)
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, f"read {source.id}", bool(ok),
                                          "7-Zip reads it" if ok else "not supported"))
        if op == "create":
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "inputs", True,
                                          "files and folders, copied into the private staging folder"))
        if op in ("create", "convert") and target is not None and encrypt:
            ok = target.id in ENCRYPTABLE
            checks.append(CapabilityCheck(CapabilityLevel.ENCODER, f"encrypt {target.id}", ok,
                                          "AES-256" if ok else "only ZIP and 7z can be encrypted"))
        if op == "convert" and (not source_encrypted or not encrypt):
            bsdtar, check = probe.executable_check("bsdtar")
            checks.append(CapabilityCheck(CapabilityLevel.DECODER, "bsdtar (unencrypted side)", check.ok, check.detail))
            if bsdtar is not None:
                tools.append(bsdtar)
        checks.append(CapabilityCheck(CapabilityLevel.POLICY, "password transport", True,
                                      "passwords only on stdin; never in arguments, environment or files"))
        return RouteVerification(self.id, src_id, dst_id, tuple(checks), tuple(tools))

    # -- job -----------------------------------------------------------------------------

    def _listing(self, ctx: ExecutionContext, fd: int, fmt_id: str, head: bytes, secret: Secret | None,
                 name: str, what: str) -> tuple[archives.Inventory, dict[str, Any]]:
        outcome = run_tool(ctx, list_argv(ctx.tools["7z"].path, fmt_id, head, fd), what, pass_fds=(fd,),
                           max_capture_bytes=LIST_CAPTURE, stdin_data=secret.stdin_line() if secret else None)
        if outcome.returncode != 0 or outcome.stdout.truncated:
            raise classify_failure(outcome, name, secret is not None)
        return parse_7z_listing(outcome.stdout.tail)

    def inspect_input(self, request: ConversionRequest, ctx: ExecutionContext, probe: CapabilityProbe) -> InputInspection:
        op = request.options.get("operation")
        secrets = secrets_of(request)
        level = archives.validate_level(request.options, request.target_format.id)
        tmp_tree = os.path.join(ctx.tmp_path, "tree")
        info: dict[str, Any] = {"operation": op, "level": level}
        name = request.source.name
        encrypt = op == "create" or (op == "convert" and secrets.new_password is not None)
        if encrypt:
            if request.target_format.id not in ENCRYPTABLE:
                raise UsageError(f"{request.target_format.name} cannot be encrypted", hint="choose ZIP or 7z")
            if secrets.new_password is None:
                raise UsageError("a password for the new archive is needed")
        info["encrypt"] = encrypt

        if op == "create":
            os.mkdir(tmp_tree, 0o700)
            manifest = archives.materialize(ctx.sources, tmp_tree)
            _write_list(ctx.tmp_path, [n for n, _ in _top(manifest.entries)])
            bsdtar_backend._check_space(ctx, 2 * sum(e.size for e in manifest.entries))
            info.update(expected=manifest.entries, skipped=manifest.skipped, renamed=manifest.renamed)
            return InputInspection((job_check(CapabilityLevel.INPUT, "inputs", True, f"{len(manifest.entries)} entries"),),
                                   info=info)

        fmt_id = request.source_format.id
        head = os.pread(ctx.input_fd, signatures.HEAD_BYTES, 0)
        ok = signatures.matches(request.source_format.extension, head)
        checks = (job_check(CapabilityLevel.INPUT, "signature", ok,
                            "content matches extension" if ok else f"content does not look like .{fmt_id}"),)
        if not ok:
            return InputInspection(checks, info=info)
        source_encrypted = bool(request.options.get("source_encrypted", True))
        secret = secrets.for_input(str(request.source)) or secrets.for_input(request.options.get("input_as_given", ""))
        info["secret"] = secret
        if source_encrypted:
            if secret is None:
                raise PasswordRequiredError(f"{name} is password-protected: a password is needed",
                                            hint="enter the archive's password")
            inv, enc = self._listing(ctx, ctx.input_fd, fmt_id, head, secret, name, "archive listing")
        else:
            outcome, inv_b = bsdtar_backend.list_archive(ctx, ctx.input_fd, "archive listing")
            if inv_b is None:
                raise InvalidInputError(f"{name} is damaged or not a readable archive", details=outcome.summary())
            inv, enc = inv_b, {"encrypted": False, "method": None}
        problems = archives.safety_problems(inv)
        if problems:
            raise UnsafeArchiveError(f"{name} is not unpacked or converted: {problems[0]}", details={"problems": problems})
        info.update(inventory=inv, source_encryption=enc, head=head)
        repeated = archives.repeated_paths(inv)
        if op == "convert":
            # Before anything is decrypted or unpacked: the folder this route
            # goes through keeps one file per name, and the target must be able
            # to store every entry.
            bsdtar_backend.reject_unrepresentable(inv, request.target_format, name)
            if repeated:
                raise NotSupportedError(
                    f"{name} stores {len(repeated)} name(s) more than once (for example {repeated[0]!r}, such as "
                    f"revisions appended to a TAR); this conversion unpacks into a folder, which would keep only "
                    f"the last version, so it is refused",
                    hint=("convert it to a TAR format without encryption, which keeps every entry"
                          if not source_encrypted else "extract it to keep the last version of each name"),
                    details={"repeated": repeated[:20]})
        elif repeated:
            info["repeated"] = repeated
        if op == "convert" and source_encrypted and not encrypt and not secrets.allow_unencrypted:
            raise ConfirmationRequiredError(
                f"{name} is password-protected; converting it to {request.target_format.name} without a password "
                f"would leave its contents unprotected",
                hint="encrypt the new archive, or confirm that it may be unencrypted (--allow-unencrypted)")
        bsdtar_backend._check_space(ctx, inv.total_size * (2 if op == "convert" else 1))

        if op == "extract":
            os.mkdir(os.path.join(os.path.dirname(ctx.tmp_path), "out", "output"))
            top = inv.top_level()
            if len(top) == 1 and top[0][1] in ("dir", "file"):
                item, kind = top[0]
                pub_stem, pub_ext = (item, "") if kind == "dir" else archives.split_name(item)
                info["extracted"] = (f"output/{item}", pub_stem, pub_ext)
            else:
                info["extracted"] = ("output", archives.archive_stem(request.source), "")
            return InputInspection(checks, info=info)

        # convert: unpack into the private tree first (same deadline and cancel
        # token). The tools run in the verified tmp folder, pinned by
        # descriptor, and get only the fixed relative name "tree".
        tmp_fd = open_private_dir(ctx.tmp_path)
        try:
            os.mkdir("tree", 0o700, dir_fd=tmp_fd)
            cwd = f"/proc/self/fd/{tmp_fd}"
            if source_encrypted:
                outcome = run_tool(ctx, extract_argv(ctx.tools["7z"].path, fmt_id, head, ctx.input_fd, "tree"),
                                   "unpacking", pass_fds=(ctx.input_fd, tmp_fd), cwd=cwd,
                                   stdin_data=secret.stdin_line() if secret else None)
            else:
                outcome = run_tool(ctx, (ctx.tools["bsdtar"].path, "--passphrase", archives.NO_PASSPHRASE, "-x",
                                         "--no-same-owner", "--no-same-permissions", "--no-xattrs", "--no-acls",
                                         "--no-fflags", "-f", f"/dev/fd/{ctx.input_fd}", "-C", "tree"),
                                   "unpacking", pass_fds=(ctx.input_fd, tmp_fd), cwd=cwd)
            if outcome.returncode != 0:
                raise classify_failure(outcome, name, secret is not None)
            tree_fd = os.open("tree", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=tmp_fd)
            try:
                problems = archives.iter_tree_problems(tree_fd)
                tops = sorted(os.listdir(tree_fd))
            finally:
                os.close(tree_fd)
        finally:
            os.close(tmp_fd)
        if problems:
            raise UnsafeArchiveError(f"{name} is not converted: {problems[0]}", details={"problems": problems})
        if encrypt:
            _write_list(ctx.tmp_path, tops)
        else:
            manifest = archives.build_manifest([os.path.join(tmp_tree, t) for t in tops])
            with open(os.path.join(ctx.tmp_path, "manifest.mtree"), "x", encoding="utf-8") as fh:
                fh.write(manifest.text)
        return InputInspection(checks, info=info)

    def build_command(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection) -> JobCommand:
        op, info = inspection.info["operation"], inspection.info
        secrets = secrets_of(request)
        name = request.source.name
        warnings: list[dict[str, Any]] = []
        if info.get("skipped"):
            n = len(info["skipped"])
            warnings.append({"code": "special_files_skipped", "count": n,
                             "message": f"{n} special file{'s' if n != 1 else ''} (FIFO, socket, device) not archived"})
        for old, new in info.get("renamed", []):
            warnings.append({"code": "duplicate_name_renamed",
                             "message": f"two inputs are named {old!r}; one is stored as {new!r}"})
        warnings.extend(bsdtar_backend.repeated_warning(info.get("repeated", ())))
        if op == "extract":
            secret: Secret | None = info.get("secret")
            argv = extract_argv(ctx.tools["7z"].path, request.source_format.id, info["head"], ctx.input_fd, "output")
            return JobCommand(argv, "extract (password-protected)", warnings=tuple(warnings),
                              stdin_data=secret.stdin_line() if secret else None,
                              diagnose=lambda o: None if o.returncode == 0 else classify_failure(o, name, True))
        dst = request.target_format.id
        if info["encrypt"]:
            if dst == "zip":
                warnings.append({"code": "zip_names_visible",
                                 "message": "ZIP encrypts the contents, not the file names; use 7z to hide names"})
            elif not secrets.encrypt_names:
                warnings.append({"code": "names_visible", "message": "file names are not encrypted (7z header "
                                                                     "encryption was turned off)"})
            argv = create_argv(ctx.tools["7z"].path, dst, info.get("level"), secrets.encrypt_names,
                               f"../../out/{ctx.output_name}")
            assert secrets.new_password is not None
            return JobCommand(argv, f"{op} encrypted {request.target_format.name}", warnings=tuple(warnings),
                              stdin_data=secrets.new_password.stdin_line(), cwd="../tmp/tree",
                              diagnose=lambda o: None if o.returncode == 0 else ExternalToolError(
                                  "7-Zip could not write the encrypted archive", details=o.summary()))
        argv = bsdtar_backend.command_argv(ctx.tools["bsdtar"].path, "create", "file", dst, "", ctx.output_name,
                                           info.get("level"))
        warnings.append({"code": "output_unencrypted",
                         "message": "the new archive is not password-protected (confirmed)"})
        return JobCommand(argv, f"convert to {request.target_format.name} (unencrypted)", warnings=tuple(warnings),
                          diagnose=lambda o: bsdtar_backend.diagnose(o, name))

    def extracted_output(self, request: ConversionRequest, ctx: ExecutionContext,
                         inspection: InputInspection) -> tuple[str, str, str]:
        return inspection.info["extracted"]

    def validate_output(self, request: ConversionRequest, ctx: ExecutionContext, inspection: InputInspection,
                        output_fd: int) -> tuple[CapabilityCheck, ...]:
        op, info = inspection.info["operation"], inspection.info
        if op == "extract":
            return (bsdtar_backend.extraction_check(info["inventory"], output_fd),)
        expected = info["expected"] if op == "create" else _relative(info["inventory"].entries)
        if not info["encrypt"]:
            outcome, produced = bsdtar_backend.list_archive(ctx, output_fd, "output listing")
            problems = ["cannot list the output"] if produced is None else bsdtar_backend.compare(expected, produced)
            return (job_check(CapabilityLevel.ENCODER, "output archive", not problems, "; ".join(problems) or "complete"),)
        secrets = secrets_of(request)
        dst = request.target_format.id
        produced, enc = self._listing(ctx, output_fd, dst, b"", secrets.new_password, "the new archive",
                                      "output listing")
        problems = bsdtar_backend.compare(expected, produced)
        files = [e for e in produced.entries if e.kind == "file"]
        # Every entry with data must carry the requested AES-256 encryption
        # (not just "something in the archive is encrypted").
        problems += encryption_problems(dst, enc["members"])
        if dst == "7z" and secrets.encrypt_names:
            plain = run_tool(ctx, list_argv(ctx.tools["7z"].path, dst, b"", output_fd), "header check",
                             pass_fds=(output_fd,), max_capture_bytes=64 * 1024)
            if plain.returncode == 0:
                problems.append("file names are readable without the password")
        if not problems:
            # The new password must actually decrypt every entry (7-Zip's own
            # test: decrypts and checks CRCs, writes nothing).
            tested = run_tool(ctx, test_argv(ctx.tools["7z"].path, dst, output_fd), "decryption test",
                              pass_fds=(output_fd,), max_capture_bytes=64 * 1024,
                              stdin_data=secrets.new_password.stdin_line() if secrets.new_password else None)
            if tested.returncode != 0:
                problems.append("the new archive does not test correctly with its password")
        return (job_check(CapabilityLevel.ENCODER, "encrypted output", not problems,
                          "; ".join(problems) if problems else f"{len(files)} files, {enc['method'] or 'encrypted'}"),)


def open_private_dir(path: str) -> int:
    """Open the job's ``tmp`` folder without following links and confirm it
    is the private folder the staging area made (a directory owned by this
    user, not accessible to others)."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    st = os.fstat(fd)
    if st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) & 0o077:
        os.close(fd)
        raise UnsafeArchiveError("the private staging folder is not private; nothing was unpacked")
    return fd


def _top(entries: Iterable[archives.Entry]) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for e in entries:
        head = archives._norm(e.name).split("/")[0]
        if head:
            seen.setdefault(head, e.kind)
    return list(seen.items())


def _write_list(tmp: str, names: list[str]) -> None:
    for n in names:
        if "\n" in n or "\r" in n:
            raise UsageError(f"a name contains a line break, which 7-Zip's list file cannot hold: {n!r}")
    with open(os.path.join(tmp, "list"), "x", encoding="utf-8") as fh:
        fh.write("".join(f"{n}\n" for n in names))


def _relative(entries: Iterable[archives.Entry]) -> list[archives.Entry]:
    return [archives.Entry(e.kind, archives._norm(e.name), e.size, e.link) for e in entries if archives._norm(e.name)]
