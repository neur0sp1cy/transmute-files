import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// Batch totals on one line: counts on the left, total size change with a
// single meter on the right (once something was converted).
Item {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text

  readonly property var t: app.totals
  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.80)
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.62)

  implicitHeight: Style.spacing.controlHeight + Style.spacing.md

  component Stat: Row {
    property string value: ""
    property string label: ""
    property color tone: root.fg
    spacing: Style.spacing.sm
    Text {
      id: v
      textFormat: Text.PlainText
      text: parent.value
      color: parent.tone
      font.family: Style.font.family
      font.pixelSize: Style.font.heading
      font.bold: true
    }
    Text {
      anchors.baseline: v.baseline
      textFormat: Text.PlainText
      text: parent.label
      color: root.muted
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
  }

  Row {
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.space(26)
    Stat { visible: root.t.total > 0; value: String(root.t.total); label: root.t.total === 1 ? "file" : "files" }
    Stat { visible: root.t.queued > 0; value: String(root.t.queued); label: "to convert" }
    Stat { visible: root.t.processing > 0; value: String(root.t.processing); label: "converting"; tone: Commons.Color.accent }
    Stat { visible: root.t.completed > 0; value: String(root.t.completed); label: "converted" }
    Stat { visible: root.t.failed > 0; value: String(root.t.failed); label: "failed"; tone: Commons.Color.urgent }
    Stat { visible: root.t.skipped > 0; value: String(root.t.skipped); label: "skipped"; tone: root.dim }
    Stat { visible: root.t.cancelled > 0; value: String(root.t.cancelled); label: "cancelled"; tone: root.dim }
  }

  Row {
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.xxl

    Text {
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      text: root.t.completed > 0 ? Model.formatBytes(root.t.inputBytes) + "  →  " + Model.formatBytes(root.t.outputBytes)
          : root.app.queuedBytes > 0 ? Model.formatBytes(root.app.queuedBytes) + " queued" : ""
      color: root.muted
      font.family: Style.font.family
      font.pixelSize: Style.font.body
    }
    SizeMeter {
      visible: root.t.completed > 0
      anchors.verticalCenter: parent.verticalCenter
      width: Math.min(Style.space(200), root.width * 0.18)
      fg: root.fg
      ratio: root.t.inputBytes > 0 ? root.t.outputBytes / root.t.inputBytes : 0
    }
    Text {
      visible: root.t.completed > 0
      textFormat: Text.PlainText
      text: Model.changeLabel(root.t.change)
      color: root.fg
      font.family: Style.font.family
      font.pixelSize: Style.font.heading
      font.bold: true
    }
  }
}
