# TRANSMUTE Files command reference

`transmute-files` is the engine behind the plugin. It does everything the
panel and dashboard do, from a terminal or a script.

- [Running it](#running-it) · [Rules that always apply](#rules-that-always-apply)
- [`convert`](#convert): [images](#images) · [audio](#audio) · [video](#video) · [documents](#documents)
- [`archive`, `extract`](#archives) · [encryption and passwords](#encrypted-archives)
- [`info`](#info) · [`formats`](#formats) · [`capabilities`](#capabilities) · [`plan`](#plan) · [`doctor`](#doctor)
- [`link`, `unlink`, `uninstall`](#link-unlink-uninstall)
- [Progress](#progress) · [Cancelling](#cancelling) · [JSON output](#json-output) · [Errors and exit codes](#errors-and-exit-codes) · [Warnings](#warnings)

## Running it

The engine is included in the plugin:

```bash
~/.config/omarchy/plugins/io.github.neur0sp1cy.transmute.files/engine/bin/transmute-files doctor
```

To type just `transmute-files`, create the optional link once with that same
path followed by `link` (see [INSTALL.md](INSTALL.md)). The examples below
assume you have.

```text
transmute-files [--help] [--version] [--json] COMMAND ...
```

| Option | Meaning |
|---|---|
| `-h`, `--help` | help for the program or for a command (`transmute-files convert --help`) |
| `--version` | print the version |
| `--json` | machine-readable output; works before or after the command |

## Rules that always apply

- **Originals are never modified, moved or deleted.**
- **Nothing is overwritten.** A result takes the next free name:
  `photo.webp`, `photo (1).webp`, `photo (2).webp`, …
- **Results are checked before they appear.** Each is written in a private
  temporary folder, validated, then moved into place. A failed or cancelled
  job publishes nothing and removes its temporary folder. If that fails you
  get a `cleanup_failed` warning; after a crash or `SIGKILL` a hidden
  `.transmute-job-…` folder can remain, possibly with unencrypted contents.
- **Permissions can differ from the original's.** They depend on your umask
  and on the tool, so the result of a private file can be readable by others.
- **Where results go:** next to each input, or into `--output-dir DIR`, which
  must already exist.
- **Input formats come from the file name extension**, and the content must
  match it. A file without a known extension is refused.
- **Batches continue after a failure.** Files are processed one at a time.
- **A name that starts with `-`** needs `--` before it:
  `transmute-files convert --to webp -- -shot.png`.

Accepted format names and extensions:

| Kind | Formats |
|---|---|
| Image | `png`, `jpeg` (`jpg`), `webp`, `avif`, `tiff` (`tif`), `heic` (`heif`, input only), `gif`, `bmp`, `ico` (output only) |
| Audio | `mp3`, `aac` (`m4a`), `ogg` (`oga`), `flac`, `wav`, `opus`, `aiff` (`aif`), `alac` (written as `.m4a`) |
| Video | `mp4` (`m4v`), `mkv`, `mov`, `webm`, `avi` and `mpeg` (`mpg`) as inputs only; `gif` as an output |
| Document | `pdf`, `docx`, `odt`, `markdown` (`md`), `txt`, `html` (`htm`), `rtf`, `epub`, `doc` (input only) |
| Archive | `zip`, `7z`, `tar`, `tar.gz` (`tgz`), `tar.bz2` (`tbz2`), `tar.xz` (`txz`), `tar.zst` (`tzst`), `gz`, `bz2`, `xz`, `zst`, `rar` (input only) |

Which of these work depends on the tools you have installed. `doctor` shows
the tools and `formats --outputs` shows what actually passes its checks.

## `convert`

```text
transmute-files convert FILE... --to FORMAT [options]
```

One command converts every kind of file. `--to` decides what happens: an
audio format given a video takes its sound track, `--to gif` given a video
makes a GIF, and an archive format given an archive repacks it.

| Option | Values | Default | Applies to |
|---|---|---|---|
| `--to FORMAT` | see above | required | all |
| `--output-dir DIR` | existing folder | next to each input | all |
| `--quality` | `high`, `balanced`, `small` | `balanced` | images, audio, video |
| `--strip` | flag | off | images, audio, video |
| `--resolution` | `original`, `1080p`, `720p`, `480p` | `original` | video (ignored for images and audio) |
| `--video-codec` | `h264`, `hevc` | `h264` | `mp4`, `mkv`, `mov` |
| `--copy-streams` | flag | off | `mp4`, `mkv`, `mov`, `webm` |
| `--level` | `fast`, `balanced`, `maximum` | `balanced` | archives |
| `--encrypt` | flag | off | archives, to `zip` or `7z` |
| `--no-encrypt-names` | flag | names are encrypted | `7z` with `--encrypt` |
| `--allow-unencrypted` | flag | off | encrypted archive to an unencrypted one |
| `--ask-password` | flag | off | protected archives |
| `--secrets-stdin` | flag | off | archives |
| `--progress` | flag | off | all |

`--quality` and `--strip` are refused for documents and archives; `--level`
and the password options are refused for everything but archives.

### Images

Needs ImageMagick (`libheif` too for AVIF and HEIC).

```bash
transmute-files convert photo.png --to webp
transmute-files convert IMG_0412.heic --to jpg
transmute-files convert photo.png --to webp --quality small --strip
transmute-files convert *.png --to avif --output-dir ~/Pictures/web
transmute-files convert logo.png --to ico
```

```text
✓ photo.png → ~/demo/photo.webp  1.5 MB → 32.4 KB (-98%)
```

Outputs: PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO. An ICO holds 256, 128,
64, 48, 32 and 16 px sizes, fitted onto a transparent square. There is no SVG
or HEIC output, and no SVG or ICO input. Converting a file to its own format
is refused.

| Quality | `high` | `balanced` | `small` |
|---|---|---|---|
| JPEG (quality) | 92 | 82 | 65, 4:2:0 |
| WebP (quality) | 90 | 80 | 60 |
| AVIF (quality) | 75 | 60 | 45 |
| TIFF (lossless) | LZW | Zip | Zip |

PNG, GIF, BMP and ICO ignore presets; asking for one adds a warning.

**Metadata:** `--strip` removes EXIF (including GPS), comments and colour
profiles, after applying the orientation to the picture.

**Several frames or pages:** PNG, JPEG, BMP and ICO hold one picture, so only
the first frame is written, with a warning. Otherwise:

- **Between GIF, WebP and AVIF**, animations keep their frames and timing.
  GIF and WebP also keep the loop count.
- **To TIFF**, every frame becomes a page, but the timing is lost. A GIF or
  WebP that stores only the changed part of each frame gives pages holding
  just those parts, not complete pictures.
- **From a multi-page TIFF** to GIF, WebP or AVIF, the pages become the frames
  of an animation.

Colours can shift slightly in lossy formats and in GIF, which has 256 colours
per frame.

### Audio

Needs FFmpeg.

```bash
transmute-files convert song.wav --to mp3
transmute-files convert song.wav --to mp3 --quality high
transmute-files convert talk.flac --to opus --quality small
transmute-files convert song.wav --to alac
transmute-files convert concert.mp4 --to flac          # the sound of a video
transmute-files convert interview.m4a --to wav --strip
```

```text
✓ hires.flac → ~/demo/hires.mp3  341.1 KB → 8.9 KB (-97%)
    warning: MP3 supports up to 48 kHz; resampled from 96 kHz
    warning: MP3 holds at most 2 channels; downmixed 6 → 2
```

Outputs: MP3, AAC (`.m4a`), OGG (Vorbis), FLAC, WAV, Opus, AIFF, ALAC
(`.m4a`). Sources: those, plus the audio track of MP4, MKV, MOV, WebM, AVI
and MPEG videos.

| Quality | `high` | `balanced` | `small` |
|---|---|---|---|
| MP3 (VBR) | ≈245 kbit/s | ≈190 kbit/s | ≈130 kbit/s |
| AAC | 256 kbit/s | 192 kbit/s | 128 kbit/s |
| OGG Vorbis | ≈256 kbit/s | ≈160 kbit/s | ≈112 kbit/s |
| Opus | 192 kbit/s | 128 kbit/s | 96 kbit/s |
| FLAC, WAV, AIFF, ALAC | lossless, no presets | | |

- Only the **first audio track** is converted. Cover art is not carried over.
- Tags are kept; `--strip` removes tags and chapters.
- WAV, AIFF, FLAC and ALAC keep 24 bits when a lossless source has more than
  16, and otherwise use 16.
- Converting a lossy file (such as MP3) to a lossless one can't restore
  detail, and warns.

### Video

Needs FFmpeg.

```bash
transmute-files convert clip.mov --to mp4
transmute-files convert clip.mp4 --to webm --resolution 720p
transmute-files convert clip.mp4 --to mp4 --quality small      # a smaller copy
transmute-files convert clip.mp4 --to mkv --video-codec hevc
transmute-files convert clip.mp4 --to gif --quality small
transmute-files convert clip.mp4 --to mkv --copy-streams       # no re-encoding
transmute-files convert home.mpg --to mp4 --strip
```

| Target | Video | Audio |
|---|---|---|
| `mp4`, `mkv`, `mov` | H.264, or H.265 with `--video-codec hevc` | AAC |
| `webm` | VP9 | Opus |
| `gif` | GIF, first 15 seconds | none |

| Quality | `high` | `balanced` | `small` |
|---|---|---|---|
| H.264 (CRF) | 19 | 23 | 28 |
| H.265 (CRF) | 22 | 26 | 30 |
| VP9 (CQ) | 26 | 32 | 38 |
| AAC / Opus | 192 / 160 kbit/s | 160 / 128 kbit/s | 128 / 96 kbit/s |
| GIF | 15 fps, ≤ 640 px wide | 12 fps, ≤ 480 px | 10 fps, ≤ 320 px |

- **Resolution** limits the short side, so a 1080×1920 portrait video at
  `720p` becomes 720×1280. It never upscales.
- The first video and audio tracks are converted and the frame rate is kept.
  Subtitles are dropped, with a warning.
- Converting to the same format is allowed (it makes a new copy under a free
  name).
- Global metadata is kept; `--strip` removes it and the chapters.
- A file without a video track is refused.

#### Stream copying

`--copy-streams` changes the container without re-encoding: fast and
lossless. The video track and every audio track the container accepts are
copied; subtitles and cover art are not.

| Container | Video it can hold | Audio it can hold |
|---|---|---|
| `mp4` | H.264, H.265, AV1, MPEG-4 | AAC, MP3, ALAC, AC-3, E-AC-3 |
| `mov` | H.264, H.265, MPEG-4, MJPEG, ProRes | AAC, MP3, ALAC, AC-3, PCM |
| `mkv` | H.264, H.265, AV1, VP8, VP9, MPEG-1/2/4, MJPEG, ProRes, Theora, MS-MPEG-4 v3 | AAC, MP3, MP2, Opus, Vorbis, FLAC, ALAC, AC-3, E-AC-3, DTS, TrueHD, PCM |
| `webm` | VP8, VP9, AV1 | Opus, Vorbis |

If the streams don't fit, the file fails with `stream_copy_incompatible` and
nothing is written. It never falls back to re-encoding. Copying into the same
container is refused. `--quality`, `--resolution` and `--video-codec` can't
be combined with `--copy-streams`.

```text
✗ clip.webm: MPEG-4 cannot hold this file's video vp9 and audio opus without re-encoding
    hint: choose another container (MKV accepts most codecs) or convert instead of copying streams
```

### Documents

Three tools, each useful on its own:

- **Pandoc** converts DOCX, ODT, Markdown, HTML and EPUB, and writes TXT. It
  doesn't need LibreOffice, and EPUB always needs Pandoc.
- **LibreOffice** converts DOCX, ODT, RTF, DOC, TXT, Markdown and HTML.
  **PDF export** needs LibreOffice and Poppler (which checks the PDF).
- **Poppler** alone extracts text from PDFs.

If more than one can do a conversion, TRANSMUTE picks one; `plan` shows which.

```bash
transmute-files convert report.docx --to pdf
transmute-files convert notes.md --to docx
transmute-files convert notes.md --to epub
transmute-files convert book.epub --to md
transmute-files convert old.doc --to odt
transmute-files convert report.pdf --to txt
```

| From | To |
|---|---|
| `docx` | pdf, odt, markdown, txt, html, rtf, epub |
| `odt` | pdf, docx, markdown, txt, html, rtf, epub |
| `markdown` | pdf, docx, odt, txt, html, rtf, epub |
| `html` | pdf, docx, odt, markdown, txt, rtf, epub |
| `rtf`, `doc` | pdf, docx, odt, markdown, txt, html (`doc` also to rtf) |
| `txt` | pdf, docx, odt, markdown, html, rtf |
| `epub` | docx, odt, markdown, txt, html |
| `pdf` | txt (text extraction only) |

That is the matrix with every tool installed; `formats --outputs` shows yours.

- **No OCR, no PDF to Word.** A scanned PDF fails with
  `no_extractable_text`.
- Password-protected documents are refused (`encrypted_document`).
- Targets that hold less structure (TXT, Markdown, HTML) warn about what is
  lost. A TXT or Markdown file that isn't UTF-8 is read as Windows-1252, with
  a warning.
- Images inside a document are kept. Images that a Markdown or HTML file only
  **links to** are not read or downloaded; their captions remain and you get
  a warning.
- There are no quality presets or metadata options, and no percentage
  progress.

```text
✗ report.pdf: no backend converts PDF to Word (DOCX)
```

## Archives

Needs `bsdtar` (libarchive); the single-file formats use `gzip`, `bzip2`,
`xz` and `zstd`; encryption needs 7-Zip.

### `archive`: create

```text
transmute-files archive PATH... --to FORMAT [--name NAME] [--level L] [options]
```

Packs all the paths into **one** archive.

| Option | Values | Default |
|---|---|---|
| `--to FORMAT` | `zip`, `7z`, `tar`, `tar.gz`, `tar.bz2`, `tar.xz`, `tar.zst`; `gz`, `bz2`, `xz`, `zst` (exactly one file) | required |
| `--name NAME` | name without extension | the single item's name, else the common folder's, else `Archive` |
| `--level` | `fast`, `balanced`, `maximum` | `balanced` (not for `tar`) |
| `--output-dir DIR` | existing folder | the inputs' common folder |
| `--encrypt` | `zip` and `7z` only | off |
| `--no-encrypt-names` | `7z` only | names encrypted |
| `--secrets-stdin` | flag | off |
| `--progress` | flag | off |

```bash
transmute-files archive Project Photos notes.txt --to zip --name backup
transmute-files archive Project --to tar.zst --level maximum
transmute-files archive server.log --to gz                 # server.log.gz
```

Folders keep their structure, including empty folders. Symbolic links are
stored as links, not followed. Sockets and device files are skipped. An
archive can't be saved inside a folder it contains.

### `extract`

```text
transmute-files extract ARCHIVE... [--output-dir DIR] [--ask-password] [--secrets-stdin] [--progress]
```

Each archive is unpacked into a new folder named after it. An archive holding
a single folder or file gives you that item directly. Reads ZIP, 7z, TAR and
its compressed forms, RAR, and GZ/BZ2/XZ/ZST files.

```bash
transmute-files extract backup.zip
transmute-files extract photos.tar.gz --output-dir ~/Downloads
transmute-files extract server.log.gz
```

Archives with entries that would land outside the destination (absolute
paths, `..`, links that lead outside, also through other links) or that
contain device files are refused (`unsafe_archive`), and so are links that
form a loop or can't be resolved reliably. The unpacked files are checked once
more before they are published; a problem found there is reported as
`verification_failed` when extracting. An unpacked size that doesn't fit on
the disk or exceeds 64 GiB, and more than 200,000 entries, are refused too.
7-Zip itself refuses many links containing `..` in password-protected
archives, including harmless ones.

### Converting archives

```bash
transmute-files convert backup.zip --to tar.zst
transmute-files convert photos.rar --to 7z --level maximum
```

Any readable container converts to any writable one. RAR can be read but not
written. Hard links can't go into ZIP or 7z; use a TAR format.

**A converted archive may not extract.** Conversion checks links against the
top of the archive, extraction against the folder it is about to publish. When
an archive holds a single folder, only that folder is published, so a link in
it that leads to the archive's top points outside. Example: a TAR with
`project/notes.txt` and a link `project/top -> ..` converts to ZIP, but
extracting the TAR or the ZIP is refused (`verification_failed`). Version
0.6.0 does the same.

### Encrypted archives

Needs 7-Zip (`7zip`). Creating works with 7-Zip 17 or newer; **opening** a
protected archive needs **25.01 or newer**.

```bash
transmute-files archive Taxes --to 7z --encrypt            # asks for a new password twice
transmute-files extract Taxes.7z                           # asks for the password
transmute-files convert Taxes.7z --to zip --encrypt        # re-encrypt as ZIP
transmute-files convert Taxes.7z --to tar.zst --ask-password --allow-unencrypted
```

- AES-256 for both formats. 7z hides file names unless you pass
  `--no-encrypt-names`; a **ZIP never hides names, sizes or dates**.
- ZIP passwords must be ASCII.
- TAR and GZ/BZ2/XZ/ZST can't be encrypted.
- Writing an unencrypted copy of a protected archive needs
  `--allow-unencrypted`.
- Before an encrypted archive is published, each member is checked, not just
  the archive as a whole. In a **ZIP**, every entry except folders must use
  AES-256. In a **7z**, every file or link that holds data must; empty files
  and folders have no data to encrypt and are exempt. With file name
  encryption on, the archive must also refuse to list without the password.
  Finally 7-Zip must decrypt and test it with the new password. These checks
  rely on 7-Zip's own reports.
- **A forgotten password can't be recovered.**

**Giving passwords.** There is deliberately no password argument, and no
environment variable: both would leak into process lists or shell history.

- At a terminal you are asked, and nothing is echoed. `--ask-password` asks
  once and uses that password for every archive in the command.
- In scripts, `--secrets-stdin` reads one JSON object from standard input,
  with any of the keys `password`, `passwords` (an object from archive path,
  as you typed it, to password) and `new_password`.

Feed it from a secret manager, never by typing a password into a command.
For example, with [`pass`](https://www.passwordstore.org/):

```bash
pass show archives/vault \
  | python3 -c 'import json,sys; print(json.dumps({"password": sys.stdin.readline().rstrip("\n")}))' \
  | transmute-files extract vault.7z --secrets-stdin
```

## `info`

```text
transmute-files info FILE... [--json]
```

Read-only facts: format, size, duration, streams, pages or words, and archive
contents. It never writes files.

```bash
transmute-files info clip.mp4 report.pdf backup.zip
```

```text
clip.mp4: mp4 (video), 2.3 MB, 0:03, h264 1920×1080 30 fps, aac 44.1 kHz 1 ch, 6464 kbit/s
report.pdf: pdf (document), 24.5 KB, 1 page
backup.zip: zip (archive), 1.6 MB, 4 files, 2 folders, 1.8 MB unpacked, archive is 86% of that
```

A value that can't be read reliably (the page count of a DOCX, say) is
omitted, not guessed. A locked archive with hidden names shows only that it
is password-protected.

## `formats`

```text
transmute-files formats [--from FORMAT] [--available] [--outputs] [--json]
```

| Option | Shows |
|---|---|
| none | all known formats and extensions |
| `--from FORMAT` | the targets declared for that source |
| `--from FORMAT --available` | only targets whose tools are installed (not yet verified) |
| `--outputs` | what **actually passes the checks** on this machine, including video codecs, stream copy and archive operations |

```bash
transmute-files formats --outputs
transmute-files formats --from png --available
```

## `capabilities`

```text
transmute-files capabilities --from FORMAT --to FORMAT [--json]
```

Explains whether one route can run, check by check. Exit 0 if it can, 5 if a
tool or feature is missing, 4 if TRANSMUTE has no such route.

```bash
transmute-files capabilities --from mp4 --to mp3
```

A passing check is not a promise that a particular file will convert.

## `plan`

```text
transmute-files plan FILE --to FORMAT [--quality Q] [--strip] [--output-dir DIR] [--json]
```

A dry run for one file: shows the tool, the output name and the command
line. Nothing is executed or checked, so the plan is always marked
`NOT VERIFIED FOR EXECUTION`.

```bash
transmute-files plan notes.md --to epub
```

## `doctor`

```text
transmute-files doctor [--json]
```

Lists, per category, which tools are found, which Arch packages would add
the missing ones, and the commands to run. It **never installs anything or
runs `sudo`**. "Found" means the program is installed; use
`formats --outputs` to see what works.

```text
[partial] Documents           DOCX, ODT, RTF, DOC, HTML, Markdown and TXT; PDF export
          found:   soffice, pdftotext, pdfinfo
          missing: pandoc (Arch package pandoc-cli) adds EPUB and Markdown/HTML conversions
          install: sudo pacman -S --needed pandoc-cli
```

## `link`, `unlink`, `uninstall`

For terminal use and cleanup. None takes options besides `--json`, and all
are safe to repeat.

| Command | Does |
|---|---|
| `link` | creates `~/.local/bin/transmute-files`, pointing into the plugin. Never replaces another file (`command_conflict`) |
| `unlink` | removes that link, only if it is TRANSMUTE's |
| `uninstall` | `unlink`, plus removing the engine's cache (`~/.cache/transmute/files/`); then tells you how to remove the plugin |

## Progress

`--progress` (on `convert`, `archive` and `extract`):

- **With `--json`:** one JSON event per line, then the normal result as the
  last line.

  ```json
  {"event":"start","file":0,"input":"clip.mp4","total":1}
  {"event":"progress","file":0,"input":"clip.mp4","fraction":0.7585,"out_time_s":2.276,"total":1}
  {"event":"file","file":0,"input":"clip.mp4","state":"completed","total":1}
  {"ok": true, "command": "convert", "result": {...}}
  ```

- **Without:** a status line on standard error.

`file` counts from 0. Percentages (`progress` events) come only from audio
and video, and `fraction` only when the duration is known. Everything else
reports `start` and `file` events.

## Cancelling

Press Ctrl-C, or send `SIGINT` or `SIGTERM`. The running tool is stopped,
its temporary folder is removed, the remaining files are reported as
`not_started`, and the exit status is 130. Finished results are kept.

## JSON output

With `--json`, every outcome, including usage errors, is one JSON object on
standard output:

```json
{"ok": true, "command": "convert", "result": {
  "target": "webp", "quality": "balanced", "strip": false, "mode": "convert",
  "jobs": [{"input": "photo.png", "state": "completed", "job": "f5bd134a90fec880",
            "output": "/home/you/photo.webp", "output_name": "photo.webp", "output_path_status": "verified",
            "input_bytes": 1620554, "output_bytes": 33226, "warnings": [], "error": null}],
  "summary": {"total": 1, "completed": 1, "failed": 0, "cancelled": 0, "not_started": 0}}}
```

```json
{"ok": false, "command": "convert", "error": {"code": "usage", "message": "the following arguments are required: --to", "hint": "run 'transmute-files convert --help' for usage"}}
```

- `state` is `completed`, `failed`, `cancelled` or `not_started`. `completed`
  means the output was published.
- `output_path_status` tells whether `output` was verified; if the folder was
  moved during the job, `output` may be `null` and `output_name` still names
  the file.
- `mode` is `convert` or `copy_streams`. Archive commands report
  `operation` (`create`, `extract` or `convert`).
- A batch with failures has `"ok": false` **and** a `result` listing every
  file.

```bash
transmute-files --json convert *.png --to webp \
  | jq -r '.result.jobs[] | "\(.state)\t\(.input)\t\(.output // .error.message)"'
```

## Errors and exit codes

Without `--json`, errors go to standard error with a hint where there is one.
Codes are stable: scripts can rely on them.

| Exit | Meaning | Error codes |
|---|---|---|
| 0 | success | |
| 1 | unexpected failure, or several files of which some failed | `internal_error`, `launch_failed`, `resource_limit_failed`, `batch_incomplete` |
| 2 | wrong usage | `usage`, `confirmation_required` |
| 3 | unusable input | `invalid_input`, `input_too_large`, `encrypted_document`, `no_extractable_text`, `encrypted_archive`, `password_required`, `incorrect_password`, `unsafe_archive` |
| 4 | conversion not supported | `incompatible`, `not_supported`, `stream_copy_incompatible` |
| 5 | tool or feature missing, or Python too old | `dependency_missing`, `capability_unavailable`, `executable_changed`, `python_unsupported` |
| 6 | file or disk problem | `file_access`, `output_exists`, `input_changed`, `destination_changed`, `publish_failed`, `insufficient_space`, `command_conflict` |
| 7 | a conversion tool failed | `external_tool_failed`, `timeout`, `verification_failed`, `termination_uncertain` |
| 130 | cancelled | `cancelled` |

With one input, the exit status is that file's. An error may carry `hint` and
`details` (such as the end of the tool's error output). Set
`TRANSMUTE_DEBUG=1` to see the traceback of an `internal_error`.

## Warnings

Warnings are not failures. Each job's `warnings` holds objects with a `code`
and usually a `message`.

| Area | Codes |
|---|---|
| Images | `frames_discarded`, `preset_not_applicable` |
| Audio and video | `extra_audio_streams`, `audio_tracks_dropped`, `subtitles_dropped`, `cover_art_not_kept`, `lossy_source`, `resampled`, `downmixed`, `resolution_kept`, `gif_trimmed`, `gif_no_audio` |
| Documents | `formatting_lost`, `text_extraction`, `text_reencoded`, `linked_images_not_included` |
| Archives | `special_files_skipped`, `duplicate_name_renamed`, `repeated_entries`, `level_not_applicable`, `names_visible`, `zip_names_visible`, `output_unencrypted` |
| Any | `cleanup_failed`, `post_publish_error`, `output_path_check_failed`, `output_path_relocated`, `output_path_unavailable` |
