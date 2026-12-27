import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// One fixed-height status line under the ledger. It always shows exactly
// one thing, so notices never stack and the layout never jumps:
//   notice (dismissible) > selected row's error > run status > totals > hints
Item {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text
  property bool showHints: true

  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.80)
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.62)
  readonly property var sel: app.selectedRow
  readonly property bool selError: !!sel && !!sel.job && !!sel.job.error && sel.status !== "completed"
  readonly property string mode: app.notice !== "" ? "notice"
    : selError ? "error"
    : app.phase === "busy" ? "busy"
    : app.phase === "finished" ? "totals"
    : app.phase === "ready" && app.totals.queued === 0 ? "nothing"
    : app.totals.skipped > 0 ? "skipped"
    : "hints"

  implicitHeight: Math.max(Style.spacing.controlHeight - Style.spacing.sm, Style.font.body + Style.spacing.md)

  component Line: Text {
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    elide: Text.ElideRight
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.bodySmall
  }

  // notice / error / busy / nothing / skipped / hints
  Line {
    visible: root.mode !== "totals"
    anchors.left: parent.left
    anchors.leftMargin: Style.spacing.md
    anchors.right: dismiss.visible ? dismiss.left : parent.right
    anchors.rightMargin: Style.spacing.md
    color: root.mode === "notice" && root.app.noticeKind === "error" || root.mode === "error" ? Commons.Color.urgent : root.muted
    text: {
      switch (root.mode) {
      case "notice": return root.app.notice
      case "error": return root.sel.name + ": " + root.sel.job.error.message
                    + (root.sel.job.error.hint ? " · " + root.sel.job.error.hint : "")
      case "busy": return root.app.statusText + (root.app.activeName ? " · " + root.app.activeName : "")
      case "nothing": return "Nothing to convert: every file here is skipped (see each row)"
      case "skipped": return root.app.totals.skipped + " skipped (not converted with " + Model.targetLabel(root.app.target) + ")"
      default: return root.showHints ? "⏎ convert · A add · C type · E recipe · D dashboard" : ""
      }
    }
  }
  PanelActionButton {
    id: dismiss
    visible: root.mode === "notice"
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    foreground: root.muted
    iconText: Model.icon("close")
    fontSize: Style.font.bodySmall
    tooltipText: "Dismiss"
    onClicked: root.app.dismissNotice()
  }

  // totals after a run: "✓ 4 converted · ⚠ 1 failed · – 1 skipped", and the
  // real size change on the right when there's room for it.
  Row {
    id: totalsRow
    visible: root.mode === "totals"
    anchors.left: parent.left
    anchors.leftMargin: Style.spacing.md
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.md
    Repeater {
      model: Model.totalsParts(root.app.totals)
      delegate: Row {
        required property var modelData
        required property int index
        spacing: Style.spacing.md
        Line { visible: index > 0; text: "·"; color: root.dim }
        Line {
          text: Model.icon(modelData.kind === "converted" ? "check" : modelData.kind === "failed" ? "alert" : "skip")
                + " " + modelData.text
          color: modelData.kind === "converted" ? root.fg : modelData.kind === "failed" ? Commons.Color.urgent : root.dim
        }
      }
    }
  }
  Row {
    id: sizeRow
    visible: root.mode === "totals" && root.app.totals.completed > 0
    anchors.right: parent.right
    anchors.rightMargin: Style.spacing.md
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.lg
    // Sizes only when they fit beside the counts; the percentage always does.
    readonly property bool roomy: totalsRow.implicitWidth + sizes.implicitWidth + change.implicitWidth
                                  + Style.spacing.lg + Style.spacing.md * 4 <= root.width
    Line {
      id: sizes
      visible: sizeRow.roomy
      text: Model.formatBytes(root.app.totals.inputBytes) + " → " + Model.formatBytes(root.app.totals.outputBytes)
    }
    Line { id: change; text: Model.changeLabel(root.app.totals.change); color: root.fg; font.bold: true }
  }
}
