import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Dashboard body: title, inline recipe editor, batch totals, then the full
// ledger beside the inspector (inspector below it on narrow screens), and
// the batch actions. Every region has a fixed place, so results arriving
// change values, never the layout. Hosted by Dashboard.qml.
Item {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text

  readonly property bool wide: width >= Style.space(900)
  readonly property real gutter: Style.spacing.panelPadding + Style.spacing.md
  readonly property real inspectorWidth: wide ? Math.round(Math.max(Style.space(300), Math.min(Style.space(380), width * 0.3))) : width
  readonly property color hair: Qt.rgba(fg.r, fg.g, fg.b, 0.10)

  Header {
    id: header
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: parent.top
    app: root.app
    fg: root.fg
    closable: true
    onCloseRequested: root.app.hideDashboard()
  }

  Rectangle {
    id: rule
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: header.bottom
    anchors.topMargin: Style.spacing.xxl
    height: 1
    color: root.hair
  }

  // Conversion settings, then file options & destination: fixed regions.
  DashboardSettings {
    id: recipe
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: rule.bottom
    anchors.topMargin: Style.spacing.xxl
    app: root.app
    fg: root.fg
  }

  BatchStrip {
    id: strip
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: recipe.bottom
    anchors.topMargin: Style.spacing.xxl
    app: root.app
    fg: root.fg
  }

  // ---- ledger + inspector ----
  Item {
    id: bodyArea
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: strip.bottom
    anchors.topMargin: Style.spacing.lg
    anchors.bottom: actions.top
    anchors.bottomMargin: Style.spacing.xxl

    Flickable {
      id: ledgerScroll
      x: 0
      y: 0
      width: root.wide ? parent.width - root.inspectorWidth - root.gutter : parent.width
      height: parent.height
      contentWidth: width
      contentHeight: listColumn.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      interactive: contentHeight > height

      Column {
        id: listColumn
        width: ledgerScroll.width
        spacing: root.gutter

        BrowseCard {
          visible: root.app.phase === "empty"
          width: parent.width
          app: root.app
          fg: root.fg
          origin: "dashboard"
        }

        Ledger {
          visible: root.app.phase !== "empty"
          width: parent.width
          app: root.app
          fg: root.fg
          // Extra columns (type, pixels, result) only when they fit.
          wide: ledgerScroll.width >= Style.space(760)
        }

        FooterStatus {
          visible: root.app.notice !== "" || (!!root.app.selectedRow && !!root.app.selectedRow.job && !!root.app.selectedRow.job.error && root.app.selectedRow.status !== "completed")
          width: parent.width
          app: root.app
          fg: root.fg
          showHints: false
        }

        // Narrow screens: the inspector follows the ledger.
        Inspector {
          visible: !root.wide
          width: parent.width
          height: Math.max(Style.space(360), width * 0.75)
          app: root.app
          fg: root.fg
        }
      }
    }

    Inspector {
      visible: root.wide
      anchors.right: parent.right
      anchors.top: parent.top
      anchors.bottom: parent.bottom
      width: root.inspectorWidth
      app: root.app
      fg: root.fg
    }
  }

  ActionBar {
    id: actions
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.bottom: parent.bottom
    wide: true
    app: root.app
    fg: root.fg
  }
}
