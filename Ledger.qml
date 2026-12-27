import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// The file ledger: column header, one LedgerRow per queued file, and an
// overflow line. Rows come from app.rows (the single per-file model).
Column {
  id: root

  required property var app
  property bool wide: false
  property int maxRows: -1
  property color fg: Commons.Color.popups.text

  readonly property var rows: app.rows
  readonly property int shown: maxRows < 0 ? rows.length : Math.min(maxRows, rows.length)
  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.80)
  readonly property color hair: Qt.rgba(fg.r, fg.g, fg.b, 0.10)
  // Must match LedgerRow's columns.
  readonly property real sizeW: Style.space(70)
  readonly property real changeW: wide ? Style.space(132) : Style.space(80)
  readonly property real typeW: Style.space(48)
  readonly property real dimsW: Style.space(86)
  readonly property real resultW: wide ? Math.max(Style.space(120), Math.min(Style.space(260), width * 0.26)) : 0

  spacing: 0

  Item {
    width: parent.width
    height: Style.spacing.xxl + Style.spacing.md

    component Head: Text {
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      color: root.muted
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
      font.bold: true
      font.letterSpacing: 1
    }

    Head { x: Style.spacing.md + Style.space(16) + Style.spacing.lg; text: "FILE" }
    Row {
      anchors.right: parent.right
      anchors.rightMargin: Style.spacing.md
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.spacing.lg
      Head { visible: root.wide; width: root.typeW; text: "TYPE" }
      Head { visible: root.wide; width: root.dimsW; text: Model.categoryText(root.app.category, "detail") }
      Head { width: root.sizeW; horizontalAlignment: Text.AlignRight; text: "ORIGINAL" }
      // The real size of the converted file; never an estimate.
      Head { width: root.sizeW; horizontalAlignment: Text.AlignRight; text: "CONVERTED" }
      Head { width: root.changeW; horizontalAlignment: Text.AlignRight; text: "CHANGE" }
      Head { visible: root.wide; width: root.resultW; text: "RESULT" }
    }
  }

  Rectangle { width: parent.width; height: 1; color: root.hair }

  Repeater {
    model: root.rows.slice(0, root.shown)

    delegate: LedgerRow {
      required property var modelData
      width: root.width
      row: modelData
      wide: root.wide
      fg: root.fg
      selected: root.app.selectedPath === modelData.path
      removable: !root.app.busy
      dims: root.app.detailFor(modelData.path, modelData.kind)
      sizeW: root.sizeW
      changeW: root.changeW
      typeW: root.typeW
      dimsW: root.dimsW
      resultW: root.resultW
      onClicked: root.app.select(modelData.path)
      onRemoveRequested: root.app.removeFile(modelData.path)
    }
  }

  Rectangle { width: parent.width; height: 1; color: root.hair }

  Text {
    visible: root.shown < root.rows.length
    topPadding: Style.spacing.md
    leftPadding: Style.spacing.md
    textFormat: Text.PlainText
    text: "+ " + (root.rows.length - root.shown) + " more · D opens the dashboard"
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption

    TapHandler { onTapped: root.app.showDashboard() }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
  }
}
