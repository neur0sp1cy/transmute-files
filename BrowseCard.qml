import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// The only entry point while the queue is empty: the card and its Browse
// button both open the native file chooser. It is also where setup problems
// are explained (M6A): an engine that can't run replaces Browse; a missing
// backend for this category gets one line, its install command, Copy and
// Check again. Other categories never show it, so there is nothing to dismiss.
BorderSurface {
  id: root

  required property var app
  property string origin: "panel"
  property color fg: Commons.Color.popups.text
  readonly property var engine: app.engineProblem
  readonly property var missing: engine ? null : Model.categoryNotice(app.setup, app.caps, app.category, app.archiveMode)
  readonly property string command: engine ? engine.command : (missing ? missing.command : "")
  readonly property bool hot: mouse.containsMouse && !engine

  implicitHeight: column.implicitHeight + Style.spacing.huge * 2
  radius: Style.cornerRadius
  color: hot ? Style.hoverFillFor(fg, Commons.Color.accent) : Style.normalFillFor(fg, Commons.Color.accent)
  borderSpec: Border.controlSpec(hot ? "hover-cursor" : "normal", fg, Commons.Color.accent)
  Behavior on color { ColorAnimation { duration: Style.duration(120) } }

  MouseArea {
    id: mouse
    anchors.fill: parent
    hoverEnabled: true
    enabled: !root.engine
    cursorShape: Qt.PointingHandCursor
    onClicked: root.app.pickFiles(root.origin)
  }

  Column {
    id: column
    anchors.centerIn: parent
    spacing: Style.spacing.md

    Text {
      anchors.horizontalCenter: parent.horizontalCenter
      textFormat: Text.PlainText
      text: Model.icon(root.engine ? "alert" : Model.categoryText(root.app.category, "icon"))
      color: root.engine ? Commons.Color.urgent : root.hot ? Commons.Color.accent : Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.55)
      font.family: Style.font.family
      font.pixelSize: Style.font.display
    }
    Text {
      anchors.horizontalCenter: parent.horizontalCenter
      textFormat: Text.PlainText
      text: root.engine ? root.engine.title
          : root.app.category !== "archive" ? Model.categoryText(root.app.category, "empty")
          : root.app.archiveMode === "create" ? "Choose files and folders to pack" : "No archives selected"
      color: root.fg
      font.family: Style.font.family
      font.pixelSize: Style.font.subtitle
    }
    Text {
      // The engine problem: what failed and how to fix it.
      visible: !!root.engine
      width: Math.min(implicitWidth, root.width - Style.spacing.xxxl * 2)
      anchors.horizontalCenter: parent.horizontalCenter
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: root.engine ? [root.engine.message, root.engine.hint].filter(function(t) { return t }).join("\n") : ""
      color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.85)
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
    Text {
      visible: !root.engine
      width: Math.min(implicitWidth, root.width - Style.spacing.xxxl * 2)
      anchors.horizontalCenter: parent.horizontalCenter
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: Model.inputFormatsLabel(root.app.category, root.app.caps, root.app.archiveMode)
      color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.80)
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
    Text {
      visible: root.app.category === "audio" && !root.engine
      width: Math.min(implicitWidth, root.width - Style.spacing.xxxl * 2)
      anchors.horizontalCenter: parent.horizontalCenter
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "or the audio track of " + Model.inputFormatsLabel("video")
      color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.68)
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
    Text {
      // A missing backend for this category: say what is missing instead of failing per file.
      visible: text !== ""
      width: Math.min(implicitWidth, root.width - Style.spacing.xxxl * 2)
      anchors.horizontalCenter: parent.horizontalCenter
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: root.missing ? root.missing.text : ""
      color: Commons.Color.urgent
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
    Text {
      // The exact command; TRANSMUTE never runs it.
      visible: root.command !== ""
      width: Math.min(implicitWidth, root.width - Style.spacing.xxxl * 2)
      anchors.horizontalCenter: parent.horizontalCenter
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WrapAnywhere
      textFormat: Text.PlainText
      text: root.command
      color: root.fg
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
    Row {
      visible: root.command !== "" || !!root.engine || !!root.missing
      anchors.horizontalCenter: parent.horizontalCenter
      spacing: Style.spacing.md
      GhostButton {
        visible: root.command !== ""
        iconText: Model.icon("copy")
        text: "Copy command"
        tooltipText: "Copy it, then run it in a terminal"
        onClicked: root.app.copyText(root.command)
      }
      GhostButton {
        iconText: Model.icon("reset")
        text: "Check again"
        tooltipText: "Look for the engine and conversion tools again"
        onClicked: root.app.checkEngine()
      }
    }
    Text {
      // Optional extras and probe trouble: quiet, never in the way.
      visible: text !== ""
      width: Math.min(implicitWidth, root.width - Style.spacing.xxxl * 2)
      anchors.horizontalCenter: parent.horizontalCenter
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: root.engine ? ""
          : root.app.capsFailed ? "Couldn't check which formats work here, so all are shown."
          : Model.encryptionNote(root.app.setup, root.app.category, root.app.archiveMode)
      color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.92)
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
    Text {
      visible: root.app.otherCount > 0 && !root.engine
      anchors.horizontalCenter: parent.horizontalCenter
      textFormat: Text.PlainText
      text: Model.plural(root.app.otherCount, "file") + " in other categories · press C"
      color: Commons.Color.accent
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
    Item { width: 1; height: Style.spacing.xs }
    PrimaryButton {
      visible: !root.engine
      anchors.horizontalCenter: parent.horizontalCenter
      iconText: Model.icon("folder")
      text: root.app.category === "archive" && root.app.archiveMode !== "create" ? "Browse archives"
          : Model.categoryText(root.app.category, "browse")
      tooltipText: "Open the file chooser (A)"
      onClicked: root.app.pickFiles(root.origin)
    }
    GhostButton {
      // Archives, Create mode: a folder (with everything in it) can be packed too.
      visible: root.app.category === "archive" && root.app.archiveMode === "create" && !root.engine
      anchors.horizontalCenter: parent.horizontalCenter
      iconText: Model.icon("folderPick")
      text: "Add a folder"
      onClicked: root.app.pickFolder(root.origin)
    }
  }
}
