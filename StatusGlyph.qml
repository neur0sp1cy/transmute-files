import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Model.js" as Model

// Row status at a glance. One colour rule for the whole plugin: success is
// plain text + ✓, failures use the theme's urgent colour, skipped and
// cancelled are dimmed. Accent is reserved for actions and selection.
Text {
  id: root

  property string status: "queued"
  property color fg: Commons.Color.popups.text

  textFormat: Text.PlainText
  font.family: Style.font.family
  font.pixelSize: Style.font.icon
  horizontalAlignment: Text.AlignHCenter
  text: status === "completed" ? Model.icon("check")
      : status === "failed" ? Model.icon("alert")
      : status === "processing" ? Model.icon("spinner")
      : status === "queued" ? Model.icon("dot")
      : Model.icon("skip")
  color: status === "failed" ? Commons.Color.urgent
       : status === "completed" ? fg
       : status === "processing" ? Commons.Color.accent
       : Qt.rgba(fg.r, fg.g, fg.b, 0.42)

  NumberAnimation on rotation {
    running: root.status === "processing" && !Style.reduceMotion
    from: 0; to: 360
    duration: Style.duration(1400)
    loops: Animation.Infinite
    onRunningChanged: if (!running) root.rotation = 0
  }
}
