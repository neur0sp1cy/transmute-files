import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Secondary action: the shell's bordered Button at the primary's height.
Button {
  bordered: true
  foreground: Commons.Color.popups.text
  fontSize: Style.font.bodySmall
  verticalPadding: Style.spacing.lg
  opacity: enabled ? 1 : 0.4
}
