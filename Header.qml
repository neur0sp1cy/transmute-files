import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Slim title line: glyph, TRANSMUTE / category, one status text, and the
// expand (popup) or close (dashboard) action.
Item {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text
  property bool closable: false

  signal expandRequested()
  signal closeRequested()

  readonly property color statusColor: app.phase === "busy" ? Commons.Color.accent
    : app.phase === "finished" && app.totals.failed > 0 ? Commons.Color.urgent
    : Qt.rgba(fg.r, fg.g, fg.b, 0.80)

  implicitHeight: Math.max(Style.spacing.controlHeight, action.implicitHeight, brand.visible ? brand.implicitHeight : 0)

  Row {
    id: leftRow
    anchors.left: parent.left
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.lg

    Text {
      id: glyph
      anchors.verticalCenter: parent.verticalCenter
      // Level with TRANSMUTE itself, not with the two-line brand.
      anchors.verticalCenterOffset: brand.visible ? wordmark.y + (wordmark.height - brand.height) / 2 : 0
      textFormat: Text.PlainText
      text: Model.icon("convert")
      color: Commons.Color.accent
      font.family: Style.font.family
      font.pixelSize: Style.font.iconLarge
    }
    // Parent brand, with the product under it in the dashboard.
    Item {
      id: brand
      // Five categories don't fit beside the wordmark in the popup: then only
      // the glyph stays (widths measured, so wider views keep the wordmark).
      visible: root.width >= glyph.implicitWidth + implicitWidth + category.implicitWidth + action.implicitWidth
                             + Style.spacing.lg * 2 + Style.spacing.xxl
      anchors.verticalCenter: parent.verticalCenter
      implicitWidth: wordmark.implicitWidth
      implicitHeight: product.visible ? product.y + product.implicitHeight : wordmark.implicitHeight

      Text {
        id: wordmark
        textFormat: Text.PlainText
        text: "TRANSMUTE"
        color: root.fg
        font.family: Style.font.family
        font.pixelSize: Style.font.subtitle
        font.bold: true
        font.letterSpacing: 2
      }
      Text {
        id: product
        visible: root.closable   // dashboard only; the popup is unchanged
        // Letter spacing also trails the last letter: line the letters up, not the boxes.
        x: wordmark.implicitWidth - wordmark.font.letterSpacing - implicitWidth + font.letterSpacing
        y: wordmark.implicitHeight - Style.spacing.xs
        textFormat: Text.PlainText
        text: "FILES"
        color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.68)
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.italic: true
        font.letterSpacing: 1.5
      }
    }
    // Category: Images | Audio | Video | Documents | Archives (C cycles).
    SegmentedControl {
      id: category
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.CATEGORIES
      value: root.app.category
      enabled: !root.app.busy
      onPicked: function(v) { root.app.setCategory(v) }
    }
  }

  Row {
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    spacing: Style.spacing.md

    Text {
      anchors.verticalCenter: parent.verticalCenter
      width: Math.min(implicitWidth, Math.max(0, root.width - leftRow.width - action.width - Style.spacing.xxl * 2))
      visible: width >= Math.min(implicitWidth, Style.space(90))   // the footer repeats it while converting
      elide: Text.ElideRight
      textFormat: Text.PlainText
      text: root.app.cancelRequested ? "Cancelling…" : root.app.statusText
      color: root.statusColor
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
    PanelActionButton {
      id: action
      anchors.verticalCenter: parent.verticalCenter
      foreground: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.85)
      iconText: Model.icon(root.closable ? "close" : "expand")
      fontSize: Style.font.icon
      tooltipText: root.closable ? "Close (Esc)" : "Dashboard (D)"
      onClicked: root.closable ? root.closeRequested() : root.expandRequested()
    }
  }
}
