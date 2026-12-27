"""Known file formats.

Formats are identified by a short id (``png``, ``mp4``, ``docx``). Detection
in Milestone 0 is by file extension only; content sniffing (magic bytes) is
planned so that a mislabelled file is caught before a tool sees it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from transmute_core.errors import InvalidInputError


class MediaKind(str, Enum):
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    DOCUMENT = "document"
    ARCHIVE = "archive"


@dataclass(frozen=True)
class FileFormat:
    id: str
    name: str
    kind: MediaKind
    extensions: tuple[str, ...]
    mime: str
    #: False for output-only formats that share an extension with another
    #: format (ALAC is written as .m4a, which detects as AAC/MP4 audio).
    detectable: bool = True

    @property
    def extension(self) -> str:
        """Preferred extension for outputs."""
        return self.extensions[0]


FORMATS: tuple[FileFormat, ...] = (
    # Images
    FileFormat("png", "PNG", MediaKind.IMAGE, ("png",), "image/png"),
    FileFormat("jpeg", "JPEG", MediaKind.IMAGE, ("jpg", "jpeg"), "image/jpeg"),
    FileFormat("webp", "WebP", MediaKind.IMAGE, ("webp",), "image/webp"),
    FileFormat("avif", "AVIF", MediaKind.IMAGE, ("avif",), "image/avif"),
    FileFormat("tiff", "TIFF", MediaKind.IMAGE, ("tiff", "tif"), "image/tiff"),
    FileFormat("heic", "HEIC/HEIF", MediaKind.IMAGE, ("heic", "heif"), "image/heic"),
    FileFormat("gif", "GIF", MediaKind.IMAGE, ("gif",), "image/gif"),
    FileFormat("bmp", "BMP", MediaKind.IMAGE, ("bmp",), "image/bmp"),
    FileFormat("ico", "ICO", MediaKind.IMAGE, ("ico",), "image/vnd.microsoft.icon"),
    # Video
    FileFormat("mp4", "MPEG-4", MediaKind.VIDEO, ("mp4", "m4v"), "video/mp4"),
    FileFormat("mkv", "Matroska", MediaKind.VIDEO, ("mkv",), "video/x-matroska"),
    FileFormat("mov", "QuickTime", MediaKind.VIDEO, ("mov",), "video/quicktime"),
    FileFormat("webm", "WebM", MediaKind.VIDEO, ("webm",), "video/webm"),
    FileFormat("avi", "AVI", MediaKind.VIDEO, ("avi",), "video/x-msvideo"),
    FileFormat("mpeg", "MPEG", MediaKind.VIDEO, ("mpg", "mpeg"), "video/mpeg"),
    # Audio
    FileFormat("mp3", "MP3", MediaKind.AUDIO, ("mp3",), "audio/mpeg"),
    FileFormat("wav", "WAV", MediaKind.AUDIO, ("wav",), "audio/wav"),
    FileFormat("flac", "FLAC", MediaKind.AUDIO, ("flac",), "audio/flac"),
    FileFormat("ogg", "Ogg Vorbis", MediaKind.AUDIO, ("ogg", "oga"), "audio/ogg"),
    FileFormat("aac", "AAC", MediaKind.AUDIO, ("m4a", "aac"), "audio/aac"),
    FileFormat("opus", "Opus", MediaKind.AUDIO, ("opus",), "audio/opus"),
    FileFormat("aiff", "AIFF", MediaKind.AUDIO, ("aiff", "aif"), "audio/aiff"),
    FileFormat("alac", "ALAC", MediaKind.AUDIO, ("m4a",), "audio/mp4", detectable=False),
    # Documents
    FileFormat("pdf", "PDF", MediaKind.DOCUMENT, ("pdf",), "application/pdf"),
    FileFormat("docx", "Word (DOCX)", MediaKind.DOCUMENT, ("docx",),
               "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    FileFormat("odt", "OpenDocument Text", MediaKind.DOCUMENT, ("odt",), "application/vnd.oasis.opendocument.text"),
    FileFormat("markdown", "Markdown", MediaKind.DOCUMENT, ("md", "markdown"), "text/markdown"),
    FileFormat("txt", "Plain text", MediaKind.DOCUMENT, ("txt",), "text/plain"),
    FileFormat("html", "HTML", MediaKind.DOCUMENT, ("html", "htm"), "text/html"),
    FileFormat("rtf", "Rich Text (RTF)", MediaKind.DOCUMENT, ("rtf",), "application/rtf"),
    FileFormat("doc", "Word 97–2003 (DOC)", MediaKind.DOCUMENT, ("doc",), "application/msword"),
    FileFormat("epub", "EPUB", MediaKind.DOCUMENT, ("epub",), "application/epub+zip"),
    # Archives (M5). Multi-file containers, then single-file compression
    # formats (GZ/BZ2/XZ/ZST hold exactly one file; TAR.* are tar containers).
    FileFormat("zip", "ZIP", MediaKind.ARCHIVE, ("zip",), "application/zip"),
    FileFormat("7z", "7-Zip", MediaKind.ARCHIVE, ("7z",), "application/x-7z-compressed"),
    FileFormat("tar", "TAR", MediaKind.ARCHIVE, ("tar",), "application/x-tar"),
    FileFormat("tar.gz", "TAR.GZ", MediaKind.ARCHIVE, ("tar.gz", "tgz"), "application/gzip"),
    FileFormat("tar.bz2", "TAR.BZ2", MediaKind.ARCHIVE, ("tar.bz2", "tbz2", "tbz"), "application/x-bzip2"),
    FileFormat("tar.xz", "TAR.XZ", MediaKind.ARCHIVE, ("tar.xz", "txz"), "application/x-xz"),
    FileFormat("tar.zst", "TAR.ZST", MediaKind.ARCHIVE, ("tar.zst", "tzst"), "application/zstd"),
    FileFormat("rar", "RAR", MediaKind.ARCHIVE, ("rar",), "application/vnd.rar"),
    FileFormat("gz", "GZ", MediaKind.ARCHIVE, ("gz",), "application/gzip"),
    FileFormat("bz2", "BZ2", MediaKind.ARCHIVE, ("bz2",), "application/x-bzip2"),
    FileFormat("xz", "XZ", MediaKind.ARCHIVE, ("xz",), "application/x-xz"),
    FileFormat("zst", "ZST", MediaKind.ARCHIVE, ("zst",), "application/zstd"),
)

#: Single-file compression formats: one file in, one file out, no container.
SINGLE_FILE_COMPRESSION = frozenset({"gz", "bz2", "xz", "zst"})

_BY_ID = {f.id: f for f in FORMATS}
_BY_EXT: dict[str, FileFormat] = {}
for _fmt in FORMATS:
    if not _fmt.detectable:
        continue
    for _ext in _fmt.extensions:
        if _ext in _BY_EXT:  # pragma: no cover - guarded at import
            raise RuntimeError(f"duplicate extension {_ext}")
        _BY_EXT[_ext] = _fmt
_ALIASES = {"jpg": "jpeg", "md": "markdown", "tif": "tiff", "heif": "heic", "m4a": "aac", "text": "txt"}


def resolve_format(name: str) -> FileFormat:
    """Resolve a format by id, alias or extension (case-insensitive, leading dot allowed)."""
    key = name.strip().lower().lstrip(".")
    fmt = _BY_ID.get(_ALIASES.get(key, key)) or _BY_EXT.get(key)
    if fmt is None:
        raise InvalidInputError(f"unknown file format: {name!r}", hint="run 'transmute-files formats' to list formats")
    return fmt


def compound_extension(path: Path) -> str:
    """The extension a format is detected by: ``tar.gz`` for ``a.tar.gz``
    (two-part archive extensions win), else the last suffix (``gz``)."""
    suffixes = [x.lower().lstrip(".") for x in path.suffixes]
    if len(suffixes) >= 2 and f"{suffixes[-2]}.{suffixes[-1]}" in _BY_EXT:
        return f"{suffixes[-2]}.{suffixes[-1]}"
    return path.suffix.lower().lstrip(".")


def detect_format(path: Path) -> FileFormat:
    """Detect a format from the file extension (``.tar.gz`` before ``.gz``)."""
    ext = compound_extension(path)
    if not ext:
        raise InvalidInputError(f"cannot determine format of {path.name!r}: no file extension")
    fmt = _BY_EXT.get(ext)
    if fmt is None:
        raise InvalidInputError(f"unsupported input format: .{ext}")
    return fmt
