import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// The popup's content: title, recipe line (editor on click or E), the
// ledger or the Browse card, one status line, one action row. Everything
// reads Panel.qml's state; nothing here holds per-file data.
//
// Keys (ledger):  ↑↓/j k select · X/Del remove · ⏎ primary · A add ·
//                 C images/audio · E recipe · D dashboard · N new batch · R retry failed
// Keys (recipe):  ↑↓ row · ←→ value · ⏎ choose folder (Output) · Esc/E close
PanelKeyCatcher {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text
  property bool editorOpen: false
  property bool recipeIcons: false   // RecipeLine variant: icons beside each column
  property int editorRow: 0
  readonly property var fields: Model.editorFields(app.category, { target: app.target, videoMode: app.videoMode,
                                                                   archiveMode: app.archiveMode,
                                                                   caps: app.caps, moreShown: app.moreShown })
  readonly property string field: fields[Math.min(editorRow, fields.length - 1)]

  signal dismissRequested()
  signal dashboardRequested()

  implicitHeight: body.implicitHeight

  function toggleEditor() {
    if (app.busy) return
    editorOpen = !editorOpen
    editorRow = 0
  }

  function cycle(options, current, dx) {
    var values = options.map(function(o) { return typeof o === "object" ? o.value : o })
    var i = values.indexOf(current)
    return values[(i + dx + values.length) % values.length]
  }

  onMoveRequested: function(dx, dy) {
    if (editorOpen) {
      if (dy !== 0) editorRow = Math.max(0, Math.min(fields.length - 1, editorRow + dy))
      else if (field === "mode" && app.category === "archive") app.setArchiveMode(cycle(Model.ARCHIVE_MODES, app.archiveMode, dx))
      else if (field === "mode") app.setVideoMode(cycle(Model.videoModes(app.caps), app.videoMode, dx))
      else if (field === "format") app.setTarget(cycle(Model.targetsFor(app.category, app.caps, app.categoryMode), app.target, dx))
      else if (field === "more") app.setTarget(cycle(Model.moreTargets(app.category, app.caps, app.categoryMode), app.target, dx))
      else if (field === "level") app.setArchiveLevel(cycle(Model.LEVELS, app.archiveLevel, dx))
      else if (field === "codec") app.setVideoCodec(cycle(Model.videoCodecs(app.caps), app.videoCodec, dx))
      else if (field === "quality" && Model.qualityApplies(app.target, app.category, app.videoMode)) app.setQuality(cycle(Model.QUALITIES, app.quality, dx))
      else if (field === "resolution") app.setResolution(cycle(Model.RESOLUTIONS, app.resolution, dx))
      else if (field === "metadata") app.setStrip(!app.strip)
      return
    }
    if (dy !== 0) app.moveSelection(dy)
  }
  onReturnRequested: {
    if (editorOpen) {
      if (field === "output") app.pickOutputDir("panel")
      else editorOpen = false
      return
    }
    app.runPrimary()
  }
  onDeleteRequested: if (!editorOpen && app.selectedPath !== "") app.removeFile(app.selectedPath)
  onCloseRequested: editorOpen ? (editorOpen = false) : root.dismissRequested()
  onTextKey: function(text) {
    var t = text.toLowerCase()
    if (t === "e") toggleEditor()
    else if (editorOpen) return
    else if (t === "a") app.pickFiles("panel")
    else if (t === "c") app.cycleCategory()
    else if (t === "d") root.dashboardRequested()
    else if (t === "n" && app.phase === "finished") app.newBatch()
    else if (t === "r" && app.totals.failed + app.totals.cancelled > 0 && !app.busy) app.convert("failed")
  }

  Column {
    id: body
    width: parent.width
    spacing: Style.spacing.xxl

    Header {
      width: parent.width
      app: root.app
      fg: root.fg
      onExpandRequested: root.dashboardRequested()
    }

    Column {
      width: parent.width
      spacing: Style.spacing.md

      RecipeLine {
        width: parent.width
        app: root.app
        fg: root.fg
        open: root.editorOpen
        showIcons: root.recipeIcons
        enabled: !root.app.busy
        onToggled: root.toggleEditor()
      }

      RecipeEditor {
        visible: root.editorOpen
        width: parent.width
        leftPadding: Style.spacing.md
        app: root.app
        fg: root.fg
        cursorField: root.field
        origin: "panel"
      }
    }

    BrowseCard {
      visible: root.app.phase === "empty"
      width: parent.width
      app: root.app
      fg: root.fg
      origin: "panel"
    }

    Ledger {
      visible: root.app.phase !== "empty"
      width: parent.width
      app: root.app
      fg: root.fg
      maxRows: 6
    }

    FooterStatus {
      visible: root.app.phase !== "empty" || root.app.notice !== ""
      width: parent.width
      app: root.app
      fg: root.fg
    }

    ActionBar {
      visible: root.app.phase !== "empty"
      width: parent.width
      app: root.app
      fg: root.fg
    }
  }
}
