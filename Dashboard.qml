import QtQuick
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Expanded TRANSMUTE view on the focused screen, built on the shell's own
// OverlayWindow. It shares every bit of state with the compact panel
// through `app` (Panel.qml), so a conversion started in one is visible and
// cancellable in the other.
OverlayWindow {
  id: root

  required property var app
  readonly property color fg: Commons.Color.popups.text

  WlrLayershell.namespace: "transmute-files-dashboard"

  onContentRevealedChanged: if (contentRevealed) keys.forceActiveFocus()

  // Scrim: a click outside the card closes the dashboard.
  Rectangle {
    anchors.fill: parent
    color: Commons.Color.menu.scrim

    MouseArea {
      anchors.fill: parent
      acceptedButtons: Qt.AllButtons
      onClicked: root.app.hideDashboard()
    }
  }

  // The overlay stays full-screen; the card is a centred region whose size
  // scales with the shell's spacing (not with any one monitor). Its height
  // is fixed rather than content-fitted, so results arriving never move it;
  // the ledger and inspector scroll inside.
  readonly property real outerMargin: Math.max(Style.gapsOut * 4, Math.round(Math.min(width, height) * 0.05))
  readonly property real inset: Style.spacing.panelPadding + Style.spacing.md

  BorderSurface {
    id: card
    anchors.centerIn: parent
    width: Math.round(Math.min(parent.width - root.outerMargin * 2, Style.space(1440)))
    height: Math.round(Math.min(parent.height - root.outerMargin * 2, Style.space(820)))
    radius: Style.cornerRadius
    color: Commons.Color.popups.background
    borderSpec: Border.surfaceSpec("popups", "border", Commons.Color.popups.border, Math.max(1, Style.space(2)))

    // Swallow clicks so they don't reach the scrim.
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }

    Item {
      id: keys
      anchors.fill: parent
      anchors.margins: root.inset
      focus: true
      // Esc close · ↑↓/j k select · X/Del remove · ⏎ primary · A add ·
      // C images/audio · N new batch · R retry failed
      Keys.onPressed: function(event) {
        var t = (event.text || "").toLowerCase()
        var handled = true
        if (event.key === Qt.Key_Escape) root.app.hideDashboard()
        else if (event.key === Qt.Key_Down || t === "j") root.app.moveSelection(1)
        else if (event.key === Qt.Key_Up || t === "k") root.app.moveSelection(-1)
        else if (event.key === Qt.Key_Delete || t === "x") { if (root.app.selectedPath !== "") root.app.removeFile(root.app.selectedPath) }
        else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) root.app.runPrimary()
        else if (t === "a") root.app.pickFiles("dashboard")
        else if (t === "c") root.app.cycleCategory()
        else if (t === "n" && root.app.phase === "finished") root.app.newBatch()
        else if (t === "r" && !root.app.busy && root.app.totals.failed + root.app.totals.cancelled > 0) root.app.convert("failed")
        else handled = false
        event.accepted = handled
      }

      DashboardContent {
        id: content
        anchors.fill: parent
        app: root.app
        fg: root.fg
      }
    }

    // Drop target. The hint appears only while a drag carrying files is
    // actually over the card, so nothing advertises drops the compositor
    // doesn't deliver.
    DropArea {
      id: drop
      anchors.fill: parent
      enabled: !root.app.busy
      onEntered: function(drag) { drag.accepted = drag.hasUrls }
      onDropped: function(dropEvent) {
        if (!dropEvent.hasUrls) return
        var urls = []
        for (var i = 0; i < dropEvent.urls.length; i++) urls.push(String(dropEvent.urls[i]))
        var parsed = Model.pathsFromUrls(urls)
        root.app.addPaths(parsed.paths, parsed.rejected)
        dropEvent.acceptProposedAction()
      }
    }

    Rectangle {
      anchors.fill: parent
      visible: drop.containsDrag
      radius: Style.cornerRadius
      color: Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.10)
      border.width: Math.max(1, Style.space(2))
      border.color: Commons.Color.accent

      Text {
        anchors.centerIn: parent
        textFormat: Text.PlainText
        text: Model.icon("add") + "  Drop images to add them"
        color: Commons.Color.accent
        font.family: Style.font.family
        font.pixelSize: Style.font.heading
      }
    }
  }
}
