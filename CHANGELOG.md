# Changelog

## 0.6.1

Security fix. Update if you extract or convert archives from other people.

**Fixed**

- An archive could combine several symbolic links so that one of them led
  outside the extracted folder, although each looked harmless by itself.
  0.6.0 published such a folder: opening the link reached files next to the
  folder or further up. We did not observe files being written outside the
  folder. Links are now followed step by step through every other link, first
  in the archive's listing and again in the unpacked files, before anything
  is published or packed again.
- Archives are now also refused when a link is part of a loop, or can't be
  resolved reliably. Ordinary links that stay inside the folder keep working;
  some unusual ones are now refused although they lead nowhere outside (for
  example a `..` after a name that doesn't exist, or a link whose name or
  target contains ` -> `).

**Documentation**

- The permissions of converted files, and what can remain after a crash or a
  failed cleanup, are now described accurately. See [SECURITY.md](SECURITY.md).

**Known limitations** (not new security problems)

- An archive with a single folder whose link leads to the archive's top can be
  converted, but the result, like the original, is refused on extraction. See
  [docs/CLI.md](docs/CLI.md#converting-archives).
- If an archive contains a folder without read permission, the job is refused
  and its hidden temporary folder may be left behind. The `cleanup_failed`
  warning gives its path.

## 0.6.0

First public release of TRANSMUTE Files.

**Interface**

- Omarchy bar widget with a compact popup and a full-screen dashboard.
- Five categories: Images, Audio, Video, Documents and Archives.
- File ledger with original and converted sizes, and an inspector with
  previews, details, warnings and errors.
- Keyboard control, and colours, fonts and spacing from your Omarchy theme.

**Conversions**

- Images: PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO; reads HEIC.
- Audio: MP3, AAC, OGG, FLAC, WAV, Opus, AIFF, ALAC; sound from videos.
- Video: MP4, MKV, MOV, WebM, GIF; H.264 or H.265; resolution limits; copying
  streams into another container without re-encoding; reads AVI and MPEG.
- Documents: PDF export; DOCX, ODT, RTF, HTML, Markdown, TXT and EPUB; text
  from PDFs; reads DOC.
- Archives: create, extract and convert ZIP, 7z and TAR variants; single-file
  GZ, BZ2, XZ, ZST; reads RAR; AES-256 encrypted ZIP and 7z.
- Quality presets, metadata stripping, batches and cancellation.

**Command line**

- The bundled `transmute-files` engine, with JSON output, progress events and
  stable error codes. An optional link puts it on your `PATH`.

**Safety**

- Originals are never modified and existing files are never overwritten.
- Results are validated before they are published.
- Files are processed locally, without telemetry. Fetching of external
  resources by the conversion tools is restricted on a best-effort basis.
- No automatic package installation.

**Known issue**

- One archive job from the panel was reported to run until cancelled; it has
  not been reproduced. See [docs/GUI.md](docs/GUI.md#limits-and-known-issues).
