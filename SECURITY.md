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
  folder (see [Archives](#archives)).
- It never runs `sudo` or installs packages.

These measures are best effort. They are not guarantees.

## Archives

Before an archive is extracted or converted, its listing is checked. It is
refused if an entry has an absolute path or `..`, is a device or another
special file, or is a link that leads outside, followed through all the other
links in the archive. Links that form a loop or can't be resolved reliably are
refused too. When an archive is unpacked, to extract it or on the way to
another format, the links really on disk are followed and checked again before
anything is published or packed.

What this does not cover:

- The second check runs after the extraction tool has finished. While it
  unpacks, only the tool's own protections (libarchive, 7-Zip) keep it from
  writing somewhere else.
- In password-protected archives, link targets can't be read before
  unpacking, so only 7-Zip's protections and the second check apply.
- Links are checked inside the extracted folder as it was published. Moving
  parts of it, or adding links to it later, can change where a link leads.
- A converted archive keeps its links. They stay inside the archive, but
  another program may unpack it differently.

## Files and permissions

**A converted file can have different permissions from its original.** Most
results are created by the conversion tool with your system's default
permissions (your umask), so the result of a private file (`0600`) is often
readable by other users of the computer (`0644`). Single-file compression
(GZ, BZ2, XZ, ZST) and extraction start from the stored permissions instead.
If a result must be private, check its permissions, set a stricter umask, or
write it into a folder only you can open.

**Temporary files.** Unfinished work is kept in a hidden folder named
`.transmute-job-…`, next to the result and accessible only to you. It is
deleted when a job succeeds, fails or is cancelled, but that is not
guaranteed: if deleting fails, the job reports a `cleanup_failed` warning with
the path, and after a crash, a forced kill or a power loss the folder stays.
It can hold unencrypted contents, also of archives you were encrypting or
decrypting. When no conversion is running, you can delete it. Deleted files
are not securely erased.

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
