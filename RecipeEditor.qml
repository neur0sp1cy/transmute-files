import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Recipe controls: (video: mode), format (+ More row), (video: codec), quality,
// (video: resolution), metadata, output folder. Stacked in the
// popup (opened from the recipe line); one wrapping line in the dashboard.
// `cursorField` names the popup's keyboard cursor field ("" = none).
Flow {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text
  property bool horizontal: false
  property string cursorField: ""
  property string origin: "panel"

  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.80)
  // Archives need room for "COMPRESSION"; other categories keep their layout.
  readonly property real labelWidth: horizontal ? -1
    : app.category === "archive" ? Math.max(Style.space(76), compressionProbe.implicitWidth + Style.spacing.md)
    : Style.space(76)
  Text {
    id: compressionProbe
    visible: false
    text: "COMPRESSION"
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    font.bold: true
    font.letterSpacing: 1
  }
  readonly property bool copying: app.category === "video" && app.videoMode === "copy"

  flow: Flow.LeftToRight
  spacing: horizontal ? Style.spacing.huge : Style.spacing.lg
  enabled: !app.busy

  component Label: Text {
    width: root.labelWidth > 0 ? root.labelWidth : implicitWidth
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    font.bold: true
    font.letterSpacing: 1
  }
  // Advanced details (format hint, preset bitrate): dashboard only.
  component Detail: Text {
    visible: root.horizontal && text !== ""
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.68)
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }
  component Field: Row {
    width: root.horizontal ? implicitWidth : root.width
    height: Style.spacing.controlHeight
    spacing: Style.spacing.lg
  }

  // Video only: re-encode, or copy the streams into another container.
  Field {
    visible: root.app.category === "video" && Model.videoModes(root.app.caps).length > 1
    Label { text: "MODE" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.videoModes(root.app.caps)
      value: root.app.videoMode
      hasCursor: root.cursorField === "mode"
      onPicked: function(v) { root.app.setVideoMode(v) }
    }
  }

  // Archives: create one archive, extract each, or convert.
  Field {
    visible: root.app.category === "archive"
    Label { text: "MODE" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.ARCHIVE_MODES
      value: root.app.archiveMode
      hasCursor: root.cursorField === "mode"
      onPicked: function(v) { root.app.setArchiveMode(v) }
    }
  }
  Text {
    visible: root.app.category === "archive" && root.app.archiveMode === "extract" && !root.horizontal
    width: root.width
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    text: "Each archive is unpacked into its own new folder, named after the archive. Nothing existing is replaced."
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  Field {
    visible: !(root.app.category === "archive" && root.app.archiveMode === "extract")
    Label { text: root.horizontal ? "TO" : "FORMAT" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.formatOptions(root.app.category, root.app.caps, root.app.categoryMode, root.app.target)
      value: Model.formatValue(root.app.target, root.app.category)
      hasCursor: root.cursorField === "format"
      onPicked: function(v) { root.app.setTarget(v) }
    }
    Detail { text: Model.targetHint(root.app.target, root.app.category, root.app.videoMode, root.app.videoCodec) }
  }

  // Extra formats, behind the FORMAT row's "More" segment.
  Field {
    visible: root.app.moreShown && Model.moreTargets(root.app.category, root.app.caps, root.app.categoryMode).length > 0
    Label { text: "MORE" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.moreTargets(root.app.category, root.app.caps, root.app.categoryMode)
      value: root.app.target
      hasCursor: root.cursorField === "more"
      onPicked: function(v) { root.app.setTarget(v) }
    }
    Detail { text: Model.targetHint(root.app.target, root.app.category) }
  }

  Field {
    visible: Model.codecApplies(root.app.target, root.app.category, root.app.videoMode, root.app.caps)
    Label { text: "CODEC" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.videoCodecs(root.app.caps)
      value: root.app.videoCodec
      hasCursor: root.cursorField === "codec"
      onPicked: function(v) { root.app.setVideoCodec(v) }
    }
  }

  Field {
    visible: root.app.category === "archive" && Model.levelApplies(root.app.target, root.app.archiveMode, root.app.caps)
    Label { text: "COMPRESSION" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.LEVELS
      value: root.app.archiveLevel
      hasCursor: root.cursorField === "level"
      onPicked: function(v) { root.app.setArchiveLevel(v) }
    }
  }
  Field {
    visible: root.app.category === "archive" && Model.nameApplies(root.app.target, root.app.archiveMode)
    Label { text: "NAME" }
    TextField {
      id: nameField
      anchors.verticalCenter: parent.verticalCenter
      width: Math.min(Style.space(200), root.width - root.labelWidth - Style.spacing.lg * 3)
      foreground: root.fg
      hasCursor: root.cursorField === "name"
      verticalPadding: Style.spacing.xs
      font.pixelSize: Style.font.bodySmall
      text: root.app.archiveName
      placeholderText: root.app.defaultArchiveName
      onEditingFinished: root.app.setArchiveName(text)
    }
    Detail { text: "." + Model.targetLabel(root.app.target).toLowerCase() }
  }

  // Archives: encryption, compact. The fields appear only while AES-256 is
  // chosen; the recipe strip itself never shows password fields.
  Field {
    visible: root.app.category === "archive" && Model.encryptionApplies(root.app.target, root.app.archiveMode, root.app.caps)
    Label { text: "ENCRYPT" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.ENCRYPTIONS
      value: root.app.archiveEncrypt ? "aes256" : "off"
      hasCursor: root.cursorField === "encryption"
      onPicked: function(v) { root.app.setArchiveEncrypt(v === "aes256") }
    }
    Detail { text: root.app.archiveEncrypt ? (root.app.target === "7z" ? "7z" : "names visible") : "" }
  }
  Field {
    visible: root.app.encrypting && !root.horizontal
    Label { text: "PASSWORD" }
    TextField {
      anchors.verticalCenter: parent.verticalCenter
      width: (root.width - root.labelWidth - Style.spacing.lg * 3 - showPw.width) / 2
      foreground: root.fg
      // echoMode set directly: the kit's masked letter spacing loops on font
      echoMode: root.app.showPasswords ? TextInput.Normal : TextInput.Password
      verticalPadding: Style.spacing.xs
      placeholderText: "password"
      text: root.app.newPassword
      onTextEdited: root.app.newPassword = text
    }
    TextField {
      anchors.verticalCenter: parent.verticalCenter
      width: (root.width - root.labelWidth - Style.spacing.lg * 3 - showPw.width) / 2
      foreground: root.fg
      // echoMode set directly: the kit's masked letter spacing loops on font
      echoMode: root.app.showPasswords ? TextInput.Normal : TextInput.Password
      verticalPadding: Style.spacing.xs
      placeholderText: "repeat"
      text: root.app.newPasswordConfirm
      onTextEdited: root.app.newPasswordConfirm = text
    }
    PanelActionButton {
      id: showPw
      anchors.verticalCenter: parent.verticalCenter
      foreground: root.fg
      iconText: Model.icon(root.app.showPasswords ? "lockOpen" : "lock")
      fontSize: Style.font.bodySmall
      tooltipText: root.app.showPasswords ? "Hide the password" : "Show the password"
      onClicked: root.app.showPasswords = !root.app.showPasswords
    }
  }
  Text {
    visible: root.app.encrypting && !root.horizontal
    width: root.width
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    text: root.app.passwordProblem !== "" ? root.app.passwordProblem
        : (root.app.target === "7z" ? (root.app.encryptNames ? "Contents and file names encrypted (AES-256). " : "Contents encrypted; names readable. ")
                                    : "ZIP: contents encrypted (AES-256), file names readable. ")
          + "The password is not saved and cannot be recovered."
    color: root.app.passwordProblem !== "" && root.app.newPassword !== "" ? Commons.Color.urgent : root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }
  Toggle {
    visible: root.app.encrypting && root.app.target === "7z" && !root.horizontal
    width: root.width
    foreground: root.fg
    label: "Encrypt file names"
    titleSize: Style.font.bodySmall
    checked: root.app.encryptNames
    onClicked: root.app.setEncryptNames(!root.app.encryptNames)
  }
  Field {
    visible: root.app.category === "archive" && root.app.hasEncryptedInputs && !root.horizontal
    Label { text: "UNLOCK" }
    TextField {
      anchors.verticalCenter: parent.verticalCenter
      width: root.width - root.labelWidth - Style.spacing.lg * 2
      foreground: root.fg
      // echoMode set directly: the kit's masked letter spacing loops on font
      echoMode: root.app.showPasswords ? TextInput.Normal : TextInput.Password
      verticalPadding: Style.spacing.xs
      placeholderText: "password of the locked archives"
      text: root.app.batchPassword
      onTextEdited: root.app.batchPassword = text
    }
  }
  Toggle {
    visible: root.app.category === "archive" && root.app.archiveMode === "convert" && root.app.hasEncryptedInputs
             && !root.app.encrypting && !root.horizontal
    width: root.width
    foreground: root.fg
    label: "Allow an unencrypted result"
    description: "The new archive will not be password-protected"
    titleSize: Style.font.bodySmall
    checked: root.app.allowUnencrypted
    onClicked: root.app.setAllowUnencrypted(!root.app.allowUnencrypted)
  }

  // Copying streams: a short explanation replaces quality and resolution.
  Text {
    visible: root.copying && !root.horizontal
    width: root.width
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    text: "The video and audio are copied exactly, without re-encoding. If the format can't hold them, the file fails instead of being converted."
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  // Documents have no quality presets and no metadata option.
  Field {
    visible: !root.copying && root.app.category !== "document" && root.app.category !== "archive"
    Label { text: "QUALITY" }
    SegmentedControl {
      visible: Model.qualityApplies(root.app.target, root.app.category)
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.QUALITIES
      value: root.app.quality
      hasCursor: root.cursorField === "quality"
      onPicked: function(v) { root.app.setQuality(v) }
    }
    Detail { visible: Model.qualityApplies(root.app.target, root.app.category) && text !== ""; text: Model.presetDetail(root.app.target, root.app.quality, root.app.category, root.app.videoCodec) }
    Text {
      visible: !Model.qualityApplies(root.app.target, root.app.category)
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      text: "Lossless, no presets"
      color: root.cursorField === "quality" ? root.fg : root.muted
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
      font.italic: true
    }
  }

  // Video only: short-side limit (never upscales).
  Field {
    visible: root.app.category === "video" && !root.copying
    Label { text: "RESOLUTION" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: Model.RESOLUTIONS
      value: root.app.resolution
      hasCursor: root.cursorField === "resolution"
      onPicked: function(v) { root.app.setResolution(v) }
    }
    Detail { text: root.app.resolution === "original" ? "keeps the source size" : "smaller sources keep their size" }
  }

  Field {
    visible: root.app.category !== "document" && root.app.category !== "archive"
    Label { text: "METADATA" }
    SegmentedControl {
      anchors.verticalCenter: parent.verticalCenter
      fg: root.fg
      options: [{ value: "keep", label: "Keep" }, { value: "strip", label: "Strip" }]
      value: root.app.strip ? "strip" : "keep"
      hasCursor: root.cursorField === "metadata"
      onPicked: function(v) { root.app.setStrip(v === "strip") }
    }
  }

  Field {
    id: outField
    Label { text: "SAVE TO" }
    Text {
      width: root.horizontal ? Math.min(implicitWidth, Style.space(260))
                             : outField.width - root.labelWidth - choose.width - (reset.visible ? reset.width + outField.spacing : 0) - outField.spacing * 3
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      text: root.app.outputDir !== "" ? root.app.outputDir
          : root.app.category === "archive" && root.app.archiveMode === "create"
            ? (Model.archiveDestination(root.app.visibleFiles, "") || "Folder of the first item")
          : root.app.category === "archive" ? "Next to each archive" : "Next to originals"
      elide: Text.ElideMiddle
      color: root.app.outputDir !== "" || root.cursorField === "output" ? root.fg : root.muted
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
    PanelActionButton {
      id: reset
      visible: root.app.outputDir !== ""
      anchors.verticalCenter: parent.verticalCenter
      foreground: root.fg
      iconText: Model.icon("reset")
      fontSize: Style.font.bodySmall
      tooltipText: "Back to: next to originals"
      onClicked: root.app.setOutputDir("")
    }
    Button {
      id: choose
      anchors.verticalCenter: parent.verticalCenter
      bordered: true
      hasCursor: root.cursorField === "output"
      foreground: root.fg
      iconText: Model.icon("folderPick")
      text: "Change folder"
      fontSize: Style.font.bodySmall
      onClicked: root.app.pickOutputDir(root.origin)
    }
  }
}
