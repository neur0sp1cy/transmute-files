import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The one primary action in a view (Browse images, Convert): the shell's
// own Button, tinted with the theme's accent token for label, fill and
// border. (Themes may map the stock "selected" state to a neutral colour,
// which made the primary action look like any other chip.) The fill
// strengthens on hover rather than fading.
Button {
  id: root

  property color tone: Commons.Color.accent

  bordered: true
  foreground: tone
  accent: tone
  fontSize: Style.font.body
  horizontalPadding: Style.spacing.xxl + Style.spacing.sm
  verticalPadding: Style.spacing.lg
  opacity: enabled ? 1 : 0.45
  color: Qt.rgba(tone.r, tone.g, tone.b, hot ? 0.26 : 0.15)
  borderSpec: Border.flat(Qt.rgba(tone.r, tone.g, tone.b, hot ? 0.95 : 0.6), Math.max(1, Style.normalBorderWidth))

  Behavior on color { ColorAnimation { duration: Style.duration(120) } }
}
