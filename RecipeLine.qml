import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// The recipe as four equal information columns, and the disclosure control
// for the editor below them:
//   [icon] FORMAT    [icon] QUALITY    [icon] METADATA    [icon] SAVE TO    ⌄
//          JPEG             Balanced          Keep               Originals
// The whole strip is one action (click, E, or ⏎/Space when focused; Esc
// closes); the columns are information only. Visuals follow the shell's
// Dropdown trigger (Style.controlFill + Border.controlSpec, same chevron).
// Long values elide inside their column; full values are in the tooltip,
// the accessible description and the expanded editor. `showIcons` adds a
// muted icon per column; icons drop out on their own when a column gets
// too narrow to hold one without crowding the text.
BorderSurface {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text
  property bool open: false
  property bool showIcons: false
  signal toggled()

  readonly property color accent: Commons.Color.accent
  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.78)
  readonly property bool hot: mouse.containsMouse
  readonly property bool focused: activeFocus
  readonly property string actionText: open ? "Hide conversion settings" : "Edit conversion settings"

  readonly property bool copying: app.category === "video" && app.videoMode === "copy"
  readonly property bool lossless: !copying && !Model.qualityApplies(app.target, app.category, app.videoMode)
  readonly property bool hevc: Model.codecApplies(app.target, app.category, app.videoMode, app.caps) && app.videoCodec === "hevc"
  readonly property string formatFull: Model.targetLabel(app.target) + (hevc ? " H.265" : "")
                                       + (app.encrypting ? " · AES" : "")
  readonly property string qualityFull: copying ? "Copy" : lossless ? "Lossless"
    : Model.QUALITIES.filter(function(q) { return q.value === app.quality })[0].label
  readonly property string outFull: app.outputDir !== "" ? app.outputDir : "Next to originals"
  // Documents have no quality or metadata options: FORMAT and SAVE TO only.
  readonly property bool isDocument: app.category === "document"
  readonly property var saveSection:
    ({ icon: 0xF0770, label: "SAVE TO",                                                 // folder-open
       value: app.outputDir !== "" ? Model.baseName(app.outputDir) + "/"
            : app.category === "archive" && app.archiveMode === "create" && app.visibleFiles.length > 0
              ? Model.baseName(Model.archiveDestination(app.visibleFiles, "")) + "/" : "Originals" })
  readonly property bool isArchive: app.category === "archive"
  readonly property string archiveModeLabel: Model.ARCHIVE_MODES.filter(function(m) { return m.value === app.archiveMode })[0].label
  readonly property bool archiveLevel: isArchive && Model.levelApplies(app.target, app.archiveMode, app.caps)
  readonly property var sections: isArchive
    ? [{ icon: 0xF003C, label: "MODE", value: archiveModeLabel }]                    // archive
      .concat(app.archiveMode !== "extract" ? [{ icon: 0xF05C4, label: "FORMAT", value: formatFull }] : [])
      .concat(archiveLevel ? [{ icon: 0xF029A, label: "COMPRESSION",
                                value: Model.LEVELS.filter(function(l) { return l.value === app.archiveLevel })[0].label }] : [])
      .concat([saveSection])
    : isDocument
    ? [{ icon: 0xF0219, label: "FORMAT", value: formatFull }, saveSection]          // file-document
    : [
    { icon: 0xF021F, label: "FORMAT", value: formatFull },                        // file-image
    { icon: 0xF029A, label: copying ? "MODE" : "QUALITY", value: qualityFull }    // gauge
  ].concat(app.category === "video" ? [{ icon: 0xF0381, label: "SIZE", value: copying ? "Original" : Model.resolutionLabel(app.resolution) }] : [])
   .concat([
    { icon: 0xF0316, label: "METADATA", value: app.strip ? "Strip" : "Keep" },    // label/tag
    saveSection
  ])
  readonly property string fullText: isArchive
    ? "Mode: " + archiveModeLabel + (app.archiveMode !== "extract" ? "\nFormat: " + formatFull : "")
      + (archiveLevel ? "\nCompression: " + app.archiveLevel : "") + "\nSave to: " + outFull
    : isDocument ? "Format: " + formatFull + "\nSave to: " + outFull : "Format: " + formatFull
    + (copying ? "\nMode: Copy streams (video and audio copied without re-encoding)" : "\nQuality: " + qualityFull)
    + (lossless ? " (presets don't apply)" : "")
    + (app.category === "video" && !copying ? "\nResolution: " + Model.resolutionLabel(app.resolution) + (app.resolution === "original" ? "" : " (never upscales)") : "")
    + "\nMetadata: " + (app.strip ? "Strip" : "Keep") + "\nSave to: " + outFull

  readonly property real pad: Style.spacing.xxl
  readonly property real cellWidth: Math.max(0, (width - pad * 2 - chevron.implicitWidth - Style.spacing.lg) / sections.length)
  readonly property real iconRoom: iconProbe.implicitWidth + Style.spacing.md
  // Icons only when a column still leaves room for its widest label.
  readonly property bool iconsShown: showIcons && cellWidth - iconRoom >= labelProbe.implicitWidth + Style.spacing.lg

  implicitHeight: Math.max(Style.spacing.controlHeight + Style.spacing.md,
                           labelProbe.implicitHeight + valueProbe.implicitHeight + Style.spacing.xxs + Style.spacing.lg * 2)
  radius: Style.cornerRadius > 0 ? Math.min(Style.cornerRadius, Style.space(6)) : 0
  color: mouse.pressed ? Style.pressedFillFor(fg, accent)
       : open && !hot && !focused ? Style.selectedFillFor(fg, accent)
       : Style.controlFill(focused, hot, fg, accent)
  borderSpec: Border.controlSpec(focused ? "focus" : hot ? "hover-cursor" : "normal", fg, accent)
  opacity: enabled ? 1 : 0.6
  Behavior on color { ColorAnimation { duration: Style.duration(120) } }

  activeFocusOnTab: enabled
  Keys.onPressed: function(event) {
    if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
      root.toggled(); event.accepted = true
    } else if (event.key === Qt.Key_Escape && root.open) {
      root.toggled(); event.accepted = true
    }
  }

  Accessible.role: Accessible.Button
  Accessible.name: actionText
  Accessible.description: fullText.replace(/\n/g, ", ")
  Accessible.onPressAction: root.toggled()

  component Label: Text {
    textFormat: Text.PlainText
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    font.bold: true
    font.letterSpacing: 1
    elide: Text.ElideRight
  }
  component Value: Text {
    textFormat: Text.PlainText
    color: root.fg
    font.family: Style.font.family
    font.pixelSize: Style.font.bodySmall
    font.weight: Font.DemiBold
    elide: Text.ElideRight
  }
  component Glyph: Text {
    textFormat: Text.PlainText
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.icon
  }

  // Measuring probes (never shown).
  Label { id: labelProbe; visible: false; text: "METADATA" }
  Value { id: valueProbe; visible: false; text: "Balanced" }
  Glyph { id: iconProbe; visible: false; text: String.fromCodePoint(0xF021F) }

  Row {
    anchors.left: parent.left
    anchors.leftMargin: root.pad
    anchors.verticalCenter: parent.verticalCenter

    Repeater {
      model: root.sections

      delegate: Item {
        required property var modelData
        width: root.cellWidth
        height: textColumn.implicitHeight

        Glyph {
          visible: root.iconsShown
          anchors.left: parent.left
          anchors.verticalCenter: parent.verticalCenter
          text: String.fromCodePoint(modelData.icon)
        }

        Column {
          id: textColumn
          anchors.left: parent.left
          anchors.leftMargin: root.iconsShown ? root.iconRoom : 0
          anchors.right: parent.right
          anchors.rightMargin: Style.spacing.lg
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.spacing.xxs

          Label { width: parent.width; text: modelData.label }
          Value { width: parent.width; text: modelData.value }
        }
      }
    }
  }

  // Disclosure chevron (the Dropdown glyph, nf-md-chevron_down), turned up when open.
  Text {
    id: chevron
    anchors.right: parent.right
    anchors.rightMargin: root.pad
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    text: String.fromCodePoint(0xF0140)
    color: root.hot || root.focused ? root.fg : Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.85)
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    rotation: root.open ? 180 : 0
    Behavior on rotation {
      enabled: !Style.reduceMotion
      NumberAnimation { duration: Style.duration(160); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut }
    }
  }

  MouseArea {
    id: mouse
    anchors.fill: parent
    hoverEnabled: true
    enabled: root.enabled
    cursorShape: Qt.PointingHandCursor
    onClicked: root.toggled()
  }

  PanelToolTip {
    visible: root.hot && root.enabled
    text: root.fullText + "\n\n" + root.actionText + " (click or E)"
    fontFamily: Style.font.family
  }
}
