// Pure logic for the TRANSMUTE Files plugin: argv construction, picker and
// CLI output parsing, and presentation helpers. No QML imports, so the same
// file is loaded by Panel.qml and by the Node-backed tests in
// tests/omarchy/. Conversion itself happens only in `transmute-files`.

var TARGETS = [
  { value: "png", label: "PNG" },
  { value: "jpeg", label: "JPEG" },
  { value: "webp", label: "WebP" },
  { value: "avif", label: "AVIF" },
  { value: "tiff", label: "TIFF" },
  { value: "gif", label: "GIF" },
  // `more`: offered behind the "More" segment so the main row stays short.
  { value: "bmp", label: "BMP", more: true },
  { value: "ico", label: "ICO", more: true }
]

// Audio targets (M3A), with a plain-language hint for each.
var AUDIO_TARGETS = [
  { value: "mp3", label: "MP3", hint: "plays everywhere" },
  { value: "aac", label: "AAC", hint: ".m4a · phones and Apple devices" },
  { value: "ogg", label: "OGG", hint: "Vorbis · open format" },
  { value: "flac", label: "FLAC", hint: "lossless · exact copy of the source" },
  { value: "wav", label: "WAV", hint: "uncompressed · largest files" },
  { value: "opus", label: "Opus", hint: "small files · modern players", more: true },
  { value: "aiff", label: "AIFF", hint: "uncompressed · Apple apps", more: true },
  { value: "alac", label: "ALAC", hint: ".m4a · lossless for Apple", more: true }
]

// Video targets (M3B). GIF here is made from the video by FFmpeg (palette,
// preset frame rate and width, 15 s cap); the Images GIF stays ImageMagick.
var VIDEO_TARGETS = [
  { value: "mp4", label: "MP4", hint: "H.264 + AAC · plays everywhere" },
  { value: "mkv", label: "MKV", hint: "H.264 + AAC · Matroska" },
  { value: "webm", label: "WebM", hint: "VP9 + Opus · for the web" },
  { value: "mov", label: "MOV", hint: "H.264 + AAC · Apple editors" },
  { value: "gif", label: "GIF", hint: "short animation · no sound · first 15 s" }
]

// Document targets (M4). PDF *sources* convert to TXT only (text extraction).
var DOCUMENT_TARGETS = [
  { value: "pdf", label: "PDF", hint: "fixed layout · for sharing and printing" },
  { value: "docx", label: "DOCX", hint: "Word · editable" },
  { value: "odt", label: "ODT", hint: "OpenDocument · editable" },
  { value: "markdown", label: "MD", hint: "Markdown · headings, lists, tables" },
  { value: "txt", label: "TXT", hint: "words only · no formatting" },
  { value: "html", label: "HTML", hint: "web page · images embedded" },
  { value: "rtf", label: "RTF", hint: "Rich Text · older word processors", more: true },
  { value: "epub", label: "EPUB", hint: "e-book · reflowing text", more: true }
]

// Archive targets (M5). Containers first; GZ/BZ2/XZ/ZST compress one file.
var ARCHIVE_TARGETS = [
  { value: "zip", label: "ZIP", hint: "opens everywhere" },
  { value: "7z", label: "7Z", hint: "small · needs 7-Zip on Windows" },
  { value: "tar.gz", label: "TAR.GZ", hint: "the Linux standard" },
  { value: "tar.xz", label: "TAR.XZ", hint: "small · slower" },
  { value: "tar.zst", label: "TAR.ZST", hint: "fast and small" },
  { value: "tar", label: "TAR", hint: "no compression", more: true },
  { value: "tar.bz2", label: "TAR.BZ2", hint: "for older systems", more: true },
  { value: "gz", label: "GZ", hint: "compresses one file", more: true },
  { value: "bz2", label: "BZ2", hint: "compresses one file", more: true },
  { value: "xz", label: "XZ", hint: "compresses one file", more: true },
  { value: "zst", label: "ZST", hint: "compresses one file", more: true }
]
var SINGLE_ARCHIVES = ["gz", "bz2", "xz", "zst"]
var ARCHIVE_MODES = [
  { value: "create", label: "Create" },
  { value: "extract", label: "Extract" },
  { value: "convert", label: "Convert" }
]
var LEVELS = [
  { value: "fast", label: "Fast" },
  { value: "balanced", label: "Balanced" },
  { value: "maximum", label: "Maximum" }
]
var LEVEL_DETAILS = { fast: "quickest · larger files", balanced: "a good default",
                      maximum: "slowest · often only a little smaller" }

// Video: re-encode, or copy the encoded streams into another container.
var VIDEO_MODES = [
  { value: "convert", label: "Convert" },
  { value: "copy", label: "Copy streams" }
]
var VIDEO_CODECS = [
  { value: "h264", label: "H.264" },
  { value: "hevc", label: "H.265" }
]
var CODEC_TARGETS = ["mp4", "mkv", "mov"]   // containers that take a codec choice

var RESOLUTIONS = [
  { value: "original", label: "Original" },
  { value: "1080p", label: "1080p" },
  { value: "720p", label: "720p" },
  { value: "480p", label: "480p" }
]

var CATEGORIES = [
  { value: "image", label: "Images" },
  { value: "audio", label: "Audio" },
  { value: "video", label: "Video" },
  { value: "document", label: "Documents" },
  { value: "archive", label: "Archives" }
]

// Per-category wording and icons used by the views.
var CATEGORY_TEXT = {
  image: { icon: "images", fileIcon: "image", empty: "No images selected", browse: "Browse images", add: "Add images", detail: "PIXELS" },
  audio: { icon: "music", fileIcon: "music", empty: "No audio selected", browse: "Browse audio", add: "Add files", detail: "LENGTH" },
  video: { icon: "film", fileIcon: "film", empty: "No videos selected", browse: "Browse videos", add: "Add videos", detail: "VIDEO" },
  document: { icon: "document", fileIcon: "document", empty: "No documents selected", browse: "Browse documents",
              add: "Add documents", detail: "LENGTH" },
  archive: { icon: "archive", fileIcon: "zipBox", empty: "Nothing selected", browse: "Browse files",
             add: "Add files", detail: "CONTENTS" }
}

function categoryText(category, key) {
  return (CATEGORY_TEXT[category] || CATEGORY_TEXT.image)[key] || ""
}

var QUALITIES = [
  { value: "high", label: "High" },
  { value: "balanced", label: "Balanced" },
  { value: "small", label: "Small" }
]

// Lossless targets: presets don't apply, and passing --quality would only
// earn a `preset_not_applicable` warning from the CLI.
var LOSSLESS = ["png", "gif", "bmp", "ico", "flac", "wav", "aiff", "alac"]

// Input extensions `transmute-files convert` accepts (docs/CLI.md), by kind.
var IMAGE_EXTENSIONS = ["png", "jpg", "jpeg", "webp", "avif", "tif", "tiff", "gif", "heic", "heif", "bmp"]
var AUDIO_EXTENSIONS = ["mp3", "wav", "flac", "ogg", "oga", "m4a", "aac", "opus", "aiff", "aif"]
var VIDEO_EXTENSIONS = ["mp4", "m4v", "mkv", "mov", "webm", "avi", "mpg", "mpeg"]
var DOCUMENT_EXTENSIONS = ["pdf", "docx", "odt", "doc", "rtf", "md", "markdown", "txt", "html", "htm", "epub"]
var ARCHIVE_EXTENSIONS = ["zip", "7z", "tar", "tgz", "tbz2", "tbz", "txz", "tzst", "rar", "gz", "bz2", "xz", "zst"]
var COMPOUND_ARCHIVES = ["tar.gz", "tar.bz2", "tar.xz", "tar.zst"]
var INPUT_EXTENSIONS = IMAGE_EXTENSIONS.concat(AUDIO_EXTENSIONS, VIDEO_EXTENSIONS, DOCUMENT_EXTENSIONS, ARCHIVE_EXTENSIONS)

// The accepted input formats as the empty browse area lists them, one name
// per format (aliases such as JPG/TIF/AIF are left out). Kept in step with the
// extension lists above by tests/omarchy/test_model_js.py.
var INPUT_LABELS = {
  image: ["PNG", "JPEG", "WebP", "AVIF", "TIFF", "GIF", "HEIC", "BMP"],
  audio: ["MP3", "WAV", "FLAC", "OGG", "Opus", "AIFF", "M4A", "AAC"],
  video: ["MP4", "MKV", "MOV", "WebM", "AVI", "MPG"],
  document: ["PDF", "DOCX", "ODT", "DOC", "RTF", "MD", "TXT", "HTML", "EPUB"],
  archive: ["ZIP", "7Z", "TAR", "TAR.GZ", "TAR.BZ2", "TAR.XZ", "TAR.ZST", "RAR", "GZ", "BZ2", "XZ", "ZST"]
}
var DOCUMENT_LABEL_FORMATS = { PDF: "pdf", DOCX: "docx", ODT: "odt", DOC: "doc", RTF: "rtf", MD: "markdown",
                               TXT: "txt", HTML: "html", EPUB: "epub" }

// Documents list only the inputs this machine can convert (EPUB needs Pandoc).
// Archives depend on the mode: Create takes any files and folders.
function inputFormatsLabel(category, caps, mode) {
  if (category === "archive") {
    if (mode === "create") return "Any files and folders · they become one archive"
    var readable = caps && caps.archives ? caps.archives.extract : null
    return INPUT_LABELS.archive.filter(function(l) {
      var id = l.toLowerCase()
      if (mode === "convert" && SINGLE_ARCHIVES.indexOf(id) >= 0) return false
      return !readable || readable.indexOf(id) >= 0
    }).join(" · ")
  }
  var labels = INPUT_LABELS[category] || INPUT_LABELS.image
  if (category === "document" && caps && caps.docRoutes)
    labels = labels.filter(function(l) { return documentTargetsFrom(DOCUMENT_LABEL_FORMATS[l], caps).length > 0 })
  return labels.join(" · ")
}

var ALIASES = { jpg: "jpeg", tif: "tiff", heif: "heic", oga: "ogg", m4a: "aac", m4v: "mp4", aif: "aiff", mpg: "mpeg",
                md: "markdown", htm: "html", tgz: "tar.gz", tbz2: "tar.bz2", tbz: "tar.bz2", txz: "tar.xz",
                tzst: "tar.zst" }

// Plain-language preset descriptions for the dashboard (advanced details).
var PRESET_DETAILS = {
  mp3: { high: "VBR ≈245 kbit/s (LAME V0)", balanced: "VBR ≈190 kbit/s (LAME V2)", small: "VBR ≈130 kbit/s (LAME V5)" },
  aac: { high: "≈256 kbit/s", balanced: "≈192 kbit/s", small: "≈128 kbit/s" },
  ogg: { high: "Vorbis q8 ≈256 kbit/s", balanced: "Vorbis q5 ≈160 kbit/s", small: "Vorbis q3 ≈112 kbit/s" },
  opus: { high: "≈192 kbit/s", balanced: "≈128 kbit/s", small: "≈96 kbit/s" },
  jpeg: { high: "quality 92", balanced: "quality 82", small: "quality 65, 4:2:0" },
  webp: { high: "quality 90", balanced: "quality 80", small: "quality 60" },
  avif: { high: "quality 75", balanced: "quality 60", small: "quality 45" },
  tiff: { high: "LZW, lossless", balanced: "Zip, lossless", small: "Zip, lossless" }
}
var VIDEO_PRESET_DETAILS = {
  h264: { high: "H.264 CRF 19 · slow", balanced: "H.264 CRF 23", small: "H.264 CRF 28" },
  hevc: { high: "H.265 CRF 22", balanced: "H.265 CRF 26", small: "H.265 CRF 30" },
  webm: { high: "VP9 CQ 26", balanced: "VP9 CQ 32", small: "VP9 CQ 38" },
  gif: { high: "15 fps · ≤640 px", balanced: "12 fps · ≤480 px", small: "10 fps · ≤320 px" }
}

function presetDetail(target, quality, category, codec) {
  if (category === "video") {
    var key = target === "webm" ? "webm" : target === "gif" ? "gif" : codec === "hevc" ? "hevc" : "h264"
    return VIDEO_PRESET_DETAILS[key][quality] || ""
  }
  var t = PRESET_DETAILS[target]
  return t && t[quality] ? t[quality] : ""
}

function baseName(path) {
  var s = String(path || "")
  var i = s.lastIndexOf("/")
  return i >= 0 ? s.substring(i + 1) : s
}

function dirName(path) {
  var s = String(path || "")
  var i = s.lastIndexOf("/")
  if (i < 0) return ""
  return i === 0 ? "/" : s.substring(0, i)
}

function extensionOf(path) {
  var name = baseName(path)
  var i = name.lastIndexOf(".")
  return i > 0 ? name.substring(i + 1).toLowerCase() : ""
}

// "tar.gz" for "a.tar.gz" (two-part archive extensions first), else "".
function compoundExtensionOf(path) {
  var name = baseName(path).toLowerCase()
  for (var i = 0; i < COMPOUND_ARCHIVES.length; i++)
    if (name.length > COMPOUND_ARCHIVES[i].length + 1 && name.slice(-(COMPOUND_ARCHIVES[i].length + 1)) === "." + COMPOUND_ARCHIVES[i])
      return COMPOUND_ARCHIVES[i]
  return ""
}

// Canonical format of a path from its extension ("" when unknown).
function formatOf(path) {
  var compound = compoundExtensionOf(path)
  if (compound) return compound
  var ext = extensionOf(path)
  if (INPUT_EXTENSIONS.indexOf(ext) < 0) return ""
  return ALIASES[ext] || ext
}

// image | audio | video ("" when unknown)
function kindOf(path) {
  var ext = extensionOf(path)
  if (IMAGE_EXTENSIONS.indexOf(ext) >= 0) return "image"
  if (AUDIO_EXTENSIONS.indexOf(ext) >= 0) return "audio"
  if (VIDEO_EXTENSIONS.indexOf(ext) >= 0) return "video"
  if (DOCUMENT_EXTENSIONS.indexOf(ext) >= 0) return "document"
  if (ARCHIVE_EXTENSIONS.indexOf(ext) >= 0) return "archive"
  return ""
}

// Every target of a category that this machine can produce. `caps` comes from
// `transmute-files formats --outputs --json` (parseOutputs); null = not known
// yet, show everything. Copying streams (video) cannot make a GIF.
function targetList(category) {
  return category === "audio" ? AUDIO_TARGETS : category === "video" ? VIDEO_TARGETS
       : category === "document" ? DOCUMENT_TARGETS : category === "archive" ? ARCHIVE_TARGETS : TARGETS
}

function targetsFor(category, caps, mode) {
  var list = targetList(category)
  return list.filter(function(t) {
    if (category === "video" && mode === "copy" && t.value === "gif") return false
    if (category === "archive") {
      if (mode === "extract") return false                                  // no format to choose
      if (mode === "convert" && SINGLE_ARCHIVES.indexOf(t.value) >= 0) return false
      return !caps || !caps.archives || caps.archives.create.indexOf(t.value) >= 0
    }
    return !caps || caps.outputs[t.value] === true
  })
}

function isMoreTarget(target, category) {
  return targetsFor(category).some(function(t) { return t.value === target && t.more === true })
}

function moreTargets(category, caps, mode) {
  return targetsFor(category, caps, mode).filter(function(t) { return t.more === true })
}

// The FORMAT row: main targets, plus a "More" segment when there are extra
// formats; it carries the chosen extra format's name while one is selected.
function formatOptions(category, caps, mode, target) {
  var main = targetsFor(category, caps, mode).filter(function(t) { return t.more !== true })
  if (moreTargets(category, caps, mode).length === 0) return main
  return main.concat([{ value: "more", label: isMoreTarget(target, category) ? targetLabel(target) + " ›" : "More ›" }])
}

function formatValue(target, category) {
  return isMoreTarget(target, category) ? "more" : target
}

// Parse `formats --outputs --json`: { outputs: {id: true|false}, videoCodecs, copyStreams } or null.
function parseOutputs(stdout) {
  var d
  try { d = JSON.parse(String(stdout || "").trim().split("\n").pop()) } catch (e) { return null }
  if (!d || d.ok !== true || !d.result || !Array.isArray(d.result.outputs)) return null
  var outputs = {}
  for (var i = 0; i < d.result.outputs.length; i++) outputs[d.result.outputs[i].id] = d.result.outputs[i].verified === true
  var docs = d.result.documents && typeof d.result.documents === "object" ? d.result.documents : {}
  var routes = {}
  for (var src in (docs.routes || {}))
    if (Array.isArray(docs.routes[src])) routes[src] = docs.routes[src].map(String)
  var arc = d.result.archives && typeof d.result.archives === "object" ? d.result.archives : null
  return { outputs: outputs,
           archives: arc ? { create: (arc.create || []).map(String), extract: (arc.extract || []).map(String),
                             encrypt: Array.isArray(arc.encrypt) ? arc.encrypt.map(String) : [],
                             decrypt: Array.isArray(arc.decrypt) ? arc.decrypt.map(String) : null,
                             convert: arc.convert || {}, levels: (arc.levels || []).map(String),
                             missing: (arc.missing_tools || []).map(function(m) {
                               return { tool: String(m.tool || ""), package: String(m.package || "") } }) } : null,
           videoCodecs: Array.isArray(d.result.video_codecs) ? d.result.video_codecs.map(String) : [],
           copyStreams: d.result.copy_streams === true,
           docRoutes: routes,
           docMissing: Array.isArray(docs.missing_tools) ? docs.missing_tools.map(function(m) {
             return { tool: String(m.tool || ""), package: String(m.package || "") } }) : [] }
}

// ---- engine and setup (M6A) ----------------------------------------------------

// The engine JSON contract this plugin speaks; must equal
// transmute_files.ENGINE_API (checked by the tests).
var ENGINE_API = 1
var PLUGIN_ID = "io.github.neur0sp1cy.transmute.files"

// file:///a/b%20c/ -> /a/b c/ (Qt.resolvedUrl of the plugin folder).
function localPath(url) {
  var s = String(url || "")
  if (s.indexOf("file://") !== 0) return ""
  try { return decodeURIComponent(s.slice(7)) } catch (e) { return "" }
}

// Which engine to run. An explicit cliPath wins; empty (or the old default
// "transmute-files") means the engine bundled with the plugin when there is
// one, else `transmute-files` from PATH (development checkout).
// mode: bundled | custom | path
function resolveCli(setting, pluginDir, bundled) {
  var s = String(setting === undefined || setting === null ? "" : setting).trim()
  if (s !== "" && s !== "transmute-files") return { cli: s, mode: "custom" }
  if (bundled && pluginDir) return { cli: String(pluginDir).replace(/\/+$/, "") + "/" + bundled, mode: "bundled" }
  return { cli: "transmute-files", mode: "path" }
}

function doctorArgv(cli) { return [cli, "--json", "doctor"] }

var TOOL_NAMES = { magick: "ImageMagick", ffmpeg: "FFmpeg", ffprobe: "FFprobe", soffice: "LibreOffice",
                   pandoc: "Pandoc", pdftotext: "Poppler", pdfinfo: "Poppler", bsdtar: "bsdtar", "7z": "7-Zip" }
function toolName(t) { return TOOL_NAMES[t] || t }

function engineMissingHint(ctx) {
  if (ctx.mode === "bundled")
    return "The bundled engine runs with the system Python (3.11 or newer). If the plugin folder is incomplete, "
         + "reinstall it: omarchy plugin remove " + PLUGIN_ID + ", then add it again."
  if (ctx.mode === "custom") return "Check the cliPath widget setting, or clear it to use the engine bundled with the plugin."
  return "Set the cliPath widget setting to a transmute-files executable, or install the plugin's distribution build."
}

// Turn `transmute-files --json doctor` into the plugin's setup state.
// ctx: { cli, mode, pluginVersion }.
// state: ready | missing | incompatible | broken
function parseDoctor(stdout, stderr, exitCode, launchFailed, ctx) {
  ctx = ctx || {}
  if (launchFailed)
    return { state: "missing", title: "Conversion engine not found",
             message: "Could not run '" + (ctx.cli || "transmute-files") + "'.", hint: engineMissingHint(ctx), command: "" }
  var d = null
  try { d = JSON.parse(String(stdout || "").trim().split("\n").pop()) } catch (e) { d = null }
  if (d && d.ok === false && d.error && d.error.code === "python_unsupported")
    return { state: "missing", title: "Python is too old", message: String(d.error.message || ""),
             hint: "TRANSMUTE Files needs Python 3.11 or newer. Update the system:", command: "sudo pacman -Syu" }
  if (!d || typeof d.ok !== "boolean") {
    var tail = String(stderr || "").trim().split("\n").slice(-2).join(" ")
    return { state: "broken", title: "Conversion engine failed to start",
             message: "'" + (ctx.cli || "transmute-files") + "' exited with code " + exitCode + " without a result.",
             hint: tail, command: "" }
  }
  var r = d.ok && d.result && typeof d.result === "object" ? d.result : null
  if (d.ok && d.command === "doctor" && r && !r.engine)
    return { state: "incompatible", title: "Engine is older than this plugin",
             message: "This transmute-files predates the plugin's engine check (plugin needs engine API " + ENGINE_API + ").",
             hint: ctx.mode === "custom" ? "Clear the cliPath widget setting to use the engine bundled with the plugin."
                                          : "Use the engine bundled with the plugin.", command: "" }
  if (!r || !r.engine)
    return { state: "broken", title: "Conversion engine failed to start",
             message: d.error && d.error.message ? String(d.error.message) : "No engine report.", hint: "", command: "" }
  var e = r.engine
  var version = String(e.version || "")
  if (e.api !== ENGINE_API || (ctx.mode === "bundled" && ctx.pluginVersion && version !== ctx.pluginVersion))
    return { state: "incompatible", title: "Engine doesn't match this plugin",
             message: "Engine " + version + " (API " + e.api + "); this plugin "
                    + (ctx.pluginVersion ? ctx.pluginVersion + " " : "") + "needs engine API " + ENGINE_API + ".",
             hint: ctx.mode === "custom" ? "Clear the cliPath widget setting to use the engine bundled with the plugin, or update that engine."
                                          : "The plugin folder mixes two versions. Update it:",
             command: ctx.mode === "custom" ? "" : "omarchy plugin update " + PLUGIN_ID }
  var cats = {}
  var list = Array.isArray(r.categories) ? r.categories : []
  for (var i = 0; i < list.length; i++) {
    var c = list[i] || {}
    if (typeof c.id !== "string") continue
    var tool0 = Array.isArray(c.tools) && c.tools.length ? c.tools[0] || {} : {}
    cats[c.id] = { id: c.id, name: String(c.name || c.id), state: String(c.state || ""),
                   command: c.install_command ? String(c.install_command) : "",
                   update: c.update_command ? String(c.update_command) : "",
                   version: tool0.version ? String(tool0.version) : "",
                   abilities: c.abilities && typeof c.abilities === "object" ? c.abilities : null,
                   missing: (Array.isArray(c.tools) ? c.tools : []).filter(function(t) { return t && t.found !== true })
                              .map(function(t) { return { tool: String(t.name || ""), package: String(t.package || ""),
                                                          required: t.required === true } }) }
  }
  return { state: "ready", engine: { version: version, api: e.api, python: String(e.python || ""), bundled: e.bundled === true },
           categories: cats, installAll: r.install_all_command ? String(r.install_all_command) : "" }
}

// The engine-level problem to show instead of the Browse card, or null.
function engineNotice(setup) {
  if (!setup || setup.state === "ready" || setup.state === "checking") return null
  return { title: setup.title || "", message: setup.message || "", hint: setup.hint || "", command: setup.command || "" }
}

var SETUP_CATEGORY = { image: "images", audio: "media", video: "media", document: "documents", archive: "archives" }
var CATEGORY_NOUN = { image: "Images", audio: "Audio", video: "Video", document: "Documents", archive: "Archives" }

// Does this category have nothing usable here? Verified routes decide when
// known (`formats --outputs`); otherwise the doctor's tool inventory.
function categoryUnusable(setup, caps, category, mode) {
  if (caps) {
    if (category === "document") return !!caps.docRoutes && Object.keys(caps.docRoutes).length === 0
    if (category === "archive") return archivesUnavailable(caps, mode) !== ""
    return targetsFor(category, caps, category === "video" ? "convert" : mode).length === 0
  }
  var c = setup && setup.state === "ready" ? setup.categories[SETUP_CATEGORY[category]] : null
  return !!c && c.state === "missing"
}

// A missing backend for the active category, shown in its empty card only
// (so a category you never open never nags): { text, command } or null.
function categoryNotice(setup, caps, category, mode) {
  if (!setup || setup.state !== "ready" || !categoryUnusable(setup, caps, category, mode)) return null
  var c = setup.categories[SETUP_CATEGORY[category]] || null
  var required = c ? c.missing.filter(function(m) { return m.required }) : []
  var text = ""
  if (category === "document" && caps) text = documentsUnavailable(caps)
  else if (category === "archive" && caps) text = archivesUnavailable(caps, mode)
  if (text === "" && required.length > 0) {
    var names = [], pkgs = []
    required.forEach(function(m) {
      if (names.indexOf(toolName(m.tool)) < 0) names.push(toolName(m.tool))
      if (pkgs.indexOf(m.package) < 0) pkgs.push(m.package)
    })
    text = CATEGORY_NOUN[category] + " need" + (category === "audio" || category === "video" ? "s " : " ") + names.join(" and ")
         + " (Arch package " + pkgs.join(", ") + "). Other categories are unaffected."
  }
  if (text === "")
    text = CATEGORY_NOUN[category] + ": the tools were found but no format passed its checks here. "
         + "Run 'transmute-files doctor' and 'transmute-files formats --outputs' for details."
  return { text: text, command: required.length > 0 && c ? c.command : "" }
}

// Archives without 7-Zip: one quiet line (encryption is optional).
// 7-Zip found but too old for part of it (doctor's abilities): say which part.
function encryptionNote(setup, category, mode) {
  if (category !== "archive") return ""
  var c = setup && setup.state === "ready" ? setup.categories.encrypted : null
  if (!c) return ""
  var a = c.abilities
  var found = c.version ? "found " + c.version : "found an unknown version"
  if (a && a.create === true && a.open === false)
    return "Opening password-protected archives needs 7-Zip " + (a.open_needs || "25.01") + " or newer (" + found
         + "); creating encrypted ZIP and 7z works · " + (c.update || "sudo pacman -Syu")
  if (a && a.create === false)
    return "This 7-Zip (" + found + ") can't create or open encrypted archives here · " + (c.update || "sudo pacman -Syu")
  if (c.state !== "missing") return ""
  return "AES-256 encryption and password-protected archives need 7-Zip · " + (c.command || "sudo pacman -S --needed 7zip")
}

// ---- archives (M5) ---------------------------------------------------------------

function isSingleArchive(format) { return SINGLE_ARCHIVES.indexOf(format) >= 0 }

// COMPRESSION applies when creating/converting into a compressed format.
function levelApplies(target, mode, caps) {
  if (mode === "extract") return false
  if (caps && caps.archives) return caps.archives.levels.indexOf(target) >= 0
  return target !== "tar"
}

// The archive name field: creating a container (single-file formats keep the file's name).
function nameApplies(target, mode) { return mode === "create" && !isSingleArchive(target) }

function stemOf(name) {
  var i = name.lastIndexOf(".")
  return i > 0 ? name.substring(0, i) : name
}

// Same rule as the CLI: one item -> its name; several in one folder -> that
// folder's name; otherwise "Archive".
function defaultArchiveName(files) {
  files = files || []
  if (files.length === 0) return "Archive"
  if (files.length === 1) return files[0].kind === "folder" ? files[0].name : stemOf(files[0].name)
  var dir = dirName(files[0].path)
  for (var i = 1; i < files.length; i++) if (dirName(files[i].path) !== dir) return "Archive"
  return baseName(dir) || "Archive"
}

// Where a new archive goes: the chosen folder, else the inputs' common folder,
// else the first input's folder.
function archiveDestination(files, outputDir) {
  if (outputDir) return String(outputDir)
  if (!files || files.length === 0) return ""
  return dirName(files[0].path)
}

function archiveDestinationNote(files, outputDir) {
  if (outputDir || !files || files.length < 2) return ""
  var dir = dirName(files[0].path)
  for (var i = 1; i < files.length; i++) if (dirName(files[i].path) !== dir) return "folder of the first item"
  return "their common folder"
}

// Stem an archive extracts to ("photos" for photos.tar.gz, "report.txt" for report.txt.gz).
function archiveStem(path) {
  var name = baseName(path)
  var ext = compoundExtensionOf(path) || extensionOf(path)
  return ext && name.toLowerCase().slice(-(ext.length + 1)) === "." + ext ? name.slice(0, -(ext.length + 1)) : name
}

function archivesUnavailable(caps, mode) {
  if (!caps || !caps.archives) return ""
  var list = mode === "extract" ? caps.archives.extract : caps.archives.create
  if (list.length > 0) return ""
  var bsdtar = (caps.archives.missing || []).filter(function(m) { return m.tool === "bsdtar" })
  return "Archives need bsdtar" + (bsdtar.length && bsdtar[0].package ? " (Arch package " + bsdtar[0].package + ")" : "")
       + ". Images, audio, video and documents are unaffected."
}

// Create mode: the selected items make ONE archive; a single-file format
// takes exactly one file.
function archiveCreateProblem(files, target) {
  if (!isSingleArchive(target)) return ""
  if ((files || []).length > 1) return targetLabel(target) + " holds one file · use TAR." + targetLabel(target)
  if ((files || []).length === 1 && files[0].kind === "folder") return targetLabel(target) + " compresses a file, not a folder"
  return ""
}

function archiveSummary(m) {
  if (!m || m.error || !m.archive) return ""
  var a = m.archive
  if (a.encrypted) return "password-protected"
  if (a.files === null || a.files === undefined) return ""
  if (a.singleFile) return "one compressed file"
  return [plural(a.files, "file"), a.dirs ? plural(a.dirs, "folder") : "",
          typeof a.unpackedBytes === "number" ? formatBytes(a.unpackedBytes) + " unpacked" : ""]
    .filter(function(x) { return x !== "" }).join(" · ")
}

// ---- archive encryption (M5A) ----------------------------------------------------
// Passwords live only in the panel's memory for one run: they reach the CLI on
// its stdin (--secrets-stdin, a JSON object), never in argv, settings or logs.

var ENCRYPTIONS = [
  { value: "off", label: "Off" },
  { value: "aes256", label: "AES-256" }
]

// ENCRYPTION is offered when creating or converting into ZIP or 7z.
function encryptionApplies(target, mode, caps) {
  if (mode !== "create" && mode !== "convert") return false
  var list = caps && caps.archives && caps.archives.encrypt ? caps.archives.encrypt : ["zip", "7z"]
  return list.indexOf(target) >= 0
}

function encryptionHint(target) {
  return target === "7z" ? "contents and (optionally) file names are encrypted"
       : "contents are encrypted; file names stay readable"
}

// Why the primary action is disabled for the new archive's password, or "".
function newPasswordProblem(encrypting, target, password, confirm) {
  if (!encrypting) return ""
  if (!password) return "Enter a password for the new archive"
  if (password !== confirm) return "The passwords do not match"
  if (target === "zip" && /[^\x00-\x7f]/.test(password)) return "ZIP passwords must use ASCII characters · choose 7z"
  return ""
}

function isEncryptedArchive(m) {
  return !!(m && !m.error && m.archive && m.archive.encrypted)
}

// Password for one archive in this run: its own, else the batch password.
function passwordFor(path, perArchive, batchPassword) {
  var own = perArchive ? perArchive[path] : ""
  return own ? own : (batchPassword || "")
}

// The JSON for --secrets-stdin (only what is set), or "" when nothing is.
function secretsPayload(paths, media, perArchive, batchPassword, newPassword) {
  var out = {}
  var per = {}
  var any = false
  for (var i = 0; i < (paths || []).length; i++) {
    var own = perArchive ? perArchive[paths[i]] : ""
    if (own) { per[paths[i]] = own; any = true }
  }
  if (any) out.passwords = per
  if (batchPassword) out.password = batchPassword
  if (newPassword) out.new_password = newPassword
  return Object.keys(out).length ? JSON.stringify(out) : ""
}

function encryptionSummary(a) {
  if (!a) return "Unknown"
  if (!a.encrypted) return a.known === false ? "Unknown" : "No"
  return "Yes" + (a.method ? " · " + a.method : "") + (a.namesEncrypted ? " · names hidden" : "")
}

function buildArchiveArgv(cli, paths, opts) {
  opts = opts || {}
  if (!cli || !paths || paths.length === 0) return null
  var mode = opts.archiveMode
  var argv = [String(cli), "--json"]
  if (mode === "extract") argv.push("extract")
  else if (mode === "create" || mode === "convert") {
    if (!isValidTarget(opts.target) || categoryOf(opts.target) !== "archive") return null
    if (mode === "convert" && isSingleArchive(opts.target)) return null
    argv.push(mode === "create" ? "archive" : "convert", "--to", opts.target)
    if (opts.level && opts.target !== "tar") {
      if (LEVELS.map(function(l) { return l.value }).indexOf(opts.level) < 0) return null
      argv.push("--level", opts.level)
    }
    var name = String(opts.name || "").trim()
    if (mode === "create" && name && nameApplies(opts.target, mode)) {
      if (name.indexOf("/") >= 0) return null
      argv.push("--name", name)
    }
    if (opts.encrypt) {
      if (!encryptionApplies(opts.target, mode, null)) return null
      argv.push("--encrypt")
      if (opts.target === "7z" && opts.encryptNames === false) argv.push("--no-encrypt-names")
    }
    if (mode === "convert" && opts.allowUnencrypted && !opts.encrypt) argv.push("--allow-unencrypted")
  } else return null
  if (opts.secrets) argv.push("--secrets-stdin")   // passwords follow on stdin, never here
  if (opts.progress) argv.push("--progress")
  if (opts.outputDir) argv.push("--output-dir", String(opts.outputDir))
  argv.push("--")
  for (var i = 0; i < paths.length; i++) argv.push(String(paths[i]))
  return argv
}

function primaryLabel(category, mode, queued) {
  if (category === "archive") {
    if (mode === "create") return "Create archive"
    return (mode === "extract" ? "Extract " : "Convert ") + plural(queued, "archive")
  }
  return "Convert " + plural(queued, noun(category))
}

// ---- documents (M4) ------------------------------------------------------------

// Targets a document source converts to. With the probe's matrix when known;
// otherwise the declared rules: PDF extracts text only, everything else
// converts to the other document formats.
function documentTargetsFrom(format, caps) {
  if (caps && caps.docRoutes) return caps.docRoutes[format] || []
  if (format === "pdf") return ["txt"]
  return DOCUMENT_TARGETS.map(function(t) { return t.value }).filter(function(t) { return t !== format })
}

// What kind of conversion a document route is (shown in the inspector).
function conversionKind(format, target) {
  if (format === "pdf") return "Text extraction"
  if (target === "pdf") return "PDF export"
  return "Document conversion"
}

// The Documents category can convert nothing here: say which tools are missing.
function documentsUnavailable(caps) {
  if (!caps || !caps.docRoutes || Object.keys(caps.docRoutes).length > 0) return ""
  var lo = (caps.docMissing || []).filter(function(m) { return m.tool === "soffice" })
  return "Documents need LibreOffice" + (lo.length && lo[0].package ? " (Arch package " + lo[0].package + ")" : "")
       + ". Images, audio and video are unaffected."
}

function documentSummary(m) {
  if (!m || m.error) return ""
  var parts = []
  if (typeof m.pages === "number") parts.push(plural(m.pages, "page"))
  if (typeof m.words === "number") parts.push(plural(m.words, "word"))
  if (m.encrypted) parts.push("password-protected")
  return parts.join(" · ")
}

function videoModes(caps) {
  return !caps || caps.copyStreams ? VIDEO_MODES : VIDEO_MODES.slice(0, 1)
}

function videoCodecs(caps) {
  return VIDEO_CODECS.filter(function(c) { return !caps || caps.videoCodecs.indexOf(c.value) >= 0 })
}

// The codec choice applies when re-encoding into MP4, MKV or MOV, and only
// matters when this machine offers more than one codec.
function codecApplies(target, category, mode, caps) {
  return category === "video" && mode !== "copy" && CODEC_TARGETS.indexOf(target) >= 0 && videoCodecs(caps).length > 1
}

// The category a target belongs to: the GUI's category is the target's.
function categoryOf(target) {
  for (var i = 0; i < AUDIO_TARGETS.length; i++) if (AUDIO_TARGETS[i].value === target) return "audio"
  for (var j = 0; j < DOCUMENT_TARGETS.length; j++) if (DOCUMENT_TARGETS[j].value === target) return "document"
  for (var k = 0; k < ARCHIVE_TARGETS.length; k++) if (ARCHIVE_TARGETS[k].value === target) return "archive"
  return "image"
}

function defaultTarget(category) {
  return category === "audio" ? "mp3" : category === "video" ? "mp4" : category === "document" ? "pdf"
       : category === "archive" ? "zip" : "webp"
}

function targetHint(target, category, mode, codec) {
  if (category === "video" && mode === "copy")
    return "streams copied as they are · no quality loss · much faster"
  if (category === "video" && codec === "hevc" && CODEC_TARGETS.indexOf(target) >= 0)
    return "H.265 + AAC · smaller files · newer players"
  var list = category === "video" ? VIDEO_TARGETS : category === "document" ? DOCUMENT_TARGETS
           : category === "archive" ? ARCHIVE_TARGETS : AUDIO_TARGETS
  for (var i = 0; i < list.length; i++) if (list[i].value === target) return list[i].hint
  return ""
}

// Noun for counts in the current category ("3 images", "3 files", "3 videos").
function noun(category) {
  return category === "audio" ? "file" : category === "video" ? "video" : category === "document" ? "document"
       : category === "archive" ? "item" : "image"
}

function resolutionLabel(value) {
  for (var i = 0; i < RESOLUTIONS.length; i++) if (RESOLUTIONS[i].value === value) return RESOLUTIONS[i].label
  return "Original"
}

function isValidTarget(target) {
  var all = TARGETS.concat(AUDIO_TARGETS, VIDEO_TARGETS, DOCUMENT_TARGETS, ARCHIVE_TARGETS)
  for (var i = 0; i < all.length; i++) if (all[i].value === target) return true
  return false
}

function isValidQuality(quality) {
  for (var i = 0; i < QUALITIES.length; i++) if (QUALITIES[i].value === quality) return true
  return false
}

// Every video target (GIF included: frame rate and width) takes a preset,
// unless streams are copied (nothing is re-encoded).
function qualityApplies(target, category, mode) {
  if (category === "video") return mode !== "copy"
  if (category === "document" || category === "archive") return false   // archives: COMPRESSION instead
  return LOSSLESS.indexOf(target) < 0
}

// Merge newly picked paths into the queue. Unsupported files are returned
// in `rejected` with a reason instead of being dropped silently; duplicates
// are skipped quietly.
// `opts.archive`: files added in the Archives category (any file is an
// archive input; `opts.folders` marks picked folders). They show only there.
function addFiles(existing, paths, opts) {
  opts = opts || {}
  var files = (existing || []).slice()
  var seen = {}
  for (var i = 0; i < files.length; i++) seen[files[i].path] = true
  var rejected = []
  for (var j = 0; j < (paths || []).length; j++) {
    var p = String(paths[j] || "")
    if (seen[p]) {
      // Adding a file again brings it back to every category it belongs to.
      files = files.map(function(f) {
        if (f.path !== p) return f
        if (opts.archive) return copyFile(f, { hidden: {}, archiveInput: true })
        return f.hidden ? copyFile(f, { hidden: {} }) : f
      })
      continue
    }
    if (p === "") continue
    if (p.charAt(0) !== "/") {
      rejected.push({ path: p, name: baseName(p), reason: "not an absolute path" })
      continue
    }
    var clean = p.length > 1 && p.charAt(p.length - 1) === "/" ? p.replace(/\/+$/, "") : p
    if (opts.archive) {
      // Anything can go into an archive: files of any type and folders.
      seen[p] = true
      var kind = opts.folders ? "folder" : (kindOf(clean) || "other")
      files.push({ path: clean, name: baseName(clean), format: opts.folders ? "folder" : formatOf(clean),
                   kind: kind, size: opts.folders ? null : -1, archiveInput: true })
      continue
    }
    if (formatOf(p) === "") {
      var ext = extensionOf(p)
      rejected.push({ path: p, name: baseName(p),
                      reason: ext ? "." + ext + " files are not supported" : "no file extension" })
      continue
    }
    seen[p] = true
    files.push({ path: p, name: baseName(p), format: formatOf(p), kind: kindOf(p), size: -1 })
  }
  return { files: files, rejected: rejected }
}

function removeFile(files, path) {
  return (files || []).filter(function(f) { return f.path !== path })
}

// Apply `stat -L -c "%s %F" -- paths...` output (one "size type" line per
// path, same order; plain sizes are accepted too). A mismatch (a file
// vanished, so stat skipped it) leaves sizes unknown rather than attaching
// sizes to the wrong files. A directory (dropped into Archives) becomes a
// folder item with no size.
function applySizes(files, statStdout, paths) {
  var lines = String(statStdout || "").split("\n").filter(function(l) { return l !== "" })
  if (lines.length !== paths.length) return files
  var info = {}
  for (var i = 0; i < paths.length; i++) {
    var m = lines[i].trim().match(/^(\d+)(?:\s+(.*))?$/)
    if (m) info[paths[i]] = { size: parseInt(m[1], 10), type: m[2] || "" }
  }
  return files.map(function(f) {
    var x = info[f.path]
    if (x === undefined) return f
    if (x.type === "directory") return copyFile(f, { size: null, kind: "folder", format: "folder" })
    return copyFile(f, { size: x.size })
  })
}

// argv for `transmute-files convert`. Options come first and the paths after
// `--`, so a file named "-x.png" is never read as an option. Returns null for
// an invalid request (the UI disables Convert in that case anyway).
function buildConvertArgv(cli, paths, opts) {
  opts = opts || {}
  if (!cli || !paths || paths.length === 0) return null
  if (!isValidTarget(opts.target)) return null
  var argv = [String(cli), "--json", "convert", "--to", opts.target]
  var copy = opts.category === "video" && opts.videoMode === "copy"
  if (copy) {
    if (opts.target === "gif") return null
    argv.push("--copy-streams")
  }
  if (qualityApplies(opts.target, opts.category, opts.videoMode)) {
    if (!isValidQuality(opts.quality)) return null
    argv.push("--quality", opts.quality)
  }
  if (!copy && opts.category === "video" && opts.resolution && opts.resolution !== "original")
    argv.push("--resolution", String(opts.resolution))
  if (!copy && opts.category === "video" && opts.videoCodec === "hevc" && CODEC_TARGETS.indexOf(opts.target) >= 0)
    argv.push("--video-codec", "hevc")
  if (opts.progress) argv.push("--progress")
  if (opts.strip && opts.category !== "document") argv.push("--strip")   // no metadata option for documents
  if (opts.outputDir) argv.push("--output-dir", String(opts.outputDir))
  argv.push("--")
  for (var i = 0; i < paths.length; i++) argv.push(String(paths[i]))
  return argv
}

function buildPickerArgv(picker, mode, category) {
  if (mode === "directory")
    return [picker, "--title", "TRANSMUTE: output folder", "--directory"]
  if (category === "audio")
    return [picker, "--title", "TRANSMUTE: add audio", "--multiple",
            "--extensions", AUDIO_EXTENSIONS.concat(VIDEO_EXTENSIONS).join(" ")]
  if (category === "video")
    return [picker, "--title", "TRANSMUTE: add videos", "--multiple",
            "--extensions", VIDEO_EXTENSIONS.join(" ")]
  if (category === "document")
    return [picker, "--title", "TRANSMUTE: add documents", "--multiple",
            "--extensions", DOCUMENT_EXTENSIONS.join(" ")]
  if (mode === "folder")
    return [picker, "--title", "TRANSMUTE: add a folder to the archive", "--directory"]
  if (category === "archive" && mode === "files-any")
    return [picker, "--title", "TRANSMUTE: add files to the archive", "--multiple"]
  if (category === "archive")
    return [picker, "--title", "TRANSMUTE: add archives", "--multiple",
            "--extensions", ARCHIVE_EXTENSIONS.join(" ")]
  return [picker, "--title", "TRANSMUTE: add images", "--multiple",
          "--extensions", IMAGE_EXTENSIONS.join(" ")]
}

// omarchy-file-select: exit 0 + one path per line, 1 = nothing picked,
// anything else = the chooser itself failed.
function parsePickerOutput(stdout, exitCode) {
  if (exitCode === 1) return { status: "cancelled", paths: [], message: "" }
  if (exitCode !== 0) return { status: "failed", paths: [], message: "The file chooser could not be opened (exit " + exitCode + ")." }
  var paths = String(stdout || "").split("\n").filter(function(l) { return l !== "" })
  if (paths.length === 0) return { status: "cancelled", paths: [], message: "" }
  return { status: "picked", paths: paths, message: "" }
}

var ERROR_HINTS = {
  dependency_missing: "A required tool is missing. Run 'transmute-files doctor' to check ImageMagick.",
  capability_unavailable: "This conversion isn't available on this machine (for AVIF/HEIC, ImageMagick needs libheif).",
  stream_copy_incompatible: "That container can't hold these streams unchanged. Choose MKV, or Convert instead.",
  encrypted_document: "The document is password-protected. Save an unprotected copy and convert that.",
  no_extractable_text: "This PDF has no text layer (probably scanned pages). OCR isn't supported.",
  encrypted_archive: "The archive is password-protected and 7-Zip is not installed (pacman -S 7zip).",
  password_required: "This archive needs its password. Enter it and convert again.",
  incorrect_password: "The password does not open this archive. Check it and retry.",
  confirmation_required: "Encrypt the new archive, or confirm that it may be unencrypted.",
  unsafe_archive: "An entry would land outside its folder (or is a special file), so nothing was unpacked.",
  insufficient_space: "Not enough free space for the unpacked contents.",
  executable_changed: "A conversion tool changed while running. Try again.",
  invalid_input: "The file is damaged, or its content doesn't match its extension.",
  not_supported: "This conversion isn't supported.",
  file_access: "The file or output folder can't be read or written.",
  output_exists: "An output with that name already exists.",
  input_changed: "The file changed during conversion. Try again.",
  external_tool_failed: "The conversion tool failed on this file.",
  timeout: "The conversion took too long and was stopped.",
  verification_failed: "The converted file didn't pass validation, so it was discarded.",
  cancelled: "Cancelled. Nothing was written for this file.",
  launch_failed: "The conversion tool could not be started.",
  usage: "TRANSMUTE rejected the request.",
  internal_error: "TRANSMUTE hit an internal error."
}

function errorInfo(err) {
  if (!err || typeof err !== "object") return null
  var code = String(err.code || "internal_error")
  return {
    code: code,
    message: String(err.message || code),
    hint: err.hint ? String(err.hint) : (ERROR_HINTS[code] || "")
  }
}

function sizeChangePercent(inputBytes, outputBytes) {
  if (typeof inputBytes !== "number" || typeof outputBytes !== "number" || inputBytes <= 0) return null
  var change = Math.round((outputBytes - inputBytes) / inputBytes * 100)
  // A 99.6% smaller file is not "-100%": that would read as empty.
  if (change <= -100 && outputBytes > 0) change = -99
  return change
}

function formatPercent(change) {
  if (change === null || change === undefined) return ""
  if (change === 0) return "±0%"
  return (change < 0 ? "−" : "+") + Math.abs(change) + "%"
}

// Same units and rounding as the CLI's human output.
function formatBytes(n) {
  if (typeof n !== "number" || n < 0 || !isFinite(n)) return "—"
  var units = ["B", "KB", "MB", "GB"]
  var size = n
  for (var i = 0; i < units.length; i++) {
    if (size < 1024 || i === units.length - 1)
      return i === 0 ? Math.round(size) + " B" : size.toFixed(1) + " " + units[i]
    size /= 1024
  }
  return "—"
}

function normalizeJob(job) {
  job = job || {}
  var state = String(job.state || "failed")
  var input = String(job.input || "")
  var output = job.output ? String(job.output) : ""
  var inputBytes = typeof job.input_bytes === "number" ? job.input_bytes : null
  var outputBytes = typeof job.output_bytes === "number" ? job.output_bytes : null
  var warnings = (job.warnings || []).map(function(w) {
    return { code: String((w && w.code) || "warning"), message: String((w && w.message) || (w && w.code) || "warning") }
  })
  var error = errorInfo(job.error)
  if (!error && state === "not_started")
    error = { code: "not_started", message: "Not started", hint: "Cancelled before its turn. Nothing was written." }
  if (!error && state === "cancelled") error = errorInfo({ code: "cancelled", message: "Cancelled" })
  return {
    id: job.job ? String(job.job) : "",
    inputs: Array.isArray(job.inputs) ? job.inputs.map(String) : null,
    input: input,
    name: baseName(input),
    state: state,
    ok: state === "completed",
    output: output,
    outputName: job.output_name ? String(job.output_name) : "",
    outputDir: output ? dirName(output) : "",
    inputBytes: inputBytes,
    outputBytes: outputBytes,
    change: state === "completed" ? sizeChangePercent(inputBytes, outputBytes) : null,
    warnings: warnings,
    error: error
  }
}

function summarize(jobs) {
  var s = { total: jobs.length, completed: 0, failed: 0, cancelled: 0, not_started: 0, warnings: 0,
            inputBytes: 0, outputBytes: 0 }
  for (var i = 0; i < jobs.length; i++) {
    var j = jobs[i]
    if (j.state === "completed") {
      s.completed++
      if (j.inputBytes !== null && j.outputBytes !== null) {
        s.inputBytes += j.inputBytes
        s.outputBytes += j.outputBytes
      }
    } else if (j.state === "cancelled") s.cancelled++
    else if (j.state === "not_started") s.not_started++
    else s.failed++
    s.warnings += j.warnings.length
  }
  s.change = s.completed > 0 ? sizeChangePercent(s.inputBytes, s.outputBytes) : null
  return s
}

function plural(n, word) {
  return n + " " + word + (n === 1 ? "" : "s")
}

// Turn one finished `transmute-files --json convert` run into what the UI
// shows. The JSON envelope is the source of truth; the exit code is only
// used when there is no envelope. `launchFailed` means the process never
// started (Quickshell emits no `started`/`exited`, only running=false).
//
// status: success | partial | failed | cancelled | error
function parseConvertResult(stdout, stderr, exitCode, launchFailed, cli) {
  if (launchFailed) {
    return {
      status: "error", code: "cli_not_found", jobs: [], summary: summarize([]),
      title: "Conversion engine not found",
      message: "Could not run '" + (cli || "transmute-files") + "'.",
      hint: "Check the cliPath widget setting, or clear it to use the engine bundled with the plugin. "
          + "In a terminal, 'transmute-files doctor' reports what is installed."
    }
  }
  var envelope = null
  var raw = String(stdout || "").trim()
  if (raw !== "") {
    // The envelope is the last line; anything before it is not ours.
    var lines = raw.split("\n")
    try { envelope = JSON.parse(lines[lines.length - 1]) } catch (e) { envelope = null }
  }
  if (!envelope || typeof envelope !== "object" || typeof envelope.ok !== "boolean") {
    var tail = String(stderr || "").trim().split("\n").slice(-3).join("\n")
    return {
      status: exitCode === 130 ? "cancelled" : "error", code: exitCode === 130 ? "cancelled" : "no_result",
      jobs: [], summary: summarize([]),
      title: exitCode === 130 ? "Cancelled" : "Conversion failed unexpectedly",
      message: exitCode === 130 ? "The conversion was stopped." : "transmute-files exited with code " + exitCode + " without a result.",
      hint: tail
    }
  }

  var result = envelope.result && typeof envelope.result === "object" ? envelope.result : null
  var jobs = result && result.jobs ? result.jobs.map(normalizeJob) : []
  var summary = summarize(jobs)
  var top = errorInfo(envelope.error)

  if (envelope.ok) {
    return {
      status: "success", code: null, jobs: jobs, summary: summary,
      title: plural(summary.completed, "file") + " converted",
      message: summary.warnings > 0 ? plural(summary.warnings, "warning") : "",
      hint: ""
    }
  }
  if (top && top.code === "cancelled") {
    return {
      status: "cancelled", code: "cancelled", jobs: jobs, summary: summary,
      title: "Cancelled",
      message: summary.completed > 0 ? plural(summary.completed, "file") + " finished before cancelling" : "Nothing was written for unfinished files.",
      hint: ""
    }
  }
  if (jobs.length === 0) {
    // Request-level failure (usage, unknown format): no per-file results.
    return { status: "failed", code: top ? top.code : "internal_error", jobs: [], summary: summary,
             title: "Conversion not started", message: top ? top.message : "Unknown error",
             hint: top ? top.hint : "" }
  }
  if (summary.completed > 0) {
    return { status: "partial", code: top ? top.code : "batch_incomplete", jobs: jobs, summary: summary,
             title: summary.completed + " of " + summary.total + " converted",
             message: plural(summary.failed, "file") + " failed", hint: "" }
  }
  return { status: "failed", code: top ? top.code : "internal_error", jobs: jobs, summary: summary,
           title: jobs.length === 1 ? "Conversion failed" : "All " + jobs.length + " files failed",
           message: jobs.length === 1 && jobs[0].error ? jobs[0].error.message : (top ? top.message : ""),
           hint: jobs.length === 1 && jobs[0].error ? jobs[0].error.hint : "" }
}

// Folder for "Open folder", only when something was published: the chosen
// output directory, else the folder of the first published output.
function outputFolder(result, outputDir) {
  var jobs = (result && result.jobs) || []
  for (var i = 0; i < jobs.length; i++) {
    if (jobs[i].ok && jobs[i].outputDir) return outputDir ? String(outputDir) : jobs[i].outputDir
  }
  return ""
}

// Short source-format label for the ledger and inspector ("MD", not "MARKDOWN").
function formatLabel(format) {
  if (format === "folder") return "FOLDER"
  if (format === "") return "FILE"
  return format === "markdown" ? "MD" : String(format || "").toUpperCase()
}

function targetLabel(target) {
  var all = TARGETS.concat(AUDIO_TARGETS, VIDEO_TARGETS, DOCUMENT_TARGETS, ARCHIVE_TARGETS)
  for (var i = 0; i < all.length; i++) if (all[i].value === target) return all[i].label
  return String(target || "").toUpperCase()
}

// Bar icon: idle | busy | success | partial | failed
function barState(busy, result) {
  if (busy) return "busy"
  if (!result) return "idle"
  if (result.status === "success") return "success"
  if (result.status === "partial") return "partial"
  if (result.status === "cancelled") return "idle"
  return "failed"
}

// Nerd Font glyphs (JetBrainsMono Nerd Font, the Omarchy default).
var GLYPHS = {
  idle: "󰓡",     // nf-md-swap_horizontal  U+F04E1
  busy: "󰦖",     // nf-md-progress_clock   U+F0996 (spun while busy)
  success: "󰄬",  // nf-md-check            U+F012C
  partial: "󰀦",  // nf-md-alert            U+F0026
  failed: "󰀦"
}

function barGlyph(state) {
  return GLYPHS[state] || GLYPHS.idle
}

function barTooltip(state, result, queued) {
  if (state === "busy") return "TRANSMUTE: converting " + plural(queued, "file") + "…"
  if (result && state !== "idle") return "TRANSMUTE: " + result.title
  return "TRANSMUTE: convert images, audio, video and documents"
}

// Files that are already in the target format; the CLI refuses those
// (not_supported), so the UI says so before converting.
function countSameFormat(files, target) {
  var n = 0
  for (var i = 0; i < (files || []).length; i++) if (files[i].format === target) n++
  return n
}

// Local paths from drag-and-drop URLs. Only file:// URLs on this host are
// accepted; anything else is reported back as rejected.
function pathsFromUrls(urls) {
  var paths = []
  var rejected = []
  for (var i = 0; i < (urls || []).length; i++) {
    var u = String(urls[i] || "")
    var m = u.match(/^file:\/\/(localhost)?(\/[^?#]*)$/)
    if (!m) { rejected.push({ path: u, name: u, reason: "not a local file" }); continue }
    try { paths.push(decodeURIComponent(m[2])) }
    catch (e) { rejected.push({ path: u, name: u, reason: "unreadable file name" }) }
  }
  return { paths: paths, rejected: rejected }
}

// Nerd Font Material Design icons used by the views.
var ICON_CODES = {
  add: 0xF0415,        // plus
  close: 0xF0156,      // close
  expand: 0xF0293,     // fullscreen
  folder: 0xF0770,     // folder-open
  folderPick: 0xF024B, // folder
  image: 0xF021F,      // file-image
  images: 0xF02F9,     // image-multiple
  check: 0xF012C,      // check
  alert: 0xF0026,      // alert
  skip: 0xF0374,       // minus
  convert: 0xF04E1,    // swap-horizontal
  spinner: 0xF0996,    // progress-clock
  reset: 0xF0450,      // refresh
  dot: 0xF09DE,        // circle-small
  open: 0xF03CC,       // open-in-new
  file: 0xF0214,       // file
  retry: 0xF0453,      // reload
  music: 0xF075A,      // music-note
  film: 0xF0381,       // filmstrip
  videoFile: 0xF0FCE,  // file-video-outline
  musicFile: 0xF0223,  // file-music
  document: 0xF0219,   // file-document
  documents: 0xF0C7C,  // file-document-multiple
  pdfFile: 0xF0226,    // file-pdf-box
  archive: 0xF003C,    // archive
  zipBox: 0xF05C4,     // zip-box
  folderItem: 0xF024B, // folder
  lock: 0xF033E,       // lock
  lockOpen: 0xF0FC6,   // lock-open-variant
  clear: 0xF0A7A,      // trash-can-outline
  copy: 0xF018F,       // content-copy
  stop: 0xF04DB        // stop
}

function icon(name) {
  var cp = ICON_CODES[name]
  return cp ? String.fromCodePoint(cp) : ""
}

function stateIcon(state) {
  if (state === "completed") return icon("check")
  if (state === "cancelled" || state === "not_started") return icon("skip")
  return icon("alert")
}


// ===========================================================================
// Ledger: one row per queued file. Both views render these rows; nothing
// else holds per-file state. `results` maps a queued path to its normalized
// job (normalizeJob) from the last run that included it.
//
// row.status: queued | processing | completed | failed | skipped |
//             cancelled | not_started
// ===========================================================================

// Formats Qt can decode in the shell process (qt6-base + qt6-imageformats);
// AVIF/HEIC have no Qt plugin here and show a file-type card instead.
var PREVIEWABLE = ["png", "jpeg", "webp", "gif", "tiff", "bmp"]

function canPreview(format) {
  return PREVIEWABLE.indexOf(format) >= 0
}

// A file is skipped (never sent) when it is already in the target format or
// is the wrong kind for the target's category (images ↔ audio). Videos are
// audio sources (their audio track is extracted).
// `media` (optional, from applyMediaInfo) lets a file whose `info` showed
// no audio stream be skipped up front instead of failing in the run.
function skipNote(file, target, media, category, videoMode, caps) {
  if (!file) return ""
  var kind = file.kind || kindOf(file.path)
  var cat = category || categoryOf(target)
  if (cat === "archive") return archiveSkipNote(file, target, media, videoMode, caps)
  if (kind === "archive") return "archive · switch to Archives"
  if (kind === "document" && cat !== "document") return "document · switch to Documents"
  if (cat === "document" && kind !== "document") return "not a document"
  if (cat === "image" && kind !== "image") return (kind === "video" ? "video" : "audio") + " · switch to Audio"
  if (cat === "audio" && kind === "image") return "image · switch to Images"
  if (cat === "video" && kind !== "video") return "not a video"
  if (cat === "document") {
    if (file.format === target) return "already " + targetLabel(target)
    if (documentTargetsFrom(file.format, caps).indexOf(target) < 0)
      return file.format === "pdf" ? "PDF converts to TXT only"
           : documentTargetsFrom(file.format, caps).length === 0 ? targetLabel(file.format) + " not supported here"
           : "can't convert to " + targetLabel(target)
    var dm = media ? media[file.path] : null
    if (dm && !dm.error && dm.encrypted) return "password-protected"
    return ""
  }
  // Videos may be re-encoded to their own format (smaller, other size).
  if (file.format === target && cat !== "video") return "already " + targetLabel(target)
  // Copying streams into the container they're already in would only duplicate the file.
  if (file.format === target && cat === "video" && videoMode === "copy") return "already " + targetLabel(target)
  var m = media ? media[file.path] : null
  if (cat === "audio" && m && !m.error && m.audioStreams === 0) return "no audio track"
  if (cat === "video" && m && !m.error && m.video === false) return "no video track"
  return ""
}

// Archives: `mode` is create | extract | convert.
function archiveSkipNote(file, target, media, mode, caps) {
  var kind = file.kind || kindOf(file.path)
  if (mode === "create") return ""   // anything can be archived; see archiveCreateProblem
  if (kind !== "archive") return "not an archive"
  var a = media && media[file.path] && !media[file.path].error ? media[file.path].archive : null
  var decrypt = caps && caps.archives && caps.archives.decrypt ? caps.archives.decrypt : null
  if (a && a.encrypted && decrypt && decrypt.indexOf(file.format) < 0) return "password-protected · needs 7-Zip"
  if (a && a.encrypted && caps && caps.archives && !caps.archives.decrypt) return "password-protected"
  if (a && a.unsafe && a.unsafe.length > 0) return "unsafe archive"
  var readable = caps && caps.archives ? caps.archives.extract : null
  if (readable && readable.indexOf(file.format) < 0) return targetLabel(file.format) + " can't be read here"
  if (mode === "extract") return ""
  if (isSingleArchive(file.format)) return targetLabel(file.format) + " holds one file · extract it"
  if (file.format === target) return "already " + targetLabel(target)
  var conv = caps && caps.archives ? caps.archives.convert[file.format] : null
  if (conv && conv.indexOf(target) < 0 && !(a && a.encrypted)) return "can't convert to " + targetLabel(target)
  return ""
}

// Encrypted archives that cannot run yet in this recipe: no password, or an
// unconfirmed unencrypted output. `r`: { perArchive, batchPassword, encrypt,
// allowUnencrypted }. "" when the row can run.
function lockNote(file, media, mode, r) {
  if (mode === "create" || !isEncryptedArchive(media ? media[file.path] : null)) return ""
  r = r || {}
  if (!passwordFor(file.path, r.perArchive, r.batchPassword)) return "password needed"
  if (mode === "convert" && !r.encrypt && !r.allowUnencrypted) return "encrypted · confirm an unencrypted output"
  return ""
}

function isSkipped(file, target, media, category, videoMode, caps) {
  return skipNote(file, target, media, category, videoMode, caps) !== ""
}

function skipReason(target) {
  return "already " + targetLabel(target)
}

// Paths to hand to the CLI, in queue order. Skipped files are never sent.
//   "pending": rows without a result (the normal Convert; never re-converts)
//   "all":     every convertible row (the explicit Convert again)
//   "failed":  rows whose last result was not a success (Retry failed)
function pathsToConvert(files, results, target, mode, media, category, videoMode, caps, locks) {
  var out = []
  results = results || {}
  if (category === "archive" && videoMode === "create" && archiveCreateProblem(files, target) !== "") return out
  for (var i = 0; i < (files || []).length; i++) {
    var f = files[i]
    if (isSkipped(f, target, media, category, videoMode, caps)) continue
    if (category === "archive" && lockNote(f, media, videoMode, locks) !== "") continue
    var r = results[f.path]
    if (mode === "all") out.push(f.path)
    else if (mode === "failed") { if (r && !r.ok) out.push(f.path) }
    else if (!r) out.push(f.path)
  }
  return out
}

function copyResults(results, dropPaths) {
  var next = {}
  var drop = {}
  for (var i = 0; i < (dropPaths || []).length; i++) drop[dropPaths[i]] = true
  for (var k in (results || {})) if (!drop[k]) next[k] = results[k]
  return next
}

// A per-row entry for a run that produced no per-file result (CLI missing,
// no envelope, request-level error, or cancelled before reporting). The
// run's own code, message and hint are kept, not replaced.
function runLevelJob(path, parsed) {
  var cancelled = parsed.status === "cancelled"
  return {
    input: path, name: baseName(path), state: cancelled ? "cancelled" : "failed", ok: false,
    output: "", outputName: "", outputDir: "", inputBytes: null, outputBytes: null, change: null,
    warnings: [],
    error: { code: parsed.code || (cancelled ? "cancelled" : "internal_error"),
             message: parsed.message || parsed.title, hint: parsed.hint || "" }
  }
}

// Attach one CLI run to the paths it was given. Jobs come back in argv
// order, so they are matched by position: the CLI reports canonical paths,
// which differ from the picked path when symlinks are involved.
function mergeRun(results, paths, parsed) {
  var next = copyResults(results, [])
  var jobs = (parsed && parsed.jobs) || []
  // Archive creation: one job made from every path.
  var shared = jobs.length === 1 && jobs[0].inputs && jobs[0].inputs.length > 1 ? jobs[0] : null
  for (var i = 0; i < (paths || []).length; i++)
    next[paths[i]] = shared ? shared : i < jobs.length ? jobs[i] : runLevelJob(paths[i], parsed || {})
  return next
}

function ledgerRows(files, results, target, busy, runningPaths, media, category, videoMode, caps, locks) {
  // Creating an archive: every item goes into one output, so one problem
  // (a single-file format with several items) concerns them all.
  var createProblem = category === "archive" && videoMode === "create" ? archiveCreateProblem(files, target) : ""
  var running = {}
  for (var i = 0; i < (runningPaths || []).length; i++) running[runningPaths[i]] = true
  results = results || {}
  return (files || []).map(function(f) {
    // A row with a result keeps it (passwords are cleared after each run).
    var lock = category === "archive" && !results[f.path] ? lockNote(f, media, videoMode, locks) : ""
    var skipped = createProblem !== "" || lock !== "" || isSkipped(f, target, media, category, videoMode, caps)
    var inFlight = !!busy && !!running[f.path]
    var job = skipped || inFlight ? null : (results[f.path] || null)
    var status = skipped ? "skipped" : inFlight ? "processing" : job ? job.state : "queued"
    return { path: f.path, name: f.name, format: f.format, kind: f.kind || kindOf(f.path), size: f.size,
             status: status, job: job,
             encrypted: category === "archive" && isEncryptedArchive(media ? media[f.path] : null),
             note: createProblem || lock || (skipped ? skipNote(f, target, media, category, videoMode, caps) : "") }
  })
}

function ledgerTotals(rows) {
  var t = { total: 0, queued: 0, processing: 0, completed: 0, failed: 0, skipped: 0, cancelled: 0,
            warnings: 0, inputBytes: 0, outputBytes: 0, change: null, convertible: 0 }
  var counted = {}   // a job shared by several rows (archive creation) counts once
  for (var i = 0; i < (rows || []).length; i++) {
    var r = rows[i]
    var first = !(r.job && r.job.id && counted[r.job.id])
    if (r.job && r.job.id) counted[r.job.id] = true
    t.total++
    if (r.status === "queued") t.queued++
    else if (r.status === "processing") t.processing++
    else if (r.status === "completed") {
      t.completed++
      if (first && r.job && r.job.inputBytes !== null && r.job.outputBytes !== null) {
        t.inputBytes += r.job.inputBytes
        t.outputBytes += r.job.outputBytes
      }
    }
    else if (r.status === "skipped") t.skipped++
    else if (r.status === "cancelled" || r.status === "not_started") t.cancelled++
    else t.failed++
    if (r.job && first) t.warnings += r.job.warnings.length
  }
  t.convertible = t.total - t.skipped
  t.change = t.completed > 0 ? sizeChangePercent(t.inputBytes, t.outputBytes) : null
  return t
}

// empty | ready | busy | finished
function phase(rows, busy) {
  if (busy) return "busy"
  if (!rows || rows.length === 0) return "empty"
  var t = ledgerTotals(rows)
  if (t.queued > 0) return "ready"
  return t.completed + t.failed + t.cancelled > 0 ? "finished" : "ready"
}

// The one primary action for a state: browse | convert | cancel | open | retry | none
function primaryAction(ph, totals) {
  if (ph === "empty") return "browse"
  if (ph === "busy") return "cancel"
  if (ph === "ready") return totals.queued > 0 ? "convert" : "none"
  if (totals.completed > 0) return "open"
  if (totals.failed + totals.cancelled > 0) return "retry"
  return "none"
}

function statusLine(ph, totals, queuedBytes, category) {
  var word = noun(category)
  if (ph === "empty") return category === "audio" ? "No audio" : category === "video" ? "No videos"
                           : category === "document" ? "No documents" : category === "archive" ? "Nothing queued"
                           : "No images"
  if (ph === "busy") return "Converting " + plural(totals.processing, word) + "…"
  if (ph === "finished") {
    var attempted = totals.completed + totals.failed + totals.cancelled
    return totals.completed + " of " + attempted + " converted"
  }
  return plural(totals.total, word) + (queuedBytes > 0 ? " · " + formatBytes(queuedBytes) : "")
}

// Folder for "Open folder": only when something was published.
function outputFolderFor(rows, outputDir) {
  for (var i = 0; i < (rows || []).length; i++) {
    var j = rows[i].job
    if (rows[i].status === "completed" && j && j.outputDir) return outputDir ? String(outputDir) : j.outputDir
  }
  return ""
}

// Remove rows that were converted; their results go with them.
function removeConverted(files, results) {
  var done = []
  var keep = (files || []).filter(function(f) {
    var r = (results || {})[f.path]
    if (r && r.ok) { done.push(f.path); return false }
    return true
  })
  return { files: keep, results: copyResults(results, done) }
}

// One notice line for files that were refused (never a growing stack).
function rejectedNotice(rejected) {
  if (!rejected || rejected.length === 0) return ""
  if (rejected.length === 1) return "Not added: " + rejected[0].name + " (" + rejected[0].reason + ")"
  var names = rejected.slice(0, 3).map(function(r) { return r.name }).join(", ")
  return plural(rejected.length, "file") + " not added: " + names + (rejected.length > 3 ? ", …" : "")
}

// Pixel dimensions from one `file -b` description (header only, no decode):
// "PNG image data, 2400 x 1800, …", "… precision 8, 1200x900, …",
// "TIFF image data, …, width=1200, height=900, …". "" when unknown.
function parseDimensions(description) {
  var d = String(description || "")
  var w = d.match(/width=(\d+)/), h = d.match(/height=(\d+)/)
  if (w && h) return w[1] + "×" + h[1]
  var all = d.match(/\b\d+ ?x ?\d+\b/g)
  if (!all) return ""
  var last = all[all.length - 1].replace(/ /g, "").split("x")
  return last[0] === "1" && last[1] === "1" ? "" : last[0] + "×" + last[1]
}

// `file -b -L -- paths…` prints one line per path in order; a mismatch
// (a name containing a newline) leaves dimensions unknown.
function applyDimensions(dims, fileStdout, paths) {
  var next = {}
  for (var k in (dims || {})) next[k] = dims[k]
  var lines = String(fileStdout || "").split("\n").filter(function(l) { return l !== "" })
  if (lines.length !== (paths || []).length) return next
  for (var i = 0; i < paths.length; i++) next[paths[i]] = parseDimensions(lines[i])
  return next
}

// file:// URI with every path segment percent-encoded (also ' so the URI
// can sit inside a GVariant string literal).
function fileUri(path) {
  return "file://" + String(path).split("/").map(function(seg) {
    return encodeURIComponent(seg).replace(/'/g, "%27")
  }).join("/")
}

// Ask the file manager to show (select) an item: FileManager1.ShowItems.
function showItemsArgv(path) {
  return ["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
          "--object-path", "/org/freedesktop/FileManager1",
          "--method", "org.freedesktop.FileManager1.ShowItems", "['" + fileUri(path) + "']", ""]
}

function changeLabel(change) {
  if (change === null || change === undefined) return ""
  return formatPercent(change)
}


// ---- audio facts (M3A) -------------------------------------------------------

// Media facts from `transmute-files --json info -- paths…`, keyed by the
// path that was asked for. Unreadable files map to { error }.
function applyMediaInfo(info, stdout, paths) {
  var next = {}
  for (var k in (info || {})) next[k] = info[k]
  var env = null
  var raw = String(stdout || "").trim()
  if (raw === "") return next
  try { env = JSON.parse(raw.split("\n").pop()) } catch (e) { return next }
  var files = env && env.result && env.result.files ? env.result.files : []
  for (var i = 0; i < files.length; i++) {
    var f = files[i]
    var path = String(f.input || "")
    if ((paths || []).indexOf(path) < 0) continue
    if (f.error) { next[path] = { error: String(f.error.message || f.error.code || "unreadable") }; continue }
    if (f.archive) {
      var a = f.archive
      next[path] = { archive: { format: String(a.format || ""), singleFile: a.single_file === true,
                                files: typeof a.files === "number" ? a.files : null,
                                dirs: typeof a.dirs === "number" ? a.dirs : null,
                                unpackedBytes: typeof a.unpacked_bytes === "number" ? a.unpacked_bytes : null,
                                ratio: typeof a.ratio === "number" ? a.ratio : null, encrypted: a.encrypted === true,
                                topLevel: Array.isArray(a.top_level) ? a.top_level.map(String) : [],
                                entries: Array.isArray(a.entries) ? a.entries.slice(0, 12) : [],
                                entryCount: typeof a.entry_count === "number" ? a.entry_count : null,
                                unsafe: Array.isArray(a.unsafe) ? a.unsafe.map(String) : [],
                                method: a.encryption_method ? String(a.encryption_method) : "",
                                namesEncrypted: a.names_encrypted === true,
                                known: a.encryption_known !== false } }
      continue
    }
    if (f.document) {
      next[path] = { pages: typeof f.document.pages === "number" ? f.document.pages : null,
                     words: typeof f.document.words === "number" ? f.document.words : null,
                     encrypted: f.document.encrypted === true }
      continue
    }
    var m = f.media || {}
    var a = m.audio || {}
    next[path] = {
      duration: typeof m.duration_s === "number" ? m.duration_s : null,
      bitRate: typeof m.bit_rate === "number" ? m.bit_rate : (typeof a.bit_rate === "number" ? a.bit_rate : null),
      codec: a.codec || "",
      sampleRate: typeof a.sample_rate === "number" ? a.sample_rate : null,
      channels: typeof a.channels === "number" ? a.channels : null,
      bits: typeof a.bits === "number" ? a.bits : null,
      audioStreams: typeof m.audio_streams === "number" ? m.audio_streams : null,
      video: !!m.video,
      width: m.video_info && typeof m.video_info.width === "number" ? m.video_info.width : null,
      height: m.video_info && typeof m.video_info.height === "number" ? m.video_info.height : null,
      fps: m.video_info && typeof m.video_info.fps === "number" ? m.video_info.fps : null,
      videoCodec: m.video_info ? String(m.video_info.codec || "") : "",
      videoBitRate: m.video_info && typeof m.video_info.bit_rate === "number" ? m.video_info.bit_rate : null
    }
  }
  return next
}

function formatDuration(seconds) {
  if (typeof seconds !== "number" || !isFinite(seconds) || seconds < 0) return "—"
  var total = Math.round(seconds)
  var h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60
  var ss = (s < 10 ? "0" : "") + s
  if (h > 0) return h + ":" + (m < 10 ? "0" : "") + m + ":" + ss
  return m + ":" + ss
}

function formatBitrate(bps) {
  if (typeof bps !== "number" || bps <= 0) return ""
  return Math.round(bps / 1000) + " kbit/s"
}

function channelsLabel(n) {
  if (n === 1) return "Mono"
  if (n === 2) return "Stereo"
  if (n === 6) return "5.1"
  if (n === 8) return "7.1"
  return typeof n === "number" && n > 0 ? n + " ch" : ""
}

function formatSampleRate(hz) {
  return typeof hz === "number" && hz > 0 ? (hz / 1000) + " kHz" : ""
}

// One short line for the inspector: "3:45 · Stereo · 44.1 kHz · 192 kbit/s".
function audioSummary(m) {
  if (!m || m.error) return ""
  return [m.duration !== null ? formatDuration(m.duration) : "", channelsLabel(m.channels),
          formatSampleRate(m.sampleRate), formatBitrate(m.bitRate)].filter(function(x) { return x !== "" }).join(" · ")
}

function infoArgv(cli, paths) {
  return [String(cli), "--json", "info", "--"].concat(paths)
}

// ---- category-scoped queues --------------------------------------------------
// The queue holds every file; each category shows only its own: Images shows
// images, Audio shows audio files and videos (whose audio track it extracts).
// Files of an inactive category are kept, never dropped.

// Videos appear in both Audio (extraction) and Video, with separate results.
function inCategory(file, category) {
  var kind = (file && (file.kind || kindOf(file.path))) || ""
  if (file && file.hidden && file.hidden[category]) return false   // removed from this category only
  // Archive inputs added in the Archives category stay there; archives
  // themselves always belong to Archives.
  if (category === "archive") return kind === "archive" || !!(file && file.archiveInput)
  if (file && file.archiveInput) return false
  if (category === "audio") return kind === "audio" || kind === "video"
  if (category === "video") return kind === "video"
  if (category === "document") return kind === "document"
  return kind === "image"
}

function filesFor(files, category) {
  return (files || []).filter(function(f) { return inCategory(f, category) })
}

// Per-category results: { image: {path: job}, audio: {path: job} }.
function resultsFor(results, category) {
  return (results && results[category]) || {}
}

function withCategoryResults(results, category, catResults) {
  var next = {}
  for (var k in (results || {})) next[k] = results[k]
  next[category] = catResults
  return next
}

// Where newly added files went when some belong to another category, as one
// notice ("2 images added to Images · press C"), or "".
function otherCategoryNotice(added, category) {
  var other = (added || []).filter(function(f) { return !inCategory(f, category) })
  if (other.length === 0) return ""
  var images = other.filter(function(f) { return inCategory(f, "image") }).length
  var videos = other.filter(function(f) { return inCategory(f, "video") }).length
  var docs = other.filter(function(f) { return inCategory(f, "document") }).length
  var arcs = other.filter(function(f) { return inCategory(f, "archive") }).length
  var audio = other.length - images - videos - docs - arcs
  var parts = []
  if (images > 0) parts.push(plural(images, "image") + " added to Images")
  if (audio > 0) parts.push(plural(audio, "audio file") + " added to Audio")
  if (videos > 0) parts.push(plural(videos, "video") + " added to " + (category === "audio" ? "Video" : "Video and Audio"))
  if (docs > 0) parts.push(plural(docs, "document") + " added to Documents")
  if (arcs > 0) parts.push(plural(arcs, "archive") + " added to Archives")
  return parts.join(" · ") + " · press C to switch"
}

// A row whose job was made from several items (archive creation): the row
// shows its own item; the archive's size belongs to the batch totals.
function isSharedJob(job) {
  return !!(job && job.inputs && job.inputs.length > 1)
}

// What the CONVERTED column shows: the real output size, never an estimate.
function convertedCell(row) {
  if (!row) return ""
  if (row.status === "completed" && isSharedJob(row.job)) return "in archive"
  if (row.status === "completed" && row.job) return formatBytes(row.job.outputBytes)
  if (row.status === "queued") return "pending"
  if (row.status === "processing")
    return typeof row.progress === "number" ? Math.floor(row.progress * 100) + "%" : row.waiting ? "waiting" : "…"
  return "—"
}

// The inspector's "Converted" line for each state.
function convertedDetail(row) {
  if (!row) return ""
  switch (row.status) {
  case "completed": return row.job ? formatBytes(row.job.outputBytes) + "  ·  " + changeLabel(row.job.change)
                                     + (row.job.change !== null && row.job.change > 0 ? " larger" : " smaller") : ""
  case "queued": return "Available after conversion"
  case "processing": return row.waiting ? "Waiting in this batch"
                          : typeof row.progress === "number" ? "Converting… " + Math.floor(row.progress * 100) + "%" : "Converting…"
  case "failed": return "No output · conversion failed"
  case "cancelled": return "No output · cancelled"
  case "not_started": return "No output · not run"
  case "skipped": return "Not converted · " + row.note
  default: return ""
  }
}


// ---- video facts and progress (M3B) ----------------------------------------------

// "1080p" for standard short sides, else "W×H".
function sizeLabel(w, h) {
  if (typeof w !== "number" || typeof h !== "number") return ""
  var shortSide = Math.min(w, h)
  return [2160, 1440, 1080, 720, 576, 480, 360, 240].indexOf(shortSide) >= 0 ? shortSide + "p" : w + "×" + h
}

function formatFps(fps) {
  if (typeof fps !== "number" || fps <= 0) return ""
  return (Math.round(fps * 100) / 100) + " fps"
}

// Ledger detail for a video: "1080p · 0:12".
function videoDetail(m) {
  if (!m || m.error) return ""
  return [sizeLabel(m.width, m.height), m.duration !== null ? formatDuration(m.duration) : ""]
    .filter(function(x) { return x !== "" }).join(" · ")
}

// Inspector line: "1920×1080 · 30 fps · 0:12 · 6.5 Mbit/s".
function videoSummary(m) {
  if (!m || m.error) return ""
  var size = typeof m.width === "number" && typeof m.height === "number" ? m.width + "×" + m.height : ""
  return [size, formatFps(m.fps), m.duration !== null ? formatDuration(m.duration) : "", formatBitrate(m.bitRate)]
    .filter(function(x) { return x !== "" }).join(" · ")
}

// One `--progress` JSON line ({"event": "start"|"progress"|"file", ...}),
// or null for anything else (the final envelope).
function parseProgressLine(line) {
  var raw = String(line || "").trim()
  if (raw.indexOf('{"event"') !== 0) return null
  var e
  try { e = JSON.parse(raw) } catch (err) { return null }
  if (!e || typeof e.file !== "number") return null
  return {
    event: String(e.event || ""), file: e.file, total: typeof e.total === "number" ? e.total : null,
    fraction: typeof e.fraction === "number" ? Math.max(0, Math.min(1, e.fraction)) : null,
    outTime: typeof e.out_time_s === "number" ? e.out_time_s : null,
    state: e.state ? String(e.state) : ""
  }
}

// Mark the in-flight rows: the active one carries its progress, the ones
// not reached yet are waiting. Nothing is estimated for unknown durations.
function withProgress(rows, runningPaths, activeIndex, fraction) {
  return (rows || []).map(function(r) {
    if (r.status !== "processing") return r
    var i = (runningPaths || []).indexOf(r.path)
    var copy = {}
    for (var k in r) copy[k] = r[k]
    copy.active = i === activeIndex
    copy.waiting = activeIndex < 0 ? false : i > activeIndex
    copy.finishing = activeIndex >= 0 && i < activeIndex
    copy.progress = copy.active && typeof fraction === "number" ? fraction : null
    return copy
  })
}

// Header/footer line while converting: "Converting 2 of 5 · 42%".
function busyLine(count, activeIndex, fraction, outTime, category) {
  var word = noun(category)
  if (activeIndex < 0) return "Converting " + plural(count, word) + "…"
  var head = "Converting " + (activeIndex + 1) + " of " + count
  if (typeof fraction === "number") return head + " · " + Math.floor(fraction * 100) + "%"
  if (typeof outTime === "number") return head + " · " + formatDuration(outTime) + " done"
  return head + "…"
}

// Recipe editor fields in order (the popup's keyboard cursor walks these).
// `s` (optional): { target, videoMode, caps, moreShown } to include only the
// rows that are shown.
function editorFields(category, s) {
  s = s || {}
  var out = []
  if (category === "video" && videoModes(s.caps).length > 1) out.push("mode")
  out.push("format")
  if (s.moreShown && moreTargets(category, s.caps, s.videoMode).length > 0) out.push("more")
  if (codecApplies(s.target, category, s.videoMode, s.caps)) out.push("codec")
  if (category === "document") return out.concat(["output"])   // no quality or metadata options
  if (category === "archive") {
    var fields = ["mode"]
    if (s.archiveMode !== "extract") {
      fields.push("format")
      if (s.moreShown && moreTargets(category, s.caps, s.archiveMode).length > 0) fields.push("more")
      if (levelApplies(s.target, s.archiveMode, s.caps)) fields.push("level")
      if (nameApplies(s.target, s.archiveMode)) fields.push("name")
      if (encryptionApplies(s.target, s.archiveMode, s.caps)) fields.push("encryption")
    }
    return fields.concat(["output"])
  }
  if (category !== "video" || s.videoMode !== "copy") out.push("quality")
  if (category === "video" && s.videoMode !== "copy") out.push("resolution")
  return out.concat(["metadata", "output"])
}


function copyFile(f, changes) {
  var c = {}
  for (var k in f) c[k] = f[k]
  for (var j in (changes || {})) c[j] = changes[j]
  return c
}

// Remove files from one category. A file another category still shows (a
// video is in Audio and Video) is only hidden here; otherwise it leaves the
// queue. Returns the new queue.
function dropFromCategory(files, paths, category) {
  var drop = {}
  for (var i = 0; i < (paths || []).length; i++) drop[paths[i]] = true
  var cats = ["image", "audio", "video", "document", "archive"]
  var out = []
  for (var j = 0; j < (files || []).length; j++) {
    var f = files[j]
    if (!drop[f.path] || !inCategory(f, category)) { out.push(f); continue }
    var elsewhere = cats.some(function(c) { return c !== category && inCategory(f, c) })
    if (!elsewhere) continue
    var hidden = {}
    for (var h in (f.hidden || {})) hidden[h] = f.hidden[h]
    hidden[category] = true
    out.push(copyFile(f, { hidden: hidden }))
  }
  return out
}

// Finished-batch counts as explicit phrases, one per outcome that occurred:
// [{ kind: "converted"|"failed"|"skipped"|"cancelled", text }].
function totalsParts(t) {
  if (!t) return []
  var parts = []
  if (t.failed > 0) parts.push({ kind: "failed", text: t.failed + " failed" })
  if (t.skipped > 0) parts.push({ kind: "skipped", text: t.skipped + " skipped" })
  if (t.cancelled > 0) parts.push({ kind: "cancelled", text: t.cancelled + " not converted (cancelled)" })
  // "converted" leads when something was converted, or when it's all there is.
  if (t.completed > 0 || parts.length === 0) parts.unshift({ kind: "converted", text: t.completed + " converted" })
  return parts
}

// Widest descriptions in any category, so dashboard cells can be sized once
// and controls stay in the same place across Images, Audio and Video.
function longestHint() {
  return AUDIO_TARGETS.concat(VIDEO_TARGETS, DOCUMENT_TARGETS, ARCHIVE_TARGETS).map(function(t) { return t.hint })
    .reduce(function(a, b) { return b.length > a.length ? b : a }, "")
}

function longestPresetDetail() {
  var all = []
  for (var t in PRESET_DETAILS) for (var q in PRESET_DETAILS[t]) all.push(PRESET_DETAILS[t][q])
  for (var v in VIDEO_PRESET_DETAILS) for (var w in VIDEO_PRESET_DETAILS[v]) all.push(VIDEO_PRESET_DETAILS[v][w])
  return all.reduce(function(a, b) { return b.length > a.length ? b : a }, "")
}
