import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Dashboard settings in two fixed regions, the same in every category:
//
//   CONVERSION            (Video: MODE [Convert|Copy streams])  FORMAT [... More ›] hint
//                         (MORE [...]: its own line, directly beneath FORMAT)
//                         (Video: CODEC [H.264|H.265]: its own line, directly beneath FORMAT)
//                         QUALITY [...] detail  (Video: RESOLUTION, same line when it fits)
//   ────────────────────────────────────────────────────────────────────────────
//   FILE & DESTINATION    METADATA [Keep|Strip]   SAVE TO  /home/…/folder   ⟲  [Change folder]
//
// The second region always starts on its own row at the same place, so
// nothing moves when the category changes; controls that don't apply are
// absent, not blank. Captions sit in a left column on wide screens and above
// each region on narrow ones.
Column {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text

  readonly property bool narrow: width < Style.space(900)
  readonly property real captionWidth: narrow ? width : Style.space(150)
  readonly property real contentX: narrow ? 0 : captionWidth
  readonly property real contentWidth: width - contentX
  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.80)
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.62)
  readonly property bool copying: app.category === "video" && app.videoMode === "copy"
  readonly property bool isArchive: app.category === "archive"

  spacing: Style.spacing.lg
  enabled: !app.busy

  // One label width for every field, and FORMAT / QUALITY cells sized for
  // the widest category, so controls line up between rows and don't move
  // when the category changes.
  readonly property real labelWidth: Math.max(resolutionProbe.implicitWidth, compressionProbe.implicitWidth,
                                              metadataProbe.implicitWidth, saveProbe.implicitWidth)   // the widest labels
  readonly property real formatCell: labelWidth + formatSegProbe.implicitWidth + hintProbe.implicitWidth + Style.spacing.lg * 2
  readonly property real qualityCell: labelWidth + qualitySegProbe.implicitWidth + detailProbe.implicitWidth + Style.spacing.lg * 2

  component Caption: Text {
    textFormat: Text.PlainText
    color: root.dim
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    font.bold: true
    font.letterSpacing: 1
  }
  component Label: Text {
    width: root.labelWidth
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    font.bold: true
    font.letterSpacing: 1
  }
  component Detail: Text {
    visible: text !== ""
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.68)
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }
  component Field: Row {
    height: Style.spacing.controlHeight
    spacing: Style.spacing.lg
  }

  // Measuring probes (never shown).
  Item {
    visible: false
    width: 0; height: 0
    Text { id: resolutionProbe; text: "RESOLUTION"; font.family: Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; font.letterSpacing: 1 }
    Text { id: metadataProbe; text: "METADATA"; font.family: Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; font.letterSpacing: 1 }
    Text { id: encryptionProbe; text: "ENCRYPTION"; font.family: Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; font.letterSpacing: 1 }
    Text { id: compressionProbe; text: "COMPRESSION"; font.family: Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; font.letterSpacing: 1 }
    Text { id: saveProbe; text: "SAVE TO"; font.family: Style.font.family; font.pixelSize: Style.font.caption; font.bold: true; font.letterSpacing: 1 }
    Text { id: hintProbe; text: Model.longestHint(); font.family: Style.font.family; font.pixelSize: Style.font.caption }
    Text { id: detailProbe; text: Model.longestPresetDetail(); font.family: Style.font.family; font.pixelSize: Style.font.caption }
    SegmentedControl { id: formatSegProbe; options: Model.formatOptions("image", null, "convert", "ico") }   // the widest FORMAT row
    SegmentedControl { id: qualitySegProbe; options: Model.QUALITIES }
  }

  // ---- region 1: conversion ------------------------------------------------
  Item {
    width: root.width
    height: conversion.y + conversion.height

    Caption {
      id: conversionCaption
      y: root.narrow ? 0 : (Style.spacing.controlHeight - implicitHeight) / 2
      text: "CONVERSION"
    }

    Flow {
      id: conversion
      x: root.contentX
      y: root.narrow ? conversionCaption.height + Style.spacing.sm : 0
      width: root.contentWidth
      spacing: root.narrow ? Style.spacing.lg : Style.spacing.huge

      Field {
        visible: root.app.category === "video" && Model.videoModes(root.app.caps).length > 1
        width: root.narrow ? root.contentWidth : implicitWidth
        Label { text: "MODE" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.videoModes(root.app.caps)
          value: root.app.videoMode
          onPicked: function(v) { root.app.setVideoMode(v) }
        }
      }

      // Archives: what to do with the items.
      Field {
        visible: root.isArchive
        width: root.narrow ? root.contentWidth : implicitWidth
        Label { text: "MODE" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.ARCHIVE_MODES
          value: root.app.archiveMode
          onPicked: function(v) { root.app.setArchiveMode(v) }
        }
        Detail {
          text: root.app.archiveMode === "create" ? "all items become one archive"
              : root.app.archiveMode === "extract" ? "each archive into its own folder" : "archive to another format"
        }
      }

      Field {
        visible: !(root.isArchive && root.app.archiveMode === "extract")   // extracting has no format
        width: root.narrow ? root.contentWidth : Math.min(root.formatCell, root.contentWidth)   // narrow: one setting per line
        Label { text: "FORMAT" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.formatOptions(root.app.category, root.app.caps, root.app.categoryMode, root.app.target)
          value: Model.formatValue(root.app.target, root.app.category)
          onPicked: function(v) { root.app.setTarget(v) }
        }
        Detail { text: Model.targetHint(root.app.target, root.app.category, root.app.videoMode, root.app.videoCodec) }
      }

      // The MORE row always takes a whole line, so it sits directly beneath
      // FORMAT at the same left edge instead of flowing off to the right.
      Field {
        visible: root.app.moreShown && Model.moreTargets(root.app.category, root.app.caps, root.app.categoryMode).length > 0
        width: root.contentWidth
        Label { text: "MORE" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.moreTargets(root.app.category, root.app.caps, root.app.categoryMode)
          value: root.app.target
          onPicked: function(v) { root.app.setTarget(v) }
        }
      }

      // CODEC belongs to FORMAT, so like MORE it takes its own line directly
      // beneath it rather than drifting to the far end of the FORMAT line.
      Field {
        visible: Model.codecApplies(root.app.target, root.app.category, root.app.videoMode, root.app.caps)
        width: root.contentWidth
        Label { text: "CODEC" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.videoCodecs(root.app.caps)
          value: root.app.videoCodec
          onPicked: function(v) { root.app.setVideoCodec(v) }
        }
      }

      // Archives: compression preset (not for TAR or extraction) and the name
      // of the archive being created; they share a line when they fit.
      Field {
        visible: root.isArchive && Model.levelApplies(root.app.target, root.app.archiveMode, root.app.caps)
        width: root.narrow ? root.contentWidth : implicitWidth
        Label { text: "COMPRESSION" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.LEVELS
          value: root.app.archiveLevel
          onPicked: function(v) { root.app.setArchiveLevel(v) }
        }
        Detail { text: Model.LEVEL_DETAILS[root.app.archiveLevel] || "" }
      }
      Field {
        visible: root.isArchive && Model.nameApplies(root.app.target, root.app.archiveMode)
        width: root.narrow ? root.contentWidth : implicitWidth
        Label { text: "NAME" }
        TextField {
          id: nameField
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(220)
          foreground: root.fg
          verticalPadding: Style.spacing.xs
          font.pixelSize: Style.font.bodySmall
          text: root.app.archiveName
          placeholderText: root.app.defaultArchiveName
          onEditingFinished: root.app.setArchiveName(text)
        }
        Detail { text: "." + Model.targetLabel(root.app.target).toLowerCase() }
      }

      // Archives: encryption (ZIP/7z only). Everything about it stays together
      // on its own lines: the choice, both password fields, show/hide, the
      // 7z name option and one line of guidance.
      Field {
        visible: root.isArchive && Model.encryptionApplies(root.app.target, root.app.archiveMode, root.app.caps)
        width: root.contentWidth
        Label { text: "ENCRYPTION" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.ENCRYPTIONS
          value: root.app.archiveEncrypt ? "aes256" : "off"
          onPicked: function(v) { root.app.setArchiveEncrypt(v === "aes256") }
        }
        Detail { text: root.app.archiveEncrypt ? Model.encryptionHint(root.app.target) : "" }
      }
      Field {
        visible: root.app.encrypting
        width: root.contentWidth
        Label { text: "PASSWORD" }
        TextField {
          id: newPw
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(200)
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
          width: Style.space(200)
          foreground: root.fg
          // echoMode set directly: the kit's masked letter spacing loops on font
          echoMode: root.app.showPasswords ? TextInput.Normal : TextInput.Password
          verticalPadding: Style.spacing.xs
          placeholderText: "repeat password"
          text: root.app.newPasswordConfirm
          onTextEdited: root.app.newPasswordConfirm = text
        }
        PanelActionButton {
          anchors.verticalCenter: parent.verticalCenter
          foreground: root.fg
          iconText: Model.icon(root.app.showPasswords ? "lockOpen" : "lock")
          fontSize: Style.font.bodySmall
          tooltipText: root.app.showPasswords ? "Hide the password" : "Show the password"
          onClicked: root.app.showPasswords = !root.app.showPasswords
        }
        Detail {
          text: root.app.passwordProblem !== "" ? root.app.passwordProblem
              : "not stored anywhere · lost passwords cannot be recovered"
          color: root.app.passwordProblem !== "" && (root.app.newPassword !== "" || root.app.newPasswordConfirm !== "")
                 ? Commons.Color.urgent : Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.68)
        }
      }
      Field {
        visible: root.app.encrypting && root.app.target === "7z"
        width: root.contentWidth
        Label { text: "" }
        Toggle {
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(320)
          foreground: root.fg
          label: "Encrypt file names"
          titleSize: Style.font.bodySmall
          checked: root.app.encryptNames
          onClicked: root.app.setEncryptNames(!root.app.encryptNames)
        }
      }
      // Extract / Convert with password-protected archives in the list.
      Field {
        visible: root.isArchive && root.app.hasEncryptedInputs
        width: root.contentWidth
        Label { text: "UNLOCK" }
        TextField {
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(200)
          foreground: root.fg
          // echoMode set directly: the kit's masked letter spacing loops on font
          echoMode: root.app.showPasswords ? TextInput.Normal : TextInput.Password
          verticalPadding: Style.spacing.xs
          placeholderText: "archive password"
          text: root.app.batchPassword
          onTextEdited: root.app.batchPassword = text
        }
        PanelActionButton {
          anchors.verticalCenter: parent.verticalCenter
          foreground: root.fg
          iconText: Model.icon(root.app.showPasswords ? "lockOpen" : "lock")
          fontSize: Style.font.bodySmall
          tooltipText: root.app.showPasswords ? "Hide the password" : "Show the password"
          onClicked: root.app.showPasswords = !root.app.showPasswords
        }
        Detail { text: "for the locked archives · one archive's own password: inspector" }
      }
      Field {
        visible: root.isArchive && root.app.archiveMode === "convert" && root.app.hasEncryptedInputs && !root.app.encrypting
        width: root.contentWidth
        Label { text: "" }
        Toggle {
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(320)
          foreground: root.fg
          label: "Allow an unencrypted result"
          titleSize: Style.font.bodySmall
          checked: root.app.allowUnencrypted
          onClicked: root.app.setAllowUnencrypted(!root.app.allowUnencrypted)
        }
        Detail { text: "the new archive will not be password-protected" }
      }

      Field {
        visible: root.app.category !== "document" && !root.isArchive   // documents/archives: no quality presets
        width: root.narrow ? root.contentWidth : Math.min(root.qualityCell, root.contentWidth)
        Label { text: "QUALITY" }
        SegmentedControl {
          visible: Model.qualityApplies(root.app.target, root.app.category, root.app.videoMode)
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.QUALITIES
          value: root.app.quality
          onPicked: function(v) { root.app.setQuality(v) }
        }
        Detail {
          visible: Model.qualityApplies(root.app.target, root.app.category, root.app.videoMode) && text !== ""
          text: Model.presetDetail(root.app.target, root.app.quality, root.app.category, root.app.videoCodec)
        }
        Text {
          visible: !Model.qualityApplies(root.app.target, root.app.category, root.app.videoMode)
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: root.copying ? "Unchanged: nothing is re-encoded" : "Lossless, no presets"
          color: root.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
          font.italic: true
        }
      }

      Field {
        visible: root.app.category === "video" && !root.copying
        width: root.narrow ? root.contentWidth : implicitWidth
        Label { text: "RESOLUTION" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: Model.RESOLUTIONS
          value: root.app.resolution
          onPicked: function(v) { root.app.setResolution(v) }
        }
        Detail { text: root.app.resolution === "original" ? "keeps the source size" : "never upscales" }
      }
    }
  }

  Rectangle {
    width: root.width
    height: 1
    color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.06)
  }

  // ---- region 2: file options & destination ---------------------------------
  Item {
    width: root.width
    height: options.y + options.height

    Caption {
      id: optionsCaption
      y: root.narrow ? 0 : (Style.spacing.controlHeight - implicitHeight) / 2
      text: "FILE & DESTINATION"
    }

    Flow {
      id: options
      x: root.contentX
      y: root.narrow ? optionsCaption.height + Style.spacing.sm : 0
      width: root.contentWidth
      spacing: root.narrow ? Style.spacing.lg : Style.spacing.huge

      Field {
        id: metadataField
        visible: root.app.category !== "document" && !root.isArchive   // documents/archives: no metadata option
        Label { text: "METADATA" }
        SegmentedControl {
          anchors.verticalCenter: parent.verticalCenter
          fg: root.fg
          options: [{ value: "keep", label: "Keep" }, { value: "strip", label: "Strip" }]
          value: root.app.strip ? "strip" : "keep"
          onPicked: function(v) { root.app.setStrip(v === "strip") }
        }
      }

      // Destination takes the rest of the row (its own row when narrow), so
      // long paths show a meaningful part; the tooltip has the full path.
      Item {
        id: destination
        readonly property real besideMetadata: metadataField.visible ? metadataField.width + options.spacing : 0
        width: root.narrow || root.contentWidth - besideMetadata < Style.space(360)
               ? root.contentWidth : root.contentWidth - besideMetadata
        height: Style.spacing.controlHeight

        Label { id: saveLabel; anchors.left: parent.left; text: "SAVE TO" }
        // Path, reset and Change folder read as one setting: the controls sit
        // right after the path, which takes its natural width and middle-
        // elides only when the row runs out of room.
        readonly property real groupGap: Style.spacing.xxxl
        readonly property real controlsWidth: (reset.visible ? reset.width + Style.spacing.sm : 0) + change.width
        Text {
          id: pathText
          anchors.left: saveLabel.right
          anchors.leftMargin: Style.spacing.lg
          width: Math.max(0, Math.min(implicitWidth, destination.width - saveLabel.width - Style.spacing.lg
                                                     - destination.groupGap - destination.controlsWidth))
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: root.app.outputDir !== "" ? root.app.outputDir
              : root.isArchive && root.app.archiveMode === "create"
                ? (Model.archiveDestination(root.app.visibleFiles, "") || "The folder of the first item")
                : root.isArchive ? "Next to each archive" : "Next to each original"
          elide: Text.ElideMiddle
          color: root.app.outputDir !== "" || (root.isArchive && root.app.archiveMode === "create"
                                               && root.app.visibleFiles.length > 0) ? root.fg : root.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall

          HoverHandler { id: pathHover }
          PanelToolTip {
            visible: pathHover.hovered && pathText.truncated
            text: root.app.outputDir
            fontFamily: Style.font.family
          }
        }
        PanelActionButton {
          id: reset
          visible: root.app.outputDir !== ""
          anchors.left: pathText.right
          anchors.leftMargin: destination.groupGap
          anchors.verticalCenter: parent.verticalCenter
          foreground: root.fg
          iconText: Model.icon("reset")
          fontSize: Style.font.bodySmall
          tooltipText: "Back to: next to each original"
          onClicked: root.app.setOutputDir("")
        }
        Button {
          id: change
          anchors.left: reset.visible ? reset.right : pathText.right
          anchors.leftMargin: reset.visible ? Style.spacing.sm : destination.groupGap
          anchors.verticalCenter: parent.verticalCenter
          bordered: true
          foreground: root.fg
          iconText: Model.icon("folderPick")
          text: "Change folder"
          fontSize: Style.font.bodySmall
          onClicked: root.app.pickOutputDir("dashboard")
        }
      }
    }
  }
}
