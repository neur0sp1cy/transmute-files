import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// One file: status, name, original → output size, change. The same row is
// queued, processing and finished; results fill in where the dashes were.
// `wide` adds type, dimensions and the result text (dashboard).
Item {
  id: root

  required property var row
  property bool wide: false
  property bool selected: false
  property bool removable: true
  property string dims: ""
  property color fg: Commons.Color.popups.text
  // Column widths, shared with Ledger's header.
  property real sizeW: Style.space(70)
  property real changeW: wide ? Style.space(132) : Style.space(80)
  property real typeW: Style.space(48)
  property real dimsW: Style.space(86)
  property real resultW: Style.space(180)

  signal clicked()
  signal removeRequested()

  readonly property var job: row.job
  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.80)
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.62)
  readonly property bool hot: hover.hovered

  implicitHeight: Style.spacing.popupRowHeight

  Rectangle {
    anchors.fill: parent
    radius: Style.cornerRadius > 0 ? Math.min(Style.cornerRadius, Style.space(4)) : 0
    color: root.selected ? Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.10)
         : root.hot ? Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.05) : "transparent"
    border.width: root.selected ? 1 : 0
    border.color: Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.35)
  }

  MouseArea {
    anchors.fill: parent
    cursorShape: Qt.PointingHandCursor
    onClicked: root.clicked()
  }
  HoverHandler { id: hover }

  // Full name when the column had to shorten it (the popup has no inspector).
  PanelToolTip {
    visible: hover.hovered && nameText.truncated
    text: root.row.name
    fontFamily: Style.font.family
  }

  StatusGlyph {
    id: glyph
    x: Style.spacing.md
    width: Style.space(16)
    anchors.verticalCenter: parent.verticalCenter
    status: root.row.waiting ? "queued" : root.row.status
    fg: root.fg
  }

  Text {
    id: nameText
    anchors.left: glyph.right
    anchors.leftMargin: Style.spacing.lg
    anchors.right: cols.left
    anchors.rightMargin: Style.spacing.lg
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    text: (root.row.encrypted ? Model.icon("lock") + " " : "") + root.row.name   // lock: password-protected archive
    elide: Text.ElideMiddle
    color: root.row.status === "skipped" || root.row.status === "not_started" ? root.dim : root.fg
    font.family: Style.font.family
    font.pixelSize: Style.font.body
  }

  Row {
    id: cols
    anchors.right: parent.right
    anchors.rightMargin: Style.spacing.md
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.lg

    component Cell: Text {
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      color: root.muted
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
      elide: Text.ElideRight
    }

    Cell { visible: root.wide; width: root.typeW; text: Model.formatLabel(root.row.format); font.pixelSize: Style.font.caption }
    Cell { visible: root.wide; width: root.dimsW; text: root.dims || "—" }
    Cell {
      width: root.sizeW
      horizontalAlignment: Text.AlignRight
      text: Model.formatBytes(root.job && root.job.inputBytes !== null && !Model.isSharedJob(root.job)
                              ? root.job.inputBytes : root.row.size)
    }
    Cell {
      width: root.sizeW
      horizontalAlignment: Text.AlignRight
      text: Model.convertedCell(root.row)   // real size, "pending" before conversion, "—" without output
      color: root.row.status === "completed" ? root.fg : root.dim
    }

    // Change: meter + percentage, or the outcome word; the remove button
    // takes this slot on hover so it never costs a column.
    Item {
      width: root.changeW
      height: root.height

      readonly property bool showRemove: root.removable && root.hot && root.row.status !== "processing"

      // Active file: real progress (only when FFmpeg reports a fraction).
      SizeMeter {
        visible: !parent.showRemove && typeof root.row.progress === "number"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        fg: root.fg
        tone: Commons.Color.accent
        ratio: typeof root.row.progress === "number" ? root.row.progress : 0
      }
      SizeMeter {
        visible: !parent.showRemove && root.row.status === "completed" && !!root.job && root.job.change !== null
                 && !Model.isSharedJob(root.job)
        anchors.left: parent.left
        anchors.right: pct.left
        anchors.rightMargin: Style.spacing.md
        anchors.verticalCenter: parent.verticalCenter
        fg: root.fg
        ratio: root.job && root.job.inputBytes ? root.job.outputBytes / root.job.inputBytes : 0
      }
      Text {
        id: pct
        visible: !parent.showRemove
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.bold: root.row.status === "completed" || root.row.status === "failed"
        text: {
          switch (root.row.status) {
          case "completed": return root.job && !Model.isSharedJob(root.job) ? Model.changeLabel(root.job.change) : ""
          case "failed": return "failed"
          case "skipped": return "skip"
          case "cancelled": return "cancelled"
          case "not_started": return "not run"
          default: return ""
          }
        }
        color: root.row.status === "failed" ? Commons.Color.urgent
             : root.row.status === "completed" && root.job && root.job.change !== null && root.job.change > 0 ? root.muted
             : root.row.status === "completed" ? root.fg : root.dim
      }
      PanelActionButton {
        visible: parent.showRemove
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        foreground: root.muted
        hoverColor: Commons.Color.urgent
        iconText: Model.icon("close")
        fontSize: Style.font.bodySmall
        tooltipText: "Remove from queue (X)"
        onClicked: root.removeRequested()
      }
    }

    Cell {
      visible: root.wide
      width: root.resultW
      font.pixelSize: Style.font.caption
      text: root.row.status === "skipped" ? root.row.note
          : root.job && root.job.error ? root.job.error.message
          : root.row.status === "completed" && root.job ? root.job.outputName
            + (root.job.warnings.length > 0 ? "  · " + Model.plural(root.job.warnings.length, "warning") : "")
          : root.row.status === "processing" ? (root.row.waiting ? "" : "converting…") : ""
      color: root.row.status === "failed" ? Commons.Color.urgent : root.muted
    }
  }
}
