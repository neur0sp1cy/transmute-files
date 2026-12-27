import QtQuick
import qs.Commons
import qs.Commons as Commons

// Output size relative to the original: the track is the original, the fill
// the output (capped at the track; growth is shown by the label instead).
Item {
  id: root

  property real ratio: 0
  property color fg: Commons.Color.popups.text
  property color tone: fg

  implicitHeight: Math.max(3, Style.space(4))

  Rectangle {
    anchors.fill: parent
    radius: height / 2
    color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.10)
  }
  Rectangle {
    width: Math.max(2, parent.width * Math.max(0, Math.min(1, root.ratio)))
    height: parent.height
    radius: height / 2
    color: root.tone
    Behavior on width { enabled: !Style.reduceMotion; NumberAnimation { duration: Style.duration(260); easing.type: Easing.OutCubic } }
  }
}
