import QtQuick
import qs.Commons
import qs.Commons as Commons

// One bordered group of mutually exclusive options. The selected segment is
// tinted with the theme accent and its label is accent + bold, so the
// choice reads at a glance whatever the theme maps "selected" to.
// `options`: [{ value, label }] or plain strings.
Rectangle {
  id: root

  property var options: []
  property string value: ""
  property color fg: Commons.Color.popups.text
  property bool hasCursor: false        // keyboard cursor on this control
  signal picked(string value)

  readonly property color accent: Commons.Color.accent
  function optValue(o) { return typeof o === "object" ? String(o.value) : String(o) }
  function optLabel(o) { return typeof o === "object" ? String(o.label) : String(o) }

  implicitWidth: row.implicitWidth + 2
  implicitHeight: Style.spacing.controlHeight
  radius: Style.cornerRadius > 0 ? Math.min(Style.cornerRadius, Style.space(6)) : 0
  color: "transparent"
  border.width: 1
  border.color: hasCursor ? Qt.rgba(accent.r, accent.g, accent.b, 0.7) : Qt.rgba(fg.r, fg.g, fg.b, 0.18)
  opacity: enabled ? 1 : 0.5

  Row {
    id: row
    x: 1
    y: 1
    height: parent.height - 2

    Repeater {
      model: root.options

      delegate: Rectangle {
        id: seg
        required property var modelData
        required property int index
        readonly property bool on: root.optValue(modelData) === root.value

        width: label.implicitWidth + Style.spacing.xxl * 2
        height: row.height
        radius: Math.max(0, root.radius - 1)
        color: on ? Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.18)
             : mouse.containsMouse ? Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.06) : "transparent"
        Behavior on color { ColorAnimation { duration: Style.duration(120) } }

        Rectangle {
          visible: seg.index > 0 && !seg.on
          width: 1
          height: parent.height - Style.spacing.lg
          anchors.verticalCenter: parent.verticalCenter
          color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.10)
        }

        Text {
          id: label
          anchors.centerIn: parent
          textFormat: Text.PlainText
          text: root.optLabel(seg.modelData)
          color: seg.on ? root.accent : Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.88)
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
          font.bold: seg.on
        }

        MouseArea {
          id: mouse
          anchors.fill: parent
          hoverEnabled: true
          enabled: root.enabled
          cursorShape: Qt.PointingHandCursor
          onClicked: root.picked(root.optValue(seg.modelData))
        }
      }
    }
  }
}
