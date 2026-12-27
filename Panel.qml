import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model
import "EngineInfo.js" as EngineInfo

// TRANSMUTE Files: the single source of truth (queue, recipe, per-file
// results, selection, totals) plus the processes, the compact popup and the
// dashboard overlay. Both views only read this object and call its
// functions, so they always show the same state.
//
// External programs (all argv arrays, never a shell):
//   omarchy-file-select  native XDG-portal file chooser shipped by Omarchy
//   stat / file          sizes and pixel dimensions (headers only) for the queue
//   transmute-files info audio facts (duration, bitrate, channels) for audio/video
//   transmute-files      the conversion itself (`--json convert`); at start
//                        `--json doctor` (engine + backends) and `formats --outputs`
//   wl-copy              copy a setup command to the clipboard
//   gdbus / xdg-open     show a file in the file manager / open it
Panel {
  id: root
  moduleName: "io.github.neur0sp1cy.transmute.files"
  ipcTarget: "io.github.neur0sp1cy.transmute.files"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  // ---- configuration -------------------------------------------------------
  // The engine: the one bundled with the plugin (engine/bin/transmute-files),
  // unless the cliPath setting names another; see Model.resolveCli.
  readonly property string pluginDir: Model.localPath(Qt.resolvedUrl("."))
  readonly property var engineChoice: Model.resolveCli(setting("cliPath", ""), pluginDir, EngineInfo.bundled)
  readonly property string cliPath: engineChoice.cli
  onCliPathChanged: Qt.callLater(checkEngine)
  readonly property string omarchyPath: Quickshell.env("OMARCHY_PATH") || ""
  readonly property string pickerPath: omarchyPath !== "" ? omarchyPath + "/bin/omarchy-file-select" : "omarchy-file-select"

  // ---- state ---------------------------------------------------------------
  property var files: []            // every queued file [{path, name, format, kind, size}], all categories
  property var results: ({})        // category -> (path -> normalized job from the last run that included it)
  property var dims: ({})           // path -> "W×H" ("" when unknown), images
  property var media: ({})          // path -> Model.applyMediaInfo entry, audio/video sources and outputs
  property string target: "webp"
  property string quality: "balanced"
  property bool strip: false
  property string outputDir: ""     // "" = next to each original
  property string selectedPath: ""

  property bool busy: false
  property bool cancelRequested: false
  property var runningPaths: []     // paths handed to the running CLI
  property var lastRun: null        // Model.parseConvertResult(...) of the last run (bar icon)
  property bool resultSeen: true
  property bool dashboardShown: false

  property string notice: ""        // one notice at a time; a new one replaces it
  property string noticeKind: "info"

  // ---- derived (both views read these) --------------------------------------
  // Everything below works on the active category's own queue: the other
  // category's files and results are kept, just not shown.
  readonly property var visibleFiles: Model.filesFor(files, category)
  readonly property var catResults: Model.resultsFor(results, category)
  readonly property int otherCount: files.length - visibleFiles.length
  // Progress of the running batch (from `--progress` events): which file is
  // active and its real fraction (null when the duration is unknown).
  property int activeIndex: -1
  property var activeFraction: null
  property var activeOutTime: null
  readonly property string activeName: busy && activeIndex >= 0 && activeIndex < runningPaths.length
                                       ? Model.baseName(runningPaths[activeIndex]) : ""
  readonly property var rows: Model.withProgress(
    Model.ledgerRows(visibleFiles, catResults, target, busy, runningPaths, media, category, categoryMode, caps, locks),
    runningPaths, busy && runCategory === category ? activeIndex : -1, activeFraction)
  readonly property var totals: Model.ledgerTotals(rows)
  readonly property string phase: Model.phase(rows, busy)
  readonly property string primary: Model.primaryAction(phase, totals)
  readonly property real queuedBytes: {
    var total = 0
    for (var i = 0; i < visibleFiles.length; i++) if (visibleFiles[i].size >= 0) total += visibleFiles[i].size
    return total
  }
  // The category follows the target (images or audio); each category
  // remembers its own last target and preset.
  // Explicit: GIF is a target in both Images (ImageMagick) and Video (FFmpeg).
  property string category: "image"
  property var lastTarget: ({ image: "webp", audio: "mp3", video: "mp4", document: "pdf", archive: "zip" })
  property var lastQuality: ({ image: "balanced", audio: "balanced", video: "balanced" })
  property string resolution: "original"   // Video only: short-side limit, never upscales
  property string videoMode: "convert"     // Video only: "convert" (re-encode) or "copy" (copy streams)
  property string videoCodec: "h264"       // Video only: h264 | hevc, for MP4/MKV/MOV
  property bool moreFormats: false         // the "More" format row is open
  // Archives (M5): create one archive from the items, extract each archive,
  // or convert archives to another format. Name "" = the default name.
  property string archiveMode: "create"
  property string archiveLevel: "balanced"
  property string archiveName: ""
  // The mode that decides compatibility: archive mode, else the video mode.
  readonly property string categoryMode: category === "archive" ? archiveMode : videoMode
  readonly property string defaultArchiveName: Model.defaultArchiveName(visibleFiles)
  // Archive encryption (M5A). Passwords exist only here, in memory, for the
  // next run: they go to the CLI on stdin and are cleared after the run, on
  // cancel, and when the mode or category changes. Never in settings.
  property bool archiveEncrypt: false
  property bool encryptNames: true
  property string newPassword: ""
  property string newPasswordConfirm: ""
  property bool showPasswords: false
  property string batchPassword: ""
  property var archivePasswords: ({})        // path -> password, for this run only
  property bool allowUnencrypted: false
  readonly property bool encrypting: category === "archive" && archiveEncrypt
                                     && Model.encryptionApplies(target, archiveMode, caps)
  readonly property string passwordProblem: Model.newPasswordProblem(encrypting, target, newPassword, newPasswordConfirm)
  readonly property var locks: ({ perArchive: archivePasswords, batchPassword: batchPassword,
                                  encrypt: encrypting, allowUnencrypted: allowUnencrypted })
  readonly property bool hasEncryptedInputs: category === "archive" && archiveMode !== "create"
    && visibleFiles.some(function(f) { return Model.isEncryptedArchive(media[f.path]) })
  function clearPasswords() {
    newPassword = ""
    newPasswordConfirm = ""
    batchPassword = ""
    archivePasswords = ({})
    showPasswords = false
  }
  function setArchiveEncrypt(v) { if (busy || v === archiveEncrypt) return; archiveEncrypt = v; recipeChanged() }
  function setEncryptNames(v) { if (busy || v === encryptNames) return; encryptNames = v; recipeChanged() }
  function setAllowUnencrypted(v) { if (busy || v === allowUnencrypted) return; allowUnencrypted = v; recipeChanged() }
  function setArchivePassword(path, pw) {
    if (busy) return
    var next = Object.assign({}, archivePasswords)
    if (pw) next[path] = pw; else delete next[path]
    archivePasswords = next
  }
  readonly property bool moreShown: moreFormats || Model.isMoreTarget(target, category)
  // What this machine can produce (`formats --outputs`); null until known.
  property var caps: null
  property bool capsFailed: false   // the capability probe gave no answer (everything stays shown)
  // The engine and its backends (`doctor`): Model.parseDoctor state, or
  // { state: "checking" } until the first answer.
  property var setup: ({ state: "checking" })
  readonly property var engineProblem: Model.engineNotice(setup)
  readonly property string statusText: busy ? Model.busyLine(runningCount, activeIndex, activeFraction, activeOutTime, runCategory)
                                             : Model.statusLine(phase, totals, queuedBytes, category)
  readonly property string outputFolder: Model.outputFolderFor(rows, outputDir)
  readonly property var selectedRow: {
    for (var i = 0; i < rows.length; i++) if (rows[i].path === selectedPath) return rows[i]
    return null
  }
  // The dashboard inspector shows the selection, else the first file.
  readonly property var inspectedRow: selectedRow || (rows.length > 0 ? rows[0] : null)
  readonly property string barState: busy ? "busy" : (resultSeen ? "idle" : Model.barState(false, lastRun))
  readonly property int runningCount: runningPaths.length

  // Ledger detail column: pixel size for images, length for audio/video,
  // pages or words for documents.
  function detailFor(path, kind) {
    if (kind === "image") return dims[path] || ""
    if (kind === "document") return Model.documentSummary(media[path])
    if (kind === "archive") return Model.archiveSummary(media[path])
    if (kind === "folder") return "folder"
    if (category === "video") return Model.videoDetail(media[path])
    var m = media[path]
    return m && !m.error && m.duration !== null ? Model.formatDuration(m.duration) : ""
  }

  // ---- panel lifecycle (weather-panel contract) ------------------------------
  function open() { openFromHotkey() }
  function openFromHotkey() {
    if (dashboardShown) dashboardShown = false
    root.controller.show()
    markResultSeen()
  }
  function close() { root.controller.hide() }
  function toggle() { root.opened ? root.close() : root.openFromHotkey() }
  function switchPanel(direction) {
    if (root.bar && typeof root.bar.switchPanelFrom === "function")
      return root.bar.switchPanelFrom(root.barIdentity, direction)
    return false
  }

  function showDashboard() {
    root.close()
    dashboardShown = true
    markResultSeen()
  }
  function hideDashboard() { dashboardShown = false }
  function markResultSeen() { if (!busy) resultSeen = true }

  property string returnTo: "panel"
  function reopen() {
    if (returnTo === "dashboard") dashboardShown = true
    else root.openFromHotkey()
  }

  // ---- notices ----------------------------------------------------------------
  function setNotice(text, kind) {
    notice = text || ""
    noticeKind = kind || "info"
  }
  function dismissNotice() { notice = "" }

  // ---- recipe (any change invalidates finished results) -----------------------
  // Results describe the recipe they were made with; once the recipe changes
  // the rows go back to "queued" so nothing stale is shown or skipped.
  function recipeChanged() {
    if (busy) return
    results = Model.withCategoryResults(results, category, {})
    resultSeen = true
  }
  function setCatResults(r) { results = Model.withCategoryResults(results, category, r) }
  function setTarget(v) {
    if (v === "more") { if (!busy && !Model.isMoreTarget(target, category)) moreFormats = !moreFormats; return }
    if (busy || v === target || !Model.isValidTarget(v)) return
    target = v
    if (!Model.isMoreTarget(v, category)) moreFormats = false
    recipeChanged()
  }
  function setVideoMode(v) {
    if (busy || v === videoMode || (v !== "convert" && v !== "copy")) return
    videoMode = v
    if (v === "copy" && target === "gif") target = "mkv"   // a GIF can't be made by copying streams
    recipeChanged()
  }
  function setArchiveMode(v) {
    if (busy || v === archiveMode || ["create", "extract", "convert"].indexOf(v) < 0) return
    archiveMode = v
    clearPasswords()
    moreFormats = false
    if (v === "convert" && Model.isSingleArchive(target)) target = "zip"   // a GZ holds one file, not an archive
    recipeChanged()
  }
  function setArchiveLevel(v) {
    if (busy || v === archiveLevel || ["fast", "balanced", "maximum"].indexOf(v) < 0) return
    archiveLevel = v
    recipeChanged()
  }
  function setArchiveName(v) {
    var name = String(v || "").replace(/\//g, "").trim()
    if (busy || name === archiveName) return
    archiveName = name
    recipeChanged()
  }
  function setVideoCodec(v) { if (busy || v === videoCodec || (v !== "h264" && v !== "hevc")) return; videoCodec = v; recipeChanged() }
  // Drop choices this machine can't produce once its capabilities are known.
  function applyCaps(c) {
    caps = c
    if (!c) return
    var t = Object.assign({}, lastTarget)
    for (var k in t) if (k !== "archive" && c.outputs[t[k]] !== true) t[k] = Model.defaultTarget(k)
    lastTarget = t
    if (category !== "archive" && c.outputs[target] !== true) target = Model.defaultTarget(category)
    if (c.videoCodecs.indexOf(videoCodec) < 0) videoCodec = "h264"
    if (!c.copyStreams) videoMode = "convert"
  }
  // Switching category keeps both categories' files, results and selection.
  property var lastSelected: ({ image: "", audio: "", video: "" })
  function setCategory(c) {
    if (busy || c === category || ["image", "audio", "video", "document", "archive"].indexOf(c) < 0) return
    var t = Object.assign({}, lastTarget); t[category] = target; lastTarget = t
    var q = Object.assign({}, lastQuality); q[category] = quality; lastQuality = q
    var sel = Object.assign({}, lastSelected); sel[category] = selectedPath; lastSelected = sel
    notice = ""
    moreFormats = false
    clearPasswords()
    quality = lastQuality[c] || "balanced"
    target = lastTarget[c] || Model.defaultTarget(c)
    category = c
    var keep = lastSelected[c] || ""
    selectedPath = Model.filesFor(files, c).some(function(f) { return f.path === keep }) ? keep : ""
  }
  function cycleCategory() {
    setCategory(category === "image" ? "audio" : category === "audio" ? "video" : category === "video" ? "document"
              : category === "document" ? "archive" : "image")
  }
  function setQuality(v) { if (busy || v === quality || !Model.isValidQuality(v)) return; quality = v; recipeChanged() }
  function setStrip(v) { if (busy || v === strip) return; strip = v; recipeChanged() }
  function setResolution(v) { if (busy || v === resolution) return; resolution = v; recipeChanged() }
  function setOutputDir(v) { if (busy || v === outputDir) return; outputDir = v; recipeChanged() }

  // ---- selection --------------------------------------------------------------
  function select(path) { selectedPath = selectedPath === path ? "" : path }
  function moveSelection(delta) {
    if (rows.length === 0) return
    var i = -1
    for (var k = 0; k < rows.length; k++) if (rows[k].path === selectedPath) i = k
    i = i < 0 ? (delta > 0 ? 0 : rows.length - 1) : Math.max(0, Math.min(rows.length - 1, i + delta))
    selectedPath = rows[i].path
  }

  // ---- file picking -------------------------------------------------------
  // Both views are overlay-layer surfaces that would cover the portal
  // dialog, so they get out of the way first and come back afterwards.
  property string pickerMode: "files"
  property bool pickerLaunched: false
  property bool pickerPending: false

  // Archives, Create mode: any files (and folders via pickFolder); other
  // modes pick archives.
  function pickFiles(from) { startPicker(category === "archive" && archiveMode === "create" ? "files-any" : "files", from) }
  function pickFolder(from) { startPicker("folder", from) }
  function pickOutputDir(from) { startPicker("directory", from) }

  function startPicker(mode, from) {
    if (pickerProc.running || busy) return
    returnTo = from === "dashboard" ? "dashboard" : "panel"
    pickerMode = mode
    root.close()
    dashboardShown = false
    pickerLaunched = false
    pickerPending = true
    pickerProc.command = Model.buildPickerArgv(pickerPath, mode, category)
    pickerProc.running = true
  }

  function finishPicker(stdout, exitCode, launchFailed) {
    if (!pickerPending) return
    pickerPending = false
    if (launchFailed) {
      setNotice("The Omarchy file chooser (omarchy-file-select) could not be started.", "error")
    } else {
      var picked = Model.parsePickerOutput(stdout, exitCode)
      if (picked.status === "failed") setNotice(picked.message, "error")
      else if (picked.status === "picked" && pickerMode === "directory") setOutputDir(picked.paths[0])
      else if (picked.status === "picked" && pickerMode === "folder") addPaths(picked.paths, [], { folders: true })
      else if (picked.status === "picked") addPaths(picked.paths, [])
    }
    Qt.callLater(reopen)
  }

  function addPaths(paths, extraRejected, opts) {
    if (busy) return
    // In Archives' Create mode anything dropped or picked goes into the archive.
    var o = Object.assign({ archive: category === "archive" && archiveMode === "create" }, opts || {})
    if (o.folders) o.archive = true
    var merged = Model.addFiles(files, paths, o)
    var added = merged.files.slice(files.length)
    files = merged.files
    var rejected = merged.rejected.concat(extraRejected || [])
    // One notice: refused files (an error) win over "added to the other category".
    if (rejected.length > 0) setNotice(Model.rejectedNotice(rejected), "error")
    else setNotice(Model.otherCategoryNotice(added, category), "info")
    probeFiles()
  }

  function removeFile(path) {
    if (busy) return
    var idx = -1
    for (var i = 0; i < rows.length; i++) if (rows[i].path === path) idx = i
    files = Model.dropFromCategory(files, [path], category)
    setCatResults(Model.copyResults(catResults, [path]))
    if (selectedPath === path) selectedPath = rows.length > 0 ? rows[Math.min(idx, rows.length - 1)].path : ""
  }

  function newBatch() {
    if (busy) return
    // A new batch in this category only; other categories keep their files
    // (a video shared with Audio stays there).
    files = Model.dropFromCategory(files, visibleFiles.map(function(f) { return f.path }), category)
    setCatResults({})
    selectedPath = ""
    notice = ""
    lastRun = null
    resultSeen = true
  }

  function removeConverted() {
    if (busy) return
    var out = Model.removeConverted(visibleFiles, catResults)
    var kept = out.files.map(function(f) { return f.path })
    var gone = visibleFiles.map(function(f) { return f.path }).filter(function(p) { return kept.indexOf(p) < 0 })
    files = Model.dropFromCategory(files, gone, category)
    setCatResults(out.results)
    if (!selectedRow) selectedPath = ""
  }

  // Sizes for every new file; pixel dimensions (file -b, headers only) for
  // images; audio facts (transmute-files info) for audio and video.
  function probeFiles() {
    var fresh = files.filter(function(f) { return f.size < 0 })
    if (fresh.length > 0 && !statProc.running) {
      statProc.paths = fresh.map(function(f) { return f.path })
      statProc.command = ["stat", "-L", "-c", "%s %F", "--"].concat(statProc.paths)
      statProc.running = true
    }
    var images = files.filter(function(f) { return f.kind === "image" && dims[f.path] === undefined }).map(function(f) { return f.path })
    if (images.length > 0 && !fileProc.running) {
      fileProc.paths = images
      fileProc.command = ["file", "-b", "-L", "--"].concat(images)
      fileProc.running = true
    }
    requestMedia(files.filter(function(f) {
      return ["audio", "video", "document", "archive"].indexOf(f.kind) >= 0 && media[f.path] === undefined
    }).map(function(f) { return f.path }))
  }

  // One `info` process at a time; requests queue up behind it.
  property var mediaQueue: []
  function requestMedia(paths) {
    var want = paths.filter(function(p) { return media[p] === undefined && mediaQueue.indexOf(p) < 0 && infoProc.paths.indexOf(p) < 0 })
    if (want.length === 0) return
    mediaQueue = mediaQueue.concat(want)
    startMedia()
  }
  function startMedia() {
    if (infoProc.running || mediaQueue.length === 0) return
    infoProc.paths = mediaQueue
    mediaQueue = []
    infoProc.command = Model.infoArgv(cliPath, infoProc.paths)
    infoProc.infoLaunched = false
    infoProc.running = true
  }

  // ---- conversion -----------------------------------------------------------
  property bool convertLaunched: false
  property string runCategory: "image"    // the category whose run is in flight
  property bool convertPending: false

  // mode: "pending" (rows without a result), "all" (Convert again), "failed" (Retry)
  function convert(mode) {
    if (busy || pickerProc.running) return
    if (category === "archive" && passwordProblem !== "") { setNotice(passwordProblem, "error"); return }
    var paths = Model.pathsToConvert(visibleFiles, catResults, target, mode || "pending", media, category, categoryMode,
                                     caps, locks)
    if (paths.length === 0) return
    var secrets = category === "archive"
      ? Model.secretsPayload(paths, media, archivePasswords, archiveMode === "create" ? "" : batchPassword,
                             encrypting ? newPassword : "")
      : ""
    var argv = category === "archive"
      ? Model.buildArchiveArgv(cliPath, paths, { archiveMode: archiveMode, target: target, progress: true,
                                                 level: Model.levelApplies(target, archiveMode, caps) ? archiveLevel : "",
                                                 name: archiveName, outputDir: outputDir, encrypt: encrypting,
                                                 encryptNames: encryptNames, allowUnencrypted: allowUnencrypted,
                                                 secrets: secrets !== "" })
      : Model.buildConvertArgv(cliPath, paths,
                               { target: target, quality: quality, strip: strip, outputDir: outputDir,
                                 category: category, resolution: resolution, progress: true,
                                 videoMode: videoMode, videoCodec: videoCodec })
    if (!argv) return
    setCatResults(Model.copyResults(catResults, paths))
    runCategory = category
    notice = ""
    cancelRequested = false
    runningPaths = paths
    convertLaunched = false
    convertPending = true
    activeIndex = -1
    activeFraction = null
    activeOutTime = null
    convertEnvelope = ""
    busy = true
    resultSeen = false
    convertProc.secrets = secrets          // written to stdin once the process starts
    convertProc.stdinEnabled = secrets !== ""
    secrets = ""
    convertProc.command = argv
    convertProc.running = true
  }

  // SIGTERM is the CLI's documented cancel path: it stops the running
  // ImageMagick process group, publishes nothing for unfinished files, and
  // still prints its JSON envelope (exit 130).
  function cancel() {
    if (!busy || cancelRequested || !convertProc.running) return
    cancelRequested = true
    convertProc.signal(15)
  }

  function finishConvert(stdout, stderr, exitCode, launchFailed) {
    if (!convertPending) return
    convertPending = false
    convertProc.secrets = ""
    clearPasswords()   // passwords never outlive the run they were typed for
    var parsed = Model.parseConvertResult(stdout, stderr, exitCode, launchFailed, cliPath)
    results = Model.withCategoryResults(results, runCategory,
                                        Model.mergeRun(Model.resultsFor(results, runCategory), runningPaths, parsed))
    lastRun = parsed
    runningPaths = []
    activeIndex = -1
    activeFraction = null
    activeOutTime = null
    busy = false
    cancelRequested = false
    // Run-level problems (CLI missing, no result) explain themselves once.
    if (parsed.jobs.length === 0 && parsed.status !== "cancelled")
      setNotice(parsed.title + (parsed.hint ? ": " + parsed.hint : ""), "error")
    resultSeen = root.opened || dashboardShown
    if (parsed.status === "success" && !resultSeen) successFade.restart()
    // Audio facts of the new outputs, for the inspector's before/after.
    requestMedia(parsed.jobs.filter(function(j) { return j.ok && j.output && root.runCategory !== "image" })
                            .map(function(j) { return j.output }))
  }

  // The state-appropriate primary action (⏎ in both views).
  function runPrimary() {
    switch (primary) {
    case "browse": pickFiles(dashboardShown ? "dashboard" : "panel"); break
    case "convert": convert("pending"); break
    case "cancel": cancel(); break
    case "open": openOutputFolder(); break
    case "retry": convert("failed"); break
    }
  }

  Timer {
    id: successFade
    interval: 8000
    onTriggered: root.resultSeen = true
  }

  // ---- opening things -------------------------------------------------------
  // The views are overlays above normal windows, so they close first.
  function leaveForApp() {
    root.close()
    dashboardShown = false
  }
  function openOutputFolder() {
    if (!outputFolder) return
    leaveForApp()
    Quickshell.execDetached(["xdg-open", outputFolder])
  }
  function openFile(path) {
    if (!path) return
    leaveForApp()
    Quickshell.execDetached(["xdg-open", path])
  }
  // FileManager1.ShowItems selects the file; without a file manager that
  // implements it, fall back to opening the folder.
  function showInFolder(path) {
    if (!path || showProc.running) return
    leaveForApp()
    showProc.path = path
    showProc.launched = false
    showProc.command = Model.showItemsArgv(path)
    showProc.running = true
  }

  // ---- processes -------------------------------------------------------------
  // Quickshell emits neither `started` nor `exited` when an executable can't
  // be launched, only running -> false; that is how a missing CLI is told
  // apart from a CLI that ran and failed.
  // stdout is read line by line: `--progress` events while the batch runs,
  // then the final JSON envelope (the last line), which decides the results.
  property string convertEnvelope: ""
  function onConvertLine(line) {
    var e = Model.parseProgressLine(line)
    if (!e) { if (String(line).trim() !== "") convertEnvelope = String(line); return }
    if (e.event === "start") { activeIndex = e.file; activeFraction = null; activeOutTime = null }
    else if (e.event === "progress" && e.file === activeIndex) {
      if (e.fraction !== null) activeFraction = e.fraction
      if (e.outTime !== null) activeOutTime = e.outTime
    }
  }
  Process {
    id: convertProc
    stdout: SplitParser { onRead: function(data) { root.onConvertLine(data) } }
    stderr: StdioCollector { id: convertErr; waitForEnd: true }
    // Passwords for this run (JSON for --secrets-stdin): written once, then
    // dropped and stdin closed, so the CLI reads them and sees EOF.
    property string secrets: ""
    onStarted: {
      root.convertLaunched = true
      if (stdinEnabled) {
        write(secrets)
        secrets = ""
        stdinEnabled = false
      }
    }
    // Deferred one turn so the last stdout lines are delivered first.
    onExited: function(exitCode) { Qt.callLater(function() { root.finishConvert(root.convertEnvelope, convertErr.text, exitCode, false) }) }
    onRunningChanged: if (!running && !root.convertLaunched) root.finishConvert("", "", -1, true)
  }

  // Start-up (and "Check again"): first the engine itself (fast, only looks
  // tools up), then the verified capabilities. Nothing is installed.
  property bool recheckQueued: false   // "Check again" while a check is still running
  function checkEngine() {
    if (doctorProc.running || capsProc.running) { recheckQueued = true; return }
    recheckQueued = false
    doctorProc.launched = false
    doctorProc.command = Model.doctorArgv(cliPath)
    doctorProc.running = true
  }
  function finishDoctor(stdout, stderr, exitCode, launchFailed) {
    // The setting changed while the old engine was being checked: check the new one.
    if (doctorProc.command[0] !== cliPath) { Qt.callLater(checkEngine); return }
    setup = Model.parseDoctor(stdout, stderr, exitCode, launchFailed,
                              { cli: cliPath, mode: engineChoice.mode, pluginVersion: EngineInfo.version })
    if (setup.state !== "ready") { if (recheckQueued) Qt.callLater(checkEngine); return }
    capsProc.command = [cliPath, "--json", "formats", "--outputs"]
    capsProc.running = true
  }
  function copyText(text) {
    if (text) Quickshell.execDetached(["wl-copy", "--", text])
  }

  Process {
    id: doctorProc
    property bool launched: false
    stdout: StdioCollector { id: doctorOut; waitForEnd: true }
    stderr: StdioCollector { id: doctorErr; waitForEnd: true }
    onStarted: launched = true
    onExited: function(exitCode) { Qt.callLater(function() { root.finishDoctor(doctorOut.text, doctorErr.text, exitCode, false) }) }
    onRunningChanged: if (!running && !launched) root.finishDoctor("", "", -1, true)
  }

  Process {
    id: capsProc
    stdout: StdioCollector { id: capsOut; waitForEnd: true }
    onExited: {
      var c = Model.parseOutputs(capsOut.text)
      root.capsFailed = c === null
      root.applyCaps(c)
      if (root.recheckQueued) Qt.callLater(root.checkEngine)
    }
  }
  Component.onCompleted: checkEngine()

  Process {
    id: pickerProc
    stdout: StdioCollector { id: pickerOut; waitForEnd: true }
    onStarted: root.pickerLaunched = true
    onExited: function(exitCode) { root.finishPicker(pickerOut.text, exitCode, false) }
    onRunningChanged: if (!running && !root.pickerLaunched) root.finishPicker("", -1, true)
  }

  Process {
    id: statProc
    property var paths: []
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.files = Model.applySizes(root.files, text, statProc.paths)
    }
  }

  Process {
    id: fileProc
    property var paths: []
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.dims = Model.applyDimensions(root.dims, text, fileProc.paths)
    }
  }

  Process {
    id: infoProc
    property var paths: []
    stdout: StdioCollector { id: infoOut; waitForEnd: true }
    onExited: {
      root.media = Model.applyMediaInfo(root.media, infoOut.text, infoProc.paths)
      // Anything asked for but not answered (CLI missing) is marked unknown
      // so it isn't asked again in a loop.
      var m = Object.assign({}, root.media)
      for (var i = 0; i < infoProc.paths.length; i++) if (m[infoProc.paths[i]] === undefined) m[infoProc.paths[i]] = { error: "unknown" }
      root.media = m
      infoProc.paths = []
      Qt.callLater(root.startMedia)
    }
    onRunningChanged: if (!running && infoProc.paths.length > 0 && !infoLaunched) {
      var m = Object.assign({}, root.media)
      for (var i = 0; i < infoProc.paths.length; i++) m[infoProc.paths[i]] = { error: "unknown" }
      root.media = m
      infoProc.paths = []
    }
    property bool infoLaunched: false
    onStarted: infoLaunched = true
  }

  Process {
    id: showProc
    property string path: ""
    property bool launched: false
    onStarted: launched = true
    onExited: function(exitCode) { if (exitCode !== 0) Quickshell.execDetached(["xdg-open", Model.dirName(showProc.path)]) }
    onRunningChanged: if (!running && !launched) Quickshell.execDetached(["xdg-open", Model.dirName(showProc.path)])
  }

  ShellIpc {
    target: root.ipcTarget
    function open(): void { root.openFromHotkey() }
    function close(): void { root.close() }
    function show(): void { root.openFromHotkey() }
    function hide(): void { root.close() }
    function toggle(): void { root.toggle() }
    function dashboard(): void { root.showDashboard() }
  }

  // ---- dashboard -----------------------------------------------------------
  Dashboard {
    app: root
    shown: root.dashboardShown
  }

  // ---- compact popup ---------------------------------------------------------
  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(460))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: CompactView {
      anchors.fill: parent
      app: root
      onDismissRequested: root.close()
      onDashboardRequested: root.showDashboard()
      onTabRequested: function(direction) { root.switchPanel(direction) }
    }
  }
}
