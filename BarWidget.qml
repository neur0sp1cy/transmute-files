import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Bar icon for TRANSMUTE Files. Follows the first-party weather widget's
// shape: this widget owns Panel.qml (all state, processes, the compact
// popup and the dashboard) and exposes the open/close/opened contract the
// bar's summon/hide/toggle routing requires. Nothing here polls: the icon
// only changes when a picker or conversion process reports back.
BarWidget {
  id: root
  moduleName: "io.github.neur0sp1cy.transmute.files"

  readonly property var app: panelLoader.item
  readonly property string iconState: app ? app.barState : "idle"

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    target.bar = root.bar
    target.settings = root.settings
    target.anchorItem = button
    target.hostWidget = root
  }

  readonly property bool opened: app ? app.opened === true : false
  function open() { if (app) app.openFromHotkey() }
  function close() { if (app) app.close() }
  function toggle() { if (app) app.toggle() }

  readonly property bool popoutSwitchClosing: app ? app.popoutSwitchClosing === true : false
  function closeForPopoutSwitch() { if (app) app.closeForPopoutSwitch() }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: Model.barGlyph(root.iconState)
    // Processing / success use the theme accent, failures the urgent colour.
    active: root.iconState !== "idle"
    activeColor: (root.iconState === "failed" || root.iconState === "partial")
      ? (root.bar ? root.bar.urgent : Commons.Color.urgent)
      : Commons.Color.accent
    tooltipText: root.opened ? "" : Model.barTooltip(root.iconState, root.app ? root.app.lastRun : null,
                                                      root.app ? root.app.runningCount : 0)

    // Spins only while a conversion runs; stopped (and reset) otherwise.
    NumberAnimation on textRotation {
      running: root.iconState === "busy" && !Style.reduceMotion
      from: 0; to: 360
      duration: Style.duration(1400)
      loops: Animation.Infinite
      onRunningChanged: if (!running) button.textRotation = 0
    }

    onPressed: function(b) {
      if (!root.app) return
      if (b === Qt.RightButton || b === Qt.MiddleButton) root.app.showDashboard()
      else root.app.toggle()
    }
  }
}
