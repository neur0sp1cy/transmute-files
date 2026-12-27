# Security

## How TRANSMUTE Files works

Files are processed on your computer. The plugin has no accounts and no
telemetry, and its own code makes no network requests. (The conversion tools
are separate programs; see [External resources](#external-resources).) It is QML running inside
Omarchy Shell plus a Python engine that uses only the standard library, and it
runs external conversion tools that you install from your system's packages:
ImageMagick, FFmpeg, LibreOffice, Pandoc, Poppler, libarchive, gzip, bzip2,
xz, zstd and 7-Zip.

## What it does to protect your files

- Originals are never modified; existing files are never overwritten.
- Output is written privately, validated, and only then published.
- Tools are started without a shell, with time limits, and cancelling stops
  their whole process group.
- FFmpeg is restricted to the input it is given, ImageMagick runs under a
  restrictive policy, LibreOffice uses a throwaway profile with macros
  disabled, and archives are checked for entries that would escape their
  folder.
- It never runs `sudo` or installs packages.

These measures are best effort. They are not guarantees.

## External resources

Some files, mostly documents, refer to images, stylesheets or links elsewhere.
TRANSMUTE tries to keep the tools from following them: FFmpeg may use only the
input it is given; LibreOffice blocks links from untrusted documents and is
pointed at a proxy that doesn't exist; Pandoc gets a filter that removes
external references, plus its own sandbox mode for Markdown, HTML and TXT
output. **This is best effort, not a network block.** The tools can still
reach the network if one of these restrictions is bypassed. If a document must
not cause any network traffic, disconnect or use an isolated machine.

## What it does not do

**TRANSMUTE Files is not a sandbox.** `omarchy plugin add` runs no install
hooks from this repository, but once the plugin is enabled its QML executes
inside the Omarchy shell. It runs unsandboxed with your user permissions, and so does every tool the engine starts. A malicious
image, video, document or archive could exploit a bug in one of those tools.

- Don't convert files you don't trust, or do it in a virtual machine.
- Keep your system updated (`sudo pacman -Syu`): fixes for the tools arrive
  through your distribution.

## Passwords

- Passwords are never accepted as command arguments or environment variables,
  and are not written to logs, error messages, settings or other files. The
  panel passes them to the engine, and the engine to 7-Zip, through standard
  input.
- While in use they are held in memory, which other programs running as you
  may be able to read.
- ZIP encryption protects contents only, not file names, sizes or dates.
- Opening protected archives requires 7-Zip 25.01 or newer because of how
  older versions handle symbolic links (CVE-2025-55188).
- A forgotten password can't be recovered.

## Reporting a vulnerability

If this repository offers **Report a vulnerability** under its **Security**
tab, use it: the report stays private.

Otherwise, open an [issue](https://github.com/neur0sp1cy/transmute-files/issues)
that says only that you have a security report and asks for a private way to
send it. **Don't put exploit details, sample files or passwords in a public
issue.**

Please include the version, your Omarchy version, the affected formats and
what you observed. Fixes are made for the latest release.
