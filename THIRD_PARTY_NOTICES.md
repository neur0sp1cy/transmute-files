# Third-party notices

TRANSMUTE Files is MIT-licensed (see `LICENSE`). This plugin folder contains
only TRANSMUTE's own code and data: the QML/JavaScript plugin, the
conversion engine under `engine/` (Python, standard library only), TRANSMUTE's
ImageMagick policy and its Pandoc filter. **No third-party code, binaries,
fonts or libraries are bundled.**

At runtime the engine *runs* conversion tools that you install separately
with your system's package manager. They are not distributed with
TRANSMUTE, and each keeps its own license:

| Tool | Arch package | License (upstream) |
|---|---|---|
| ImageMagick | `imagemagick` | ImageMagick License |
| FFmpeg, FFprobe | `ffmpeg` | LGPL-2.1+ / GPL (depending on the build) |
| LibreOffice | `libreoffice-fresh` | MPL-2.0 |
| Pandoc | `pandoc-cli` | GPL-2.0+ |
| Poppler (`pdftotext`, `pdfinfo`) | `poppler` | GPL-2.0+ |
| libarchive (`bsdtar`) | `libarchive` | BSD-2-Clause |
| gzip, bzip2, xz, zstd | same names | GPL-3.0+, bzip2 license, 0BSD/public domain, BSD/GPL-2.0 |
| 7-Zip (`7z`) | `7zip` | LGPL-2.1+ with the unRAR restriction |

The plugin also uses programs that Omarchy provides (Python, Quickshell,
`omarchy-file-select`, coreutils `stat`, `file`, `gdbus`, `xdg-open`,
`wl-copy`). Icons are glyphs from the system's Nerd Font; no font files are
included.

License names are given for information only; the packages' own license
files are authoritative.
