# Changelog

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
