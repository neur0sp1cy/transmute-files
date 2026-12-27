# Installing TRANSMUTE Files on Omarchy

TRANSMUTE Files is an Omarchy Shell plugin (a bar widget with a popup and a
dashboard) that converts images, audio, video, documents and archives on
your own machine. Its conversion engine is **included in the plugin**:
there is no separate engine install, no Python virtual environment and no
`uv`. The conversion tools themselves (ImageMagick, FFmpeg, …) come from
your system's packages, and you choose which ones you want.

## Requirements

| | Needed for | How to get it |
|---|---|---|
| Omarchy 4.6 (Quickshell 0.3.2) | the plugin | tested on Omarchy 4.6.0 and 4.6.3 |
| Python 3.11 or newer | the engine | part of Omarchy (`python` is an Omarchy dependency) |
| ImageMagick, FFmpeg, LibreOffice, … | one category each | optional, see below |

Nothing needs root except installing system packages, which you do yourself.

## Install

```bash
omarchy plugin add https://github.com/neur0sp1cy/transmute-files --enable
```

Omarchy shows the repository URL and asks for confirmation (plugins run
unsandboxed inside the shell, so only add plugins you trust), clones it
into `~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/`,
validates it, and with `--enable` asks where to put the bar icon (default:
right). Adding a plugin runs no install hooks or scripts
from the repository and never asks for sudo. **Enabling it does run its
code:** the plugin's QML executes inside the Omarchy shell, with your user
permissions, and starts the bundled engine.

The widget works immediately for every category whose tools are installed.
Left-click the icon for the popup, right-click it for the dashboard; see
[GUI.md](GUI.md).

There is nothing else to install for the engine itself: it is the `engine/`
folder of the plugin, plain Python using only the standard library and your
system's `python3`. No compiler, virtual environment, extra Python packages
or background service.

## Choose conversion tools (optional dependencies)

Each category needs its own tools; a missing tool only disables its
category. See what is installed and what is missing:

```bash
~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/engine/bin/transmute-files doctor
```

`doctor` prints the exact commands below for whatever is missing. TRANSMUTE
never installs packages or runs `sudo` itself.

| Category | Enables | Arch packages | Command |
|---|---|---|---|
| Images | PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO (HEIC input) | `imagemagick` | `sudo pacman -S --needed imagemagick` |
| Audio and video | audio/video conversion, audio extraction, stream copy | `ffmpeg` (provides `ffmpeg` and `ffprobe`) | `sudo pacman -S --needed ffmpeg` |
| Documents | DOCX, ODT, RTF, DOC, HTML, Markdown, TXT, PDF export | `libreoffice-fresh`, `pandoc-cli`, `poppler`: see [Document tools](#document-tools) | `sudo pacman -S --needed libreoffice-fresh pandoc-cli poppler` |
| Archives | ZIP, 7z, TAR (create/extract/convert), RAR (read) | `libarchive` (required; provides `bsdtar`); `gzip`, `bzip2`, `xz`, `zstd` (single-file .gz/.bz2/.xz/.zst) | `sudo pacman -S --needed libarchive gzip bzip2 xz zstd` |
| Encrypted archives | AES-256 ZIP/7z, opening password-protected archives | `7zip` (provides `7z`; needs Archives too) | `sudo pacman -S --needed 7zip` |

Everything at once (only if you want every category):

```bash
sudo pacman -S --needed imagemagick ffmpeg libreoffice-fresh pandoc-cli poppler libarchive gzip bzip2 xz zstd 7zip
```

### Document tools

The three packages work independently; install the ones for the conversions
you want:

| Installed | You get |
|---|---|
| `pandoc-cli` alone | DOCX, ODT, Markdown, HTML and EPUB into each other, and into TXT |
| `libreoffice-fresh` alone | DOCX, ODT, RTF, Markdown, TXT, HTML and DOC (input) into each other |
| `poppler` alone | text from PDFs |
| `libreoffice-fresh` + `poppler` | all of the above except EPUB, plus **PDF export** (Poppler checks the PDF) |
| all three | everything |

`doctor` treats LibreOffice as the main document tool, so without it
Documents is listed as `missing` even though the Pandoc and Poppler
conversions work. `transmute-files formats --outputs` and the panel go by
what actually works.

### Notes on versions and formats

**AVIF and HEIC** additionally need `libheif`, an optional ImageMagick
dependency on Arch (`sudo pacman -S --needed libheif`). Without it,
ImageMagick has no AVIF/HEIC coder, so TRANSMUTE does not offer AVIF output
or accept HEIC input; the other image formats work. (`doctor` lists
executables only, so it does not show `libheif`; `formats --outputs` shows
`avif` as `FAIL`.)

**7-Zip 25.01 or newer** is needed to *open* password-protected archives
(creating encrypted ones works with older versions). 7-Zip rewrote its
handling of symbolic links during extraction in 25.01 (CVE-2025-55188), and
TRANSMUTE relies on it. With an older 7-Zip, `transmute-files doctor` shows
Encrypted archives as `partial` with a `limit:` line, the panel's archive
card says opening needs 25.01, and opening is refused with a message; update
with `sudo pacman -Syu` (Arch's `7zip` package is current).

`libreoffice-still` works instead of `libreoffice-fresh` (they conflict;
keep whichever you have). Several of these packages are usually already on an
Omarchy system.

**Installed is not the same as working.** A tool on `PATH` can still lack
a codec or coder, or be blocked by policy. TRANSMUTE checks every
conversion route on startup and again before each job, and only offers
what passes. `transmute-files formats --outputs` shows the verified list.

## First run

Open the widget (click the bar icon). What you may see:

* **Normal:** the Browse card for the selected category.
* **A category's tool is missing:** that category's empty card says what is
  missing and which package provides it, shows the install command with
  **Copy command**, and **Check again** once you have installed it. Other
  categories keep working. The notice appears only in that category's empty
  card, so categories you don't use never get in your way, and there is
  nothing to dismiss.
* **Archives without 7-Zip:** one quiet line says encryption needs 7-Zip.
* **"Conversion engine not found":** the plugin could not start its engine.
  Usually the plugin folder is incomplete (reinstall it), or the `cliPath`
  setting names a program that doesn't exist (clear the setting).
* **"Python is too old":** the system Python is older than 3.11; update the
  system (`sudo pacman -Syu`).
* **"Engine doesn't match this plugin":** see Troubleshooting.

## Terminal command (optional)

The plugin doesn't need it. To use `transmute-files` in a terminal:

```bash
~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/engine/bin/transmute-files link
transmute-files doctor
```

`link` creates one symlink, `~/.local/bin/transmute-files`, pointing into
the plugin, so it always runs the same engine as the widget and is updated
with it. It never replaces an existing `transmute-files` from another
installation. `transmute-files unlink` removes the link. Full CLI
reference: [CLI.md](CLI.md).

## Update

```bash
omarchy plugin update io.github.neur0sp1cy.transmute.files
```

Omarchy shows the changes, fast-forwards the plugin's git checkout,
validates it (rolling back on failure) and reloads plugins. The engine is
part of the plugin, so **the widget and the engine are always updated
together**; there is no separate engine upgrade, and the terminal link keeps
working. Your widget settings (in `~/.config/omarchy/shell.json`) are kept.
Avoid updating while a conversion is running.

The plugin checks the engine at every start: if the engine's interface
version differs from the plugin's (for example a mixed or hand-edited
folder, or a `cliPath` pointing at an older engine), it says so instead of
failing later.

## Uninstall

```bash
# 1. engine leftovers outside the plugin (works with or without the terminal link)
~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/engine/bin/transmute-files uninstall
# 2. the plugin and its bundled engine
omarchy plugin remove io.github.neur0sp1cy.transmute.files
```

Use the full path in step 1: it always exists while the plugin is
installed, and `uninstall` removes the `transmute-files` link itself.

* Step 1 removes only the `~/.local/bin/transmute-files` link (if it is
  TRANSMUTE's) and the engine's bytecode cache `~/.cache/transmute/files/`.
* Step 2 is Omarchy's own removal: it disables the widget and deletes the
  plugin folder, which contains the engine. (A plugin installed by copying a
  folder instead of `omarchy plugin add` is moved to a hidden backup
  `~/.config/omarchy/plugins/.io.github.neur0sp1cy.transmute.files.bak.*`
  rather than deleted; remove that backup yourself if you want.)
* **Kept:** your converted files, your other configuration, TRANSMUTE
  Universal and its settings, other Python software, and every system
  package. Remove conversion tools with `sudo pacman -Rs <package>` only if
  nothing else needs them.

Removing only the plugin (step 2) is fine too: the engine goes with it. What
can remain is a dangling `~/.local/bin/transmute-files` link (remove it with
`rm ~/.local/bin/transmute-files` after checking `ls -l` shows it points into
the plugin folder) and the cache folder `~/.cache/transmute/files/`.

Both steps are safe to repeat.

## Troubleshooting

| Symptom | What to do |
|---|---|
| A category says its tool is missing although you installed it | Press **Check again**. Run `transmute-files doctor` and `transmute-files formats --outputs` to see what was found and which routes passed. |
| A format is not offered | The route failed its checks on this machine (missing codec/coder, or policy). `transmute-files formats --outputs` shows `FAIL` for it; `transmute-files capabilities --from X --to Y` explains why. |
| "Conversion engine not found" | Check that `engine/bin/transmute-files` exists in the plugin folder and is executable; clear the widget's `cliPath` setting; reinstall the plugin. |
| "Engine doesn't match this plugin" | With `cliPath` set: clear it to use the bundled engine. Otherwise update or reinstall the plugin (`omarchy plugin update …`). |
| `transmute-files link` reports `command_conflict` | Something else named `transmute-files` is already in `~/.local/bin`. TRANSMUTE won't replace it: check what it is (`ls -l ~/.local/bin/transmute-files`), move it yourself, or keep using the full path. |
| `transmute-files: command not found` after `link` | `~/.local/bin` is not on your `PATH`; `link` says so. Add it, or use the full path. |
| `omarchy plugin add` says the plugin is already installed | You installed it before (perhaps by copying the folder). Remove it with `omarchy plugin remove io.github.neur0sp1cy.transmute.files` first. |
| After an update, the plugin still shows its previous interface | Let any conversions finish (or cancel them), then run `omarchy restart shell`. |
| An archive job from the panel never finishes | A known, unreproduced issue. Press **Cancel**; `transmute-files archive …` on the same folder worked when it was seen. Please report it. |
| Shell logs | `qs log -p "$OMARCHY_PATH/shell" --tail 100` |

TRANSMUTE is not a sandbox: ImageMagick, FFmpeg, LibreOffice and the other
tools run with your permissions. Convert files from untrusted sources with
that in mind.

## Supported versions

| Component | Supported | Tested |
|---|---|---|
| Omarchy | 4.6 | 4.6.0 and 4.6.3. 4.5 is expected to work but was not tested with this release. |
| Quickshell | as shipped by Omarchy | 0.3.2 |
| Python | 3.11 or newer | 3.11 and 3.14 |
| Architecture | anything Arch and Omarchy run on; the plugin contains no binaries | x86_64 |
