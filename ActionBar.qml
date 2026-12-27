import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Exactly one primary action for the current state (app.primary):
//   ready → Convert N   busy → Cancel   finished → Open folder (or Retry)
// Secondary actions are ghost buttons. `wide` (dashboard) adds the batch
// actions on the left. The bar has the same height in every state.
Item {
  id: root

  required property var app
  property bool wide: false
  property color fg: Commons.Color.popups.text

  readonly property string primary: app.primary
  readonly property string ph: app.phase
  // Narrow dashboards: batch actions show icons only (labels in tooltips).
  readonly property bool tight: wide && width < Style.space(1000)

  implicitHeight: primaryButton.implicitHeight

  Row {
    visible: root.wide
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.md
    GhostButton {
      enabled: !root.app.busy
      iconText: Model.icon("add")
      readonly property string label: Model.categoryText(root.app.category, "add")
      text: root.tight ? "" : label
      tooltipText: root.tight ? label + " (A)" : "A"
      onClicked: root.app.pickFiles("dashboard")
    }
    GhostButton {
      // Archives, Create mode: folders go into the archive too.
      visible: root.app.category === "archive" && root.app.archiveMode === "create"
      enabled: !root.app.busy
      iconText: Model.icon("folderPick")
      text: root.tight ? "" : "Add folder"
      tooltipText: root.tight ? "Add folder" : ""
      onClicked: root.app.pickFolder("dashboard")
    }
    GhostButton {
      enabled: !root.app.busy && root.app.totals.completed > 0
      iconText: Model.icon("check")
      text: root.tight ? "" : "Remove converted"
      tooltipText: root.tight ? "Remove converted" : ""
      onClicked: root.app.removeConverted()
    }
    GhostButton {
      enabled: !root.app.busy && root.app.totals.failed + root.app.totals.cancelled > 0
      iconText: Model.icon("retry")
      text: root.tight ? "" : "Retry failed"
      tooltipText: root.tight ? "Retry failed (R)" : "R"
      onClicked: root.app.convert("failed")
    }
  }

  Row {
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.md

    GhostButton {
      visible: !root.wide && root.ph === "ready"
      iconText: Model.icon("add")
      text: "Add"
      tooltipText: "A"
      onClicked: root.app.pickFiles("panel")
    }
    GhostButton {
      visible: root.ph === "finished"
      text: "New batch"
      tooltipText: "N"
      onClicked: root.app.newBatch()
    }
    GhostButton {
      visible: root.ph === "finished" && root.app.totals.convertible > 0
      text: "Convert again"
      tooltipText: "Converts every file again; existing outputs are kept (new names)"
      onClicked: root.app.convert("all")
    }
    GhostButton {
      visible: !root.wide && root.ph === "finished" && root.primary === "open" && root.app.totals.failed + root.app.totals.cancelled > 0
      iconText: Model.icon("retry")
      text: "Retry"
      tooltipText: "Retry failed (R)"
      onClicked: root.app.convert("failed")
    }

    PrimaryButton {
      id: primaryButton
      visible: root.primary !== "none" && root.primary !== "browse"
      tone: root.primary === "cancel" ? Commons.Color.urgent : Commons.Color.accent
      // A new archive's password must be complete before it can be created.
      enabled: root.primary === "cancel" ? !root.app.cancelRequested
             : !(root.primary === "convert" && root.app.category === "archive" && root.app.passwordProblem !== "")
      iconText: root.primary === "convert" ? Model.icon("convert")
              : root.primary === "cancel" ? Model.icon("stop")
              : root.primary === "open" ? Model.icon("folder")
              : Model.icon("retry")
      text: root.primary === "convert" ? Model.primaryLabel(root.app.category, root.app.archiveMode, root.app.totals.queued)
          : root.primary === "cancel" ? (root.app.cancelRequested ? "Cancelling…" : "Cancel")
          : root.primary === "open" ? "Open folder"
          : "Retry failed"
      tooltipText: root.primary === "cancel" ? "Stops the running conversion; nothing is written for unfinished files (⏎)" : "⏎"
      onClicked: root.app.runPrimary()
    }
  }
}
