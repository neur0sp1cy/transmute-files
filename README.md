# TRANSMUTE Files

**Convert files from your Omarchy bar, on your own computer.** Images,
audio, video, documents and archives: add files, pick a format, press
Convert. Nothing is uploaded, and your originals are never changed.

![The TRANSMUTE dashboard: a list of converted images with their sizes, and an inspector showing the selected file](preview.png)

## Install

```bash
omarchy plugin add https://github.com/neur0sp1cy/transmute-files --enable
```

Omarchy asks you to confirm, then where to put the icon. Click the icon to
open the popup; right-click it for the full dashboard.

## Basic use

1. Pick a category: **Images, Audio, Video, Documents** or **Archives**.
2. Press **Browse** (or drop files onto the dashboard).
3. Pick a format, and a quality if you like.
4. Press **Convert**. Results appear next to your originals.

![The compact popup with five images ready to convert](docs/images/popup.png)

[The full guide to the panel and dashboard](docs/GUI.md)

The conversion engine comes with the plugin. The tools it drives (such as
ImageMagick and FFmpeg) come from Arch packages, and you only need the ones
for the files you convert. Many are probably installed already. This lists
what you have, what is missing, and the command to install it:

```bash
~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/engine/bin/transmute-files doctor
```

The plugin tells you too: if a category's tool is missing, that category
shows the command to copy and a **Check again** button. The others keep
working.

## What it converts

| Category | You can | Formats you can make | Arch packages |
|---|---|---|---|
| **Images** | convert, compress, strip metadata | PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO | `imagemagick` (and `libheif` for AVIF and HEIC) |
| **Audio** | convert, or take the sound out of a video | MP3, AAC, OGG, FLAC, WAV, Opus, AIFF, ALAC | `ffmpeg` |
| **Video** | convert, shrink, lower the resolution, or change the container without re-encoding | MP4, MKV, MOV, WebM, GIF | `ffmpeg` |
| **Documents** | convert, export to PDF, extract text from a PDF | PDF, DOCX, ODT, RTF, HTML, Markdown, TXT, EPUB | any of `libreoffice-fresh`, `pandoc-cli`, `poppler`; [each adds different conversions](docs/INSTALL.md#document-tools) |
| **Archives** | create, extract, convert, encrypt | ZIP, 7z, TAR (plain, GZ, BZ2, XZ, ZST), and single-file GZ, BZ2, XZ, ZST | `libarchive`, optionally `gzip` `bzip2` `xz` `zstd`, and `7zip` for encryption |

It also reads HEIC images, AVI and MPEG videos, DOC documents and RAR
archives. TRANSMUTE checks what your installed tools can really do and hides
formats they can't produce.

## What it's like to use

- **Batches.** Add as many files as you like and convert them together. If
  one fails, the rest continue, and you can retry just the failed ones.
- **Quality presets.** High, Balanced or Small, instead of codec settings.
- **Progress and cancel.** Video and audio show real progress. Cancel stops
  the tools, and a half-written result is never put in place.
- **The ledger.** Each file shows its original size, its real converted size
  and the difference.
- **The inspector.** Select a file in the dashboard to see a preview (images),
  its details, warnings and where the result was saved.
- **Your theme.** It follows your Omarchy colours, fonts and spacing.
- **Encrypted archives.** AES-256 ZIP and 7z.
- **A command line too.** The same engine, with JSON output for scripts.
- **Keyboard.** `A` add, `Enter` convert, `E` edit settings, `C` next
  category, `D` dashboard, `Esc` close.

## Your files are safe

- **Originals are never modified, moved or deleted.**
- **Existing files are never overwritten.** If `photo.webp` exists, the new
  file is called `photo (1).webp`.
- **Results are checked before you see them.** Each one is written to a
  private temporary folder, checked, and only then put in place. That folder
  is removed afterwards, but a crash can leave it behind.

Permissions are not copied: a converted file can be readable by other users of
your computer even if the original wasn't. [Details](SECURITY.md#files-and-permissions)

## Encrypted archives

With `7zip` installed you can create AES-256 encrypted ZIP and 7z archives,
and open or convert password-protected ones.

- 7z can hide the file names too. In a ZIP, names stay readable.
- Opening protected archives needs 7-Zip 25.01 or newer, because older
  versions handle links inside archives less safely.
- Passwords are never saved, logged or put on a command line, and are cleared
  after each run. **A forgotten password can't be recovered.**

## Privacy and security

- **Local processing, no telemetry.** Files are converted on your computer.
  There are no accounts, and TRANSMUTE itself makes no network requests.
  Documents can refer to things on the web; TRANSMUTE restricts the tools it
  runs from fetching them, but that is best effort, not a network block.
- **It never installs packages or uses `sudo`.** It shows you commands; you
  decide whether to run them.
- **It is not a sandbox.** Like every Omarchy plugin, it runs with your user
  permissions, and so do ImageMagick, FFmpeg, LibreOffice and the other tools
  it starts. It limits them (time and resource limits, no macros, a strict
  image policy), but a malicious file could still exploit a bug in one of
  them. Be careful with files you don't trust, and keep your system updated.

Details, password handling and how to report a vulnerability:
[SECURITY.md](SECURITY.md).

## Update and remove

```bash
omarchy plugin update io.github.neur0sp1cy.transmute.files
```

To remove it, clean up the engine's cache first, then remove the plugin:

```bash
~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/engine/bin/transmute-files uninstall
omarchy plugin remove io.github.neur0sp1cy.transmute.files
```

Your converted files, your other settings and all system packages stay.

## Good to know

- Tested on Omarchy 4.6. It is expected to work on 4.5, but this release
  wasn't tested there.
- A PDF can only become text: no PDF to Word, and no OCR for scans.
- RAR archives can be read, not created. Only ZIP and 7z can be encrypted.
- GIFs made from video hold the first 15 seconds, without sound.
- No SVG input.
- The popup can't accept drag and drop. Use its Browse button.
- Each bar has its own list if you put the icon on more than one monitor.
- Known issue: compressing one particular folder from the panel was reported
  to run until cancelled, while the command line archived it normally. We could
  not reproduce it. If that happens to you, press Cancel and please report it.

## How it works

The plugin has two parts, installed and updated together: the interface
(QML, inside the Omarchy shell) and the engine in `engine/`, a small Python
program that uses only the standard library and your system's Python. There
is nothing to compile, no virtual environment and no background service. The
engine runs only while it is needed.

It also works in a terminal. An optional link gives you the command:

```bash
~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/engine/bin/transmute-files link
transmute-files convert holiday.heic --to jpeg
```

## Documentation

| | |
|---|---|
| [Installation](docs/INSTALL.md) | requirements, tools, updates, removal, troubleshooting |
| [Panel and dashboard](docs/GUI.md) | every control, keyboard shortcuts, encryption |
| [Command reference](docs/CLI.md) | every command and option, JSON, error codes |
| [Changelog](CHANGELOG.md) | what's in each release |
| [Security](SECURITY.md) | what is and isn't protected, reporting |

## Report a problem or contribute

[Open an issue](https://github.com/neur0sp1cy/transmute-files/issues) and
include:

- what you converted (the formats, not the file itself) and what happened;
- your Omarchy version;
- the output of `transmute-files doctor`. It contains your user name in
  folder paths, so edit that out.

Ideas and pull requests are welcome. This repository is generated from a
separate development repository, so accepted changes are applied there and
arrive here with the next release. For anything bigger than a small fix,
please open an issue first.

## License

[MIT](LICENSE). No third-party code is bundled; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the tools it uses.
