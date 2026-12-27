# Using the panel and dashboard

TRANSMUTE Files has a bar icon, a compact **popup** for quick jobs, and a
full-screen **dashboard** for bigger ones. Both show the same list, settings
and results, so you can switch between them at any time.

- [Opening it](#opening-it) · [Categories](#categories) · [The popup](#the-popup) · [Adding files](#adding-files)
- [The ledger](#the-ledger) · [The dashboard and inspector](#the-dashboard-and-inspector) · [Conversion settings](#conversion-settings)
- [Progress and results](#progress-and-results) · [Archives and encryption](#archives-and-encryption)
- [Missing tools](#missing-tools) · [Keyboard](#keyboard) · [Settings](#settings) · [Limits and known issues](#limits-and-known-issues)

## Opening it

| On the bar icon | Opens |
|---|---|
| Left click | the popup (click again to close) |
| Right or middle click | the dashboard |

The icon also shows the state: a swap symbol when idle, a spinner while
converting, a check for a few seconds after success, and a warning (until you
open the panel) if something failed.

To open it with a key, bind this command in your Hyprland configuration:

```bash
omarchy-shell shell toggle io.github.neur0sp1cy.transmute.files
```

## Categories

**Images, Audio, Video, Documents, Archives.** Click one in the title line, or
press `C` to cycle. Each category keeps its own files, settings, selection and
results, and switching never drops anything. If you add files that belong to
another category, one notice tells you where they went.

A video can be in both Audio (to take its sound) and Video, with separate
results.

## The popup

![The popup with five images ready to convert](images/popup.png)

From top to bottom: the categories and a button for the dashboard, the
**recipe line** (the whole setup in one line), the file list, one status
line, and one main button.

Click the recipe line, or press `E`, to change the settings in place. **More ›**
reveals the less common formats. **Change folder** chooses where results go.

![The popup with its settings open](images/popup-settings.png)

The main button follows what you can do next: **Browse**, **Convert**,
**Cancel**, then **Open folder** (or **Retry failed** if nothing was made).
The popup shows up to six files; the dashboard shows all of them.

## Adding files

- **Browse** (or `A`) opens the system file chooser. The popup and dashboard
  hide while it is open, then come back.
- **Drag and drop** onto the dashboard. The popup can't receive drops,
  because it closes when you click outside it.
- In **Archives → Create**, **Add a folder** packs a whole folder.

Files that can't be used are listed in one notice rather than silently
dropped.

## The ledger

One row per file: its status, name, original size, converted size and the
change. The converted size is the real size of the file that was written,
never an estimate: before a run it says "pending".

Rows go from queued to processing to converted, failed, skipped or cancelled.
A file that can't be converted with the current settings (already in that
format, or no video track, say) is marked **skip** with the reason, before you
start.

Convert only processes rows that don't have a result yet, so pressing Enter
twice can't make duplicates. **Convert again** is the explicit way to repeat,
and it saves `name (1).ext` without overwriting anything.

## The dashboard and inspector

![The dashboard after converting three videos](images/dashboard-results.png)

The dashboard adds the settings as visible controls, the full file list with
type and dimensions, length or page count, total counts and sizes, and the
**inspector** on the right. On a narrow screen the inspector moves below the
list.

Click a row, or use the arrow keys, to inspect it:

- a preview for images (other kinds show a card with facts);
- source and target details, sizes and the saving or increase;
- warnings, errors with a hint, and where the result was saved;
- **Open** and **Show in folder**.

At the bottom: **Add**, **Remove converted**, **Retry failed**, **New batch**.
These act on the current category only. Removing a row never deletes a file.

## Conversion settings

Only what your installed tools can really produce is offered.

| Category | Settings |
|---|---|
| Images | format (PNG, JPEG, WebP, AVIF, TIFF, GIF; BMP and ICO under More), quality High / Balanced / Small, keep or strip metadata |
| Audio | format (MP3, AAC, OGG, FLAC, WAV; Opus, AIFF and ALAC under More), quality for the lossy ones, metadata |
| Video | mode Convert or Copy streams; format (MP4, MKV, WebM, MOV, GIF); H.264 or H.265; quality; resolution Original / 1080p / 720p / 480p; metadata |
| Documents | format (PDF, DOCX, ODT, Markdown, TXT, HTML; RTF and EPUB under More) |
| Archives | mode Create / Extract / Convert, format, compression, name, encryption |

Every category has **Save to**: next to each original, or a folder you choose.
Changing a setting returns finished rows to "queued", so you never look at a
stale result.

**Copy streams** changes a video's container without re-encoding, so nothing
is lost. If the new container can't hold the streams, the row fails and says
why. A PDF can only become TXT (text extraction). The exact behaviour of each
format is in the [command reference](CLI.md#convert).

## Progress and results

Audio and video show a real percentage (or elapsed time if the length is
unknown); images, documents and archives show that they are working.
**Cancel** stops the tool, removes its temporary files, and keeps what already
finished. (A crash or a failed cleanup can leave a hidden `.transmute-job-…`
folder next to the results; see [SECURITY.md](../SECURITY.md#files-and-permissions).)

Results are written next to the originals unless you chose a folder. Existing
files are never replaced. **Open folder** takes you to them.

## Archives and encryption

- **Create** packs everything in the list into one archive. GZ, BZ2, XZ and
  ZST (under More) hold exactly one file.
- **Extract** unpacks each archive into its own new folder.
- **Convert** turns an archive into another format.

![The dashboard creating an encrypted 7z archive](images/dashboard-encryption.png)

With 7-Zip installed, **Encryption: AES-256** appears for ZIP and 7z. Type the
password twice; the eye button shows it. For 7z you can also encrypt the file
names (on by default). A ZIP never hides names.

Locked archives show a lock. Enter a password for the run, or one for the
selected archive in the inspector. Turning a locked archive into an
unencrypted one requires ticking **Allow an unencrypted result**.

Passwords are sent to the engine privately, never saved, and cleared after
each run. **A forgotten password can't be recovered.**

## Missing tools

If a category's tool is missing, its empty screen says which Arch package
provides it, with **Copy command** and **Check again**. Other categories keep
working. TRANSMUTE never installs anything itself.

![A notice that the installed 7-Zip is too old to open protected archives](images/popup-dependency.png)

A 7-Zip older than 25.01 can create encrypted archives but not open them; the
notice says so. More in [INSTALL.md](INSTALL.md).

## Keyboard

| Key | Popup | Dashboard |
|---|---|---|
| `↑` `↓` or `j` `k` | select a file | select a file |
| `Enter` | main button | main button |
| `A` | add files | add files |
| `C` | next category | next category |
| `X` or `Delete` | remove from list | remove from list |
| `R` | retry failed | retry failed |
| `N` | new batch (when finished) | new batch (when finished) |
| `E` | edit settings | |
| `D` | open the dashboard | |
| `Esc` | close | close |

In the popup's settings: `↑` `↓` choose a row, `←` `→` change its value,
`Enter` chooses a folder on **Save to**, and `Esc` or `E` closes the editor.

## Settings

| Widget setting | Default | Meaning |
|---|---|---|
| `cliPath` | empty | Leave empty to use the engine included with the plugin. Set it only to point at another `transmute-files` for development. |

## Limits and known issues

- **Known issue:** compressing one particular project folder from the panel
  was once reported to run until cancelled, while the same folder archived
  normally from the command line. It has not been reproduced. If it happens,
  press **Cancel**, and please report it with the folder's rough size and file
  count.
- No drag and drop onto the popup. Drops onto the dashboard haven't been
  verified on a live desktop.
- If the icon is on more than one monitor's bar, each bar keeps its own list.
- No history of past conversions.
- No audio playback or document page previews; **Open** uses your own apps.
- Folders are added one at a time.
- No SVG input, no OCR, no PDF to Word.
- TRANSMUTE is not a sandbox; see [SECURITY.md](../SECURITY.md).

If the panel misbehaves, the shell's log is:

```bash
qs log -p "$OMARCHY_PATH/shell" --tail 100
```
