"""Content signatures ("magic bytes") for the supported formats.

Used twice per job:

* **before** running a tool, to confirm the input's content matches the format
  its extension claims (a fail-closed sanity check; the forced coder/demuxer
  is the real control), and
* **after**, to confirm the artifact the tool produced is the requested format.

A signature match is a weak structural check, not validation of the whole
file. Formats whose signature is ambiguous are documented inline.
"""

from __future__ import annotations

HEAD_BYTES = 512  # tar's ustar magic is at offset 257

_ISO_BMFF_ATOMS = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")


def _ftyp_brand(head: bytes) -> bytes | None:
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return head[8:12]
    return None


def _is_png(h: bytes) -> bool:
    return h.startswith(b"\x89PNG\r\n\x1a\n")


def _is_jpeg(h: bytes) -> bool:
    return h.startswith(b"\xff\xd8\xff")


def _is_gif(h: bytes) -> bool:
    return h.startswith((b"GIF87a", b"GIF89a"))


def _is_webp(h: bytes) -> bool:
    return h[:4] == b"RIFF" and h[8:12] == b"WEBP"


def _is_tiff(h: bytes) -> bool:
    return h.startswith((b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"))  # classic + BigTIFF


def _is_avif(h: bytes) -> bool:
    return _ftyp_brand(h) in {b"avif", b"avis"}


def _is_heic(h: bytes) -> bool:
    return _ftyp_brand(h) in {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}


def _is_iso_bmff(h: bytes) -> bool:
    # MP4/M4V/M4A/MOV: an ISO base media box type at offset 4. Older QuickTime
    # files may start with moov/mdat/wide/free instead of ftyp.
    return len(h) >= 8 and h[4:8] in _ISO_BMFF_ATOMS


def _is_ebml(h: bytes) -> bool:  # Matroska and WebM share the EBML header
    return h.startswith(b"\x1a\x45\xdf\xa3")


def _is_mp3(h: bytes) -> bool:
    # ID3v2 tag, or an MPEG audio frame sync (11 set bits; layer bits != 00).
    return h.startswith(b"ID3") or (len(h) >= 2 and h[0] == 0xFF and (h[1] & 0xE0) == 0xE0 and (h[1] & 0x06) != 0)


def _is_adts(h: bytes) -> bool:
    return len(h) >= 2 and h[0] == 0xFF and (h[1] & 0xF6) == 0xF0


def _is_wav(h: bytes) -> bool:
    return h[:4] == b"RIFF" and h[8:12] == b"WAVE"


def _is_flac(h: bytes) -> bool:
    return h.startswith(b"fLaC")


def _is_ogg(h: bytes) -> bool:
    return h.startswith(b"OggS")


def _is_bmp(h: bytes) -> bool:
    return h[:2] == b"BM"


def _is_ico(h: bytes) -> bool:
    return h[:4] == b"\x00\x00\x01\x00"


def _is_opus(h: bytes) -> bool:
    # An Ogg page whose first packet is the Opus identification header.
    return h[:4] == b"OggS" and h[28:36] == b"OpusHead"


def _is_aiff(h: bytes) -> bool:
    return h[:4] == b"FORM" and h[8:12] in (b"AIFF", b"AIFC")


def _is_avi(h: bytes) -> bool:
    return h[:4] == b"RIFF" and h[8:12] == b"AVI "


def _is_mpeg_ps(h: bytes) -> bool:
    # MPEG program stream pack header, or an elementary video sequence header.
    return h[:4] in (b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3")


def _is_pdf(h: bytes) -> bool:
    return h.startswith(b"%PDF-")


def _is_zip(h: bytes) -> bool:
    return h.startswith(b"PK\x03\x04")


def _zip_mimetype(h: bytes, mimetype: bytes) -> bool:
    # ODF and EPUB store an uncompressed "mimetype" member first, so its
    # content follows the 30-byte local header and the 8-byte name.
    return _is_zip(h) and h[26:28] == b"\x08\x00" and h[30:38] == b"mimetype" and h[38:38 + len(mimetype)] == mimetype


def _is_odt(h: bytes) -> bool:
    return _zip_mimetype(h, b"application/vnd.oasis.opendocument.text")


def _is_epub(h: bytes) -> bool:
    return _zip_mimetype(h, b"application/epub+zip")


def _is_cfb(h: bytes) -> bool:
    # OLE2 compound file: legacy .doc (and password-protected OOXML files).
    return h.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")


def _is_rtf(h: bytes) -> bool:
    return h.startswith(b"{\\rtf")


def _is_text(h: bytes) -> bool:
    # Plain text, Markdown and HTML have no magic number: accept a sample with
    # no control characters other than tab, newline, form feed and carriage
    # return (so binary files are refused; UTF-8 and legacy 8-bit text pass).
    return bool(h) and not any(b < 0x20 and b not in (9, 10, 12, 13) for b in h)


def _is_zip_archive(h: bytes) -> bool:
    return h.startswith((b"PK\x03\x04", b"PK\x05\x06"))  # entries, or an empty ZIP


def _is_7z(h: bytes) -> bool:
    return h.startswith(b"7z\xbc\xaf\x27\x1c")


def _is_tar(h: bytes) -> bool:
    return len(h) >= 262 and h[257:262] == b"ustar"  # POSIX ustar/pax and GNU tar


def _is_rar(h: bytes) -> bool:
    return h.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00"))  # RAR 4 and RAR 5


def _is_gzip(h: bytes) -> bool:
    return h.startswith(b"\x1f\x8b")


def _is_bzip2(h: bytes) -> bool:
    return h.startswith(b"BZh")


def _is_xz(h: bytes) -> bool:
    return h.startswith(b"\xfd7zXZ\x00")


def _is_zstd(h: bytes) -> bool:
    return h.startswith(b"\x28\xb5\x2f\xfd")


# Keyed by file extension (not format id) because ".m4a" (MP4) and ".aac"
# (raw ADTS) share the "aac" format id but have different signatures.
_BY_EXTENSION = {
    "png": _is_png,
    "jpg": _is_jpeg, "jpeg": _is_jpeg,
    "gif": _is_gif,
    "webp": _is_webp,
    "tif": _is_tiff, "tiff": _is_tiff,
    "avif": _is_avif,
    "heic": _is_heic, "heif": _is_heic,
    "mp4": _is_iso_bmff, "m4v": _is_iso_bmff, "mov": _is_iso_bmff, "m4a": _is_iso_bmff,
    "mkv": _is_ebml, "webm": _is_ebml,
    "mp3": _is_mp3,
    "aac": _is_adts,
    "wav": _is_wav,
    "flac": _is_flac,
    "ogg": _is_ogg, "oga": _is_ogg,
    "opus": _is_opus,
    "aiff": _is_aiff, "aif": _is_aiff,
    "bmp": _is_bmp,
    "ico": _is_ico,
    "avi": _is_avi,
    "mpg": _is_mpeg_ps, "mpeg": _is_mpeg_ps,
    "pdf": _is_pdf,
    "docx": _is_zip,  # OOXML has no fixed first member; the backend checks the package
    "odt": _is_odt,
    "epub": _is_epub,
    "doc": _is_cfb,
    "rtf": _is_rtf,
    "txt": _is_text, "md": _is_text, "markdown": _is_text, "html": _is_text, "htm": _is_text,
    "zip": _is_zip_archive, "7z": _is_7z, "tar": _is_tar, "rar": _is_rar,
    "tar.gz": _is_gzip, "tgz": _is_gzip, "tar.bz2": _is_bzip2, "tbz2": _is_bzip2, "tbz": _is_bzip2,
    "tar.xz": _is_xz, "txz": _is_xz, "tar.zst": _is_zstd, "tzst": _is_zstd,
    "gz": _is_gzip, "bz2": _is_bzip2, "xz": _is_xz, "zst": _is_zstd,
}


def has_signature_check(extension: str) -> bool:
    return extension.lower().lstrip(".") in _BY_EXTENSION


def matches(extension: str, head: bytes) -> bool:
    """True if ``head`` (the first bytes of a file) fits ``extension``'s format.
    Unknown extensions return False (fail closed)."""
    check = _BY_EXTENSION.get(extension.lower().lstrip("."))
    return bool(check and check(head))
