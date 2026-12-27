"""Document helpers shared by the document backends and ``info``.

Pure Python, read-only, bounded: they look at an already-open descriptor and
never write, follow links or fetch anything.

* :func:`check_input` — job-time sanity check of a document before a tool
  sees it: package structure for DOCX/ODT/EPUB, password protection.
* :func:`validate_output` — checks that a produced document is usable, not
  merely present (package members, PDF trailer, UTF-8 text...).
* :func:`linked_images` — images a Markdown/HTML file references by path or
  URL. Conversions read only the one input file, so these are reported.
* :func:`word_count` — counted from the document's own text, only where
  that is cheap and reliable (text formats and the XML of DOCX/ODT/EPUB).
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from collections.abc import Iterable
from typing import Any

from transmute_core.errors import EncryptedDocumentError, InvalidInputError

#: Largest document text read into memory for counting/scanning (bytes).
MAX_TEXT_BYTES = 32 * 1024 * 1024
#: Largest single package member decompressed for counting (bytes).
MAX_MEMBER_BYTES = 64 * 1024 * 1024

TEXT_FORMATS = frozenset({"txt", "markdown", "html"})
PACKAGE_FORMATS = frozenset({"docx", "odt", "epub"})

#: Members a usable package must contain.
REQUIRED_MEMBERS = {
    "docx": ("[Content_Types].xml", "word/document.xml"),
    "odt": ("mimetype", "content.xml"),
    "epub": ("mimetype", "META-INF/container.xml"),
}

#: What a target keeps and loses, shown once per conversion.
FIDELITY_WARNINGS: dict[str, str] = {
    "txt": "plain text keeps only the words: formatting, tables, images and page layout are dropped",
    "markdown": "Markdown keeps headings, lists, emphasis, links, simple tables and images; fonts, colours "
                "and page layout are dropped",
    "html": "HTML keeps the content and basic formatting; page layout (page size, headers, footers) is dropped",
    "epub": "EPUB reflows the text: page layout, headers and footers are dropped",
}


def conversion_kind(source_id: str, target_id: str) -> str:
    """``text_extraction`` (PDF → text), ``pdf_export`` (anything → PDF) or
    ``document_conversion`` (editable content and structure)."""
    if source_id == "pdf":
        return "text_extraction"
    if target_id == "pdf":
        return "pdf_export"
    return "document_conversion"


def _read_all(fd: int, limit: int) -> bytes | None:
    """The whole file if it is at most ``limit`` bytes, else ``None``."""
    size = os.fstat(fd).st_size
    if size > limit:
        return None
    chunks, offset = [], 0
    while offset < size:
        chunk = os.pread(fd, min(1 << 20, size - offset), offset)
        if not chunk:
            break
        chunks.append(chunk)
        offset += len(chunk)
    return b"".join(chunks)


class _FdReader(io.RawIOBase):
    """A seekable read-only view of a descriptor for :mod:`zipfile`, using
    ``pread`` so the descriptor's own offset is never moved."""

    def __init__(self, fd: int) -> None:
        self.fd, self.pos, self.size = fd, 0, os.fstat(fd).st_size

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = {0: offset, 1: self.pos + offset, 2: self.size + offset}[whence]
        return self.pos

    def tell(self) -> int:
        return self.pos

    def readinto(self, b: Any) -> int:
        data = os.pread(self.fd, len(b), self.pos)
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def open_package(fd: int) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BufferedReader(_FdReader(fd)))


def _package_problems(fmt_id: str, fd: int) -> list[str]:
    try:
        with open_package(fd) as zf:
            names = set(zf.namelist())
            missing = [m for m in REQUIRED_MEMBERS[fmt_id] if m not in names]
            if missing:
                return [f"missing {', '.join(missing)}"]
            if fmt_id in ("odt", "epub"):
                expected = b"application/vnd.oasis.opendocument.text" if fmt_id == "odt" else b"application/epub+zip"
                if zf.read("mimetype").strip() != expected:
                    return ["wrong mimetype"]
            bad = zf.testzip()
            if bad is not None:
                return [f"damaged member {bad}"]
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, KeyError, ValueError) as exc:
        return [f"not a readable ZIP package ({exc})"[:200]]
    return []


def _odf_encrypted(fd: int) -> bool:
    try:
        with open_package(fd) as zf:
            manifest = zf.read("META-INF/manifest.xml") if "META-INF/manifest.xml" in zf.namelist() else b""
    except (zipfile.BadZipFile, OSError, EOFError, KeyError, ValueError):
        return False
    return b"encryption-data" in manifest


def check_input(fmt_id: str, fd: int, name: str) -> None:
    """Raise a clear error for password-protected or structurally damaged
    inputs before a tool parses them. Only cheap structural checks."""
    head = os.pread(fd, 8, 0)
    if fmt_id == "docx" and head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        # Password-protected Word files are OLE containers holding an
        # encrypted package, not ZIP files.
        raise EncryptedDocumentError(f"{name} is password-protected (or not really a .docx file)",
                                     hint="open it in your word processor, remove the password and save a copy")
    if fmt_id in PACKAGE_FORMATS:
        if fmt_id == "odt" and _odf_encrypted(fd):
            raise EncryptedDocumentError(f"{name} is password-protected",
                                         hint="open it in your word processor, remove the password and save a copy")
        problems = _package_problems(fmt_id, fd)
        if problems:
            raise InvalidInputError(f"{name} is damaged or not a valid {fmt_id.upper()} file: {problems[0]}")


def validate_output(target_id: str, fd: int) -> list[str]:
    """Problems that make a produced document unusable (empty list: usable).
    PDFs are checked structurally here; backends additionally ask ``pdfinfo``."""
    if target_id in PACKAGE_FORMATS:
        return _package_problems(target_id, fd)
    size = os.fstat(fd).st_size
    if target_id == "pdf":
        tail = os.pread(fd, 2048, max(0, size - 2048))
        return [] if b"%%EOF" in tail else ["PDF has no end-of-file marker (truncated?)"]
    if target_id == "rtf":
        tail = os.pread(fd, 64, max(0, size - 64)).rstrip(b"\r\n\x00 ")
        return [] if tail.endswith(b"}") else ["RTF is not closed (truncated?)"]
    if target_id == "doc":
        return []  # signature (OLE container) already checked; LibreOffice wrote it
    if target_id in TEXT_FORMATS:
        data = _read_all(fd, MAX_TEXT_BYTES)
        if data is None:
            return []  # too large to re-read; the signature check passed
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            return [f"output is not valid UTF-8 (byte {exc.start})"]
        if target_id == "html" and "<body" not in text.lower() and "<html" not in text.lower():
            return ["HTML output has no document body"]
        return []
    return [f"no validator for {target_id}"]


def read_text(fd: int) -> str | None:
    """A text file's content (UTF-8, else Latin-1), or ``None`` if too large."""
    data = _read_all(fd, MAX_TEXT_BYTES)
    if data is None:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)")
_HTML_IMAGE = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)


def linked_images(fmt_id: str, fd: int) -> int:
    """How many images a Markdown or HTML file references by path or URL
    (embedded ``data:`` images excluded). They are not part of the input and
    are not read or fetched."""
    if fmt_id not in ("markdown", "html"):
        return 0
    text = read_text(fd)
    if text is None:
        return 0
    patterns: Iterable[re.Pattern[str]] = (_HTML_IMAGE,) if fmt_id == "html" else (_MD_IMAGE, _HTML_IMAGE)
    refs = [m for p in patterns for m in p.findall(text)]
    return sum(1 for r in refs if not r.lower().startswith("data:"))


_WORD = re.compile(r"\w+(?:[-'’]\w+)*")
_TAG = re.compile(r"<[^>]*>")


def _count_words(text: str) -> int:
    return len(_WORD.findall(text))


def _xml_text(data: bytes) -> str:
    # Tags become spaces so adjacent paragraphs don't merge; entities are rare
    # in body text and don't change word counts meaningfully.
    return _TAG.sub(" ", data.decode("utf-8", "replace"))


def word_count(fmt_id: str, fd: int) -> int | None:
    """Words in the document's own text, or ``None`` when not reliably
    obtainable cheaply (PDF, DOC, RTF, oversized files)."""
    try:
        if fmt_id in ("txt", "markdown"):
            text = read_text(fd)
            if text is None:
                return None
            if fmt_id == "markdown":
                # Link/image targets (URLs, data: images) and table rules are not words.
                text = re.sub(r"\]\([^)]*\)", "]", text)
                text = re.sub(r"(?m)^\s*\|?[\s:|-]+\|?\s*$", " ", text)
            return _count_words(text)
        if fmt_id == "html":
            text = read_text(fd)
            if text is None:
                return None
            text = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", text)
            return _count_words(_TAG.sub(" ", text))
        if fmt_id in PACKAGE_FORMATS:
            with open_package(fd) as zf:
                if fmt_id == "docx":
                    members = ["word/document.xml"]
                elif fmt_id == "odt":
                    members = ["content.xml"]
                else:
                    members = [n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm"))]
                total = 0
                for member in members:
                    if zf.getinfo(member).file_size > MAX_MEMBER_BYTES:
                        return None
                    data = zf.read(member)
                    if fmt_id == "docx":
                        # Only run text (<w:t>), not field codes or style names.
                        # Word splits words across runs, so runs are joined
                        # as-is within a paragraph and paragraphs by a space.
                        paragraphs = (b"".join(re.findall(rb"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", p))
                                      for p in data.split(b"</w:p>"))
                        total += _count_words(b" ".join(paragraphs).decode("utf-8", "replace"))
                    else:
                        # Not body text: styles, scripts, image titles/descriptions.
                        # (EPUB: the <nav> table of contents repeats the headings.)
                        body = re.sub(rb"(?is)<(head|style|script|nav|svg:title|svg:desc)\b.*?</\1>", b" ", data)
                        total += _count_words(_xml_text(body))
                return total
    except (zipfile.BadZipFile, OSError, EOFError, KeyError, ValueError):
        return None
    return None


def document_facts(path: Any, probe: Any, *, timeout: float = 20.0) -> dict[str, Any]:
    """Read-only facts for the ``info`` command: ``pages`` (PDF, via
    ``pdfinfo`` when installed) and ``words`` (text formats, DOCX, ODT, EPUB).
    A fact that cannot be obtained reliably is ``None``, never estimated."""
    from transmute_core.errors import CapabilityError
    from transmute_core.paths import resolve_input_file
    from transmute_core.publish import open_verified_input, snapshot_file
    from transmute_core.runner import ProcessSpec, controlled_env, run_process
    from transmute_files import signatures
    from transmute_files.formats import detect_format

    src = resolve_input_file(path)
    fmt = detect_format(src)
    ext = src.suffix.lower().lstrip(".")
    facts: dict[str, Any] = {"pages": None, "words": None, "encrypted": False}
    fd = open_verified_input(src, snapshot_file(src))
    try:
        if not signatures.matches(ext, os.pread(fd, signatures.HEAD_BYTES, 0)):
            if not (fmt.id == "docx" and os.pread(fd, 4, 0) == b"\xd0\xcf\x11\xe0"):
                raise InvalidInputError(f"content does not look like .{ext}")
        try:
            check_input(fmt.id, fd, src.name)
        except EncryptedDocumentError:
            facts["encrypted"] = True
            return facts
        if fmt.id == "pdf":
            try:
                tool = probe.resolve_tool("pdfinfo")
            except CapabilityError:
                return facts
            outcome = run_process(ProcessSpec(
                argv=(tool.path, f"/dev/fd/{fd}"), env=controlled_env(), pass_fds=(fd,), timeout=timeout,
                max_capture_bytes=64 * 1024, expected_executable=tool.launch_identity))
            if outcome.returncode != 0 and "Incorrect password" in outcome.stderr.tail:
                facts["encrypted"] = True
            match = re.search(r"^Pages:\s+(\d+)", outcome.stdout.tail, re.MULTILINE)
            if outcome.returncode == 0 and match:
                facts["pages"] = int(match.group(1))
                facts["encrypted"] = bool(re.search(r"^Encrypted:\s+yes", outcome.stdout.tail, re.MULTILINE))
            elif not facts["encrypted"]:
                raise InvalidInputError(f"{src.name} is damaged or not a readable PDF")
        else:
            facts["words"] = word_count(fmt.id, fd)
    finally:
        os.close(fd)
    return facts
