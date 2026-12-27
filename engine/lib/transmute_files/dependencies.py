"""What TRANSMUTE Files needs, per category, and how to get it on Arch/Omarchy.

Only Python 3.11+ (stdlib) is required to run the engine. Every conversion
tool is an *optional* backend that enables one category. This module answers
"which tools are found, what does each enable, and which Arch packages would
add the missing ones" for ``transmute-files doctor`` and the GUI's setup
notices. It never installs anything and never runs ``sudo``: commands are
printed for the user to run.

Found is not capability: a tool on ``PATH`` may lack a codec, coder or
delegate, or be blocked by policy. Routes are verified separately
(``formats --outputs``, ``capabilities``, and again before every job).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from transmute_files.backend import ToolEnvironment

#: Prefix for the printed install commands. pacman needs root; TRANSMUTE only
#: shows the command and never runs it. ``--needed`` skips installed packages.
PACMAN = "sudo pacman -S --needed"
#: Updating an installed package that is too old (Arch upgrades as a whole).
UPDATE_COMMAND = "sudo pacman -Syu"


@dataclass(frozen=True)
class Tool:
    name: str          # executable looked up on PATH
    package: str       # Arch package that provides it
    purpose: str
    required: bool = True  # required for the category; False = adds extra formats


@dataclass(frozen=True)
class Category:
    id: str
    name: str
    enables: str
    tools: tuple[Tool, ...]
    #: GUI categories this dependency category serves.
    gui: tuple[str, ...]

    @property
    def packages(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(t.package for t in self.tools))


CATEGORIES: tuple[Category, ...] = (
    Category("images", "Images", "PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP and ICO (HEIC input)",
             (Tool("magick", "imagemagick", "image conversion"),), ("image",)),
    Category("media", "Audio and video",
             "audio and video conversion, audio extraction, stream copy, media facts",
             (Tool("ffmpeg", "ffmpeg", "audio/video conversion"),
              Tool("ffprobe", "ffmpeg", "media facts and output checks")), ("audio", "video")),
    Category("documents", "Documents", "DOCX, ODT, RTF, DOC, HTML, Markdown and TXT; PDF export",
             (Tool("soffice", "libreoffice-fresh", "office documents and PDF export"),
              Tool("pandoc", "pandoc-cli", "EPUB and Markdown/HTML conversions", required=False),
              Tool("pdftotext", "poppler", "text from PDFs", required=False),
              Tool("pdfinfo", "poppler", "PDF page counts and password checks", required=False)), ("document",)),
    Category("archives", "Archives", "create, extract and convert ZIP, 7z, TAR and RAR (read) archives",
             (Tool("bsdtar", "libarchive", "archive creation, extraction and conversion"),
              Tool("gzip", "gzip", "single-file .gz", required=False),
              Tool("bzip2", "bzip2", "single-file .bz2", required=False),
              Tool("xz", "xz", "single-file .xz", required=False),
              Tool("zstd", "zstd", "single-file .zst", required=False)), ("archive",)),
    Category("encrypted", "Encrypted archives",
             "AES-256 ZIP and 7z; opening password-protected archives (needs Archives too)",
             (Tool("7z", "7zip", "encryption and password-protected extraction; opening needs 7-Zip 25.01 or newer "
                                "(update with: sudo pacman -Syu)"),), ("archive",)),
)


def install_command(packages: tuple[str, ...] | list[str]) -> str | None:
    return f"{PACMAN} {' '.join(packages)}" if packages else None


def all_packages() -> tuple[str, ...]:
    return tuple(dict.fromkeys(p for c in CATEGORIES for p in c.packages))


def inventory(env: ToolEnvironment) -> dict[str, Any]:
    """Found/missing per category, with the packages that would complete it.

    ``state``: ``ready`` (every tool found), ``partial`` (required tools found,
    an optional one missing) or ``missing`` (a required tool is missing: the
    category does not work)."""
    categories = []
    missing_all: list[str] = []
    for cat in CATEGORIES:
        tools = []
        for tool in cat.tools:
            info = env.find(tool.name)
            tools.append({"name": tool.name, "package": tool.package, "purpose": tool.purpose,
                          "required": tool.required, "found": info.available, "path": info.path})
        missing = tuple(dict.fromkeys(t["package"] for t in tools if not t["found"]))
        required_missing = any(t["required"] and not t["found"] for t in tools)
        state = "missing" if required_missing else ("partial" if missing else "ready")
        missing_all.extend(p for p in missing if p not in missing_all)
        categories.append({
            "id": cat.id, "name": cat.name, "enables": cat.enables, "gui": list(cat.gui), "state": state,
            "tools": tools, "packages": list(cat.packages), "missing_packages": list(missing),
            "install_command": install_command(missing),
            "category_command": install_command(cat.packages),
        })
    return {"categories": categories,
            "install_missing_command": install_command(missing_all),
            "install_all_command": install_command(all_packages())}


def refine_encrypted(deps: dict[str, Any], seven_zip: dict[str, Any] | None) -> None:
    """Narrow the ``encrypted`` category to what the found 7-Zip can do.

    ``seven_zip`` is ``{"version", "creates", "opens", "opens_needs"}`` from
    the 7-Zip backend's own checks (the gate jobs use), or ``None`` when 7-Zip
    was not found or did not report itself (the PATH inventory then stands).
    A 7-Zip that creates but is too old to open archives safely makes the
    category ``partial``; one that does neither makes it ``missing``. Both get
    ``update_command`` and a one-line ``note``; ``abilities`` is always set
    when 7-Zip ran."""
    cat = next(c for c in deps["categories"] if c["id"] == "encrypted")
    if seven_zip is None or not all(t["found"] for t in cat["tools"]):
        return
    version = seven_zip["version"]
    cat["tools"][0]["version"] = version
    cat["abilities"] = {"create": seven_zip["creates"], "open": seven_zip["opens"],
                        "open_needs": seven_zip["opens_needs"]}
    if seven_zip["creates"] and seven_zip["opens"]:
        return
    found = f"7-Zip {version}" if version else "this 7-Zip (version unknown)"
    if seven_zip["creates"]:
        cat["state"] = "partial"
        cat["note"] = (f"creating AES-256 ZIP and 7z works; opening password-protected archives needs 7-Zip "
                       f"{seven_zip['opens_needs']} or newer, found {found} (symbolic-link checks, CVE-2025-55188)")
    else:
        cat["state"] = "missing"
        cat["note"] = f"{found} can neither create AES-256 archives nor open password-protected ones here"
    cat["update_command"] = UPDATE_COMMAND
