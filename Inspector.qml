import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// The selected file in depth: preview, formats, pixels, sizes, warnings and
// errors, output path, Open / Show in folder. The preview is decoded by Qt
// asynchronously at a capped size; formats Qt can't decode here (AVIF,
// HEIC) and unreadable files get a file-type card instead.
Rectangle {
  id: root

  required property var app
  property color fg: Commons.Color.popups.text

  readonly property var row: app.inspectedRow
  readonly property var job: row ? row.job : null
  readonly property bool done: !!row && row.status === "completed" && !!job
  readonly property color muted: Qt.rgba(fg.r, fg.g, fg.b, 0.80)
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.62)
  // Preview the output once it exists (if Qt can decode it), else the source.
  readonly property bool previewOutput: done && job.output !== "" && Model.canPreview(app.target)
  readonly property string previewPath: !row ? "" : previewOutput ? job.output : (Model.canPreview(row.format) ? row.path : "")
  readonly property string actionPath: done && job.output ? job.output : (row ? row.path : "")
  // Audio (and video sources in the Audio category): facts from `info`.
  readonly property bool isVideo: !!row && app.category === "video"
  readonly property bool isDocument: !!row && row.kind === "document" && app.category === "document"
  readonly property bool isArchiveCat: !!row && app.category === "archive"
  readonly property bool isAudio: !!row && row.kind !== "image" && !isVideo && !isDocument && !isArchiveCat
  readonly property var srcArchive: srcMedia && !srcMedia.error ? (srcMedia.archive || null) : null
  readonly property var outArchive: outMedia && !outMedia.error ? (outMedia.archive || null) : null
  function archiveLine(a) {
    if (!a) return "reading…"
    if (a.encrypted) return "password-protected"
    return a.singleFile ? "one compressed file" : Model.archiveSummary({ archive: a }) || "—"
  }
  function ratioLine(a) {
    if (!a || typeof a.ratio !== "number" || !a.unpackedBytes) return "—"
    return Math.round(a.ratio * 100) + "% of the contents' size"
  }
  readonly property var srcMedia: row ? (app.media[row.path] || null) : null
  readonly property var outMedia: done && job.output ? (app.media[job.output] || null) : null
  function videoLine(m) {
    if (!m) return "reading…"
    if (m.error) return "unavailable"
    var size = m.width && m.height ? m.width + "×" + m.height : ""
    return [m.videoCodec, size, Model.formatFps(m.fps), m.duration !== null ? Model.formatDuration(m.duration) : "",
            Model.formatBitrate(m.bitRate)].filter(function(x) { return x !== "" }).join(" · ")
  }
  // Pages or words from `info`; "—" when the format doesn't tell us reliably.
  function documentLine(m) {
    if (!m) return "reading…"
    if (m.error) return "unavailable"
    return Model.documentSummary(m) || "—"
  }
  function mediaLine(m) {
    if (!m) return "reading…"
    if (m.error) return "unavailable"
    return [m.codec, Model.formatSampleRate(m.sampleRate), Model.channelsLabel(m.channels),
            m.bits ? m.bits + "-bit" : "", Model.formatBitrate(m.bitRate)].filter(function(x) { return x !== "" }).join(" · ")
  }

  radius: Style.cornerRadius > 0 ? Math.min(Style.cornerRadius, Style.space(8)) : 0
  color: Qt.rgba(fg.r, fg.g, fg.b, 0.03)
  border.width: 1
  border.color: Qt.rgba(fg.r, fg.g, fg.b, 0.10)

  component Small: Text {
    textFormat: Text.PlainText
    color: root.muted
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
  }

  // ---- nothing selected ----
  Column {
    visible: !root.row
    anchors.centerIn: parent
    width: parent.width - Style.spacing.huge * 2
    spacing: Style.spacing.md
    Text {
      anchors.horizontalCenter: parent.horizontalCenter
      textFormat: Text.PlainText
      text: Model.icon(Model.categoryText(root.app.category, "fileIcon"))
      color: root.dim
      font.family: Style.font.family
      font.pixelSize: Style.font.display
    }
    Text {
      width: parent.width
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.Wrap
      textFormat: Text.PlainText
      text: root.app.rows.length === 0
            ? (root.app.category === "audio" ? "Add audio to inspect it here: length, channels, sample rate, bitrate, sizes and any warnings."
             : root.app.category === "video" ? "Add videos to inspect them here: resolution, frame rate, codecs, length, sizes and any warnings."
             : root.app.category === "document" ? "Add documents to inspect them here: pages or words, conversion type, sizes and any warnings."
             : root.app.category === "archive" ? "Add files and folders to pack, or archives to extract or convert: contents, sizes, encryption and any warnings."
             : "Add images to inspect them here: preview, pixels, sizes, savings and any warnings.")
                                       : "Select a file to inspect it."
      color: root.muted
      font.family: Style.font.family
      font.pixelSize: Style.font.bodySmall
    }
  }

  // Details scroll when they outgrow the inspector; the actions below stay put.
  Flickable {
    id: details
    objectName: "inspectorDetails"
    visible: !!root.row
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: parent.top
    anchors.bottom: actionBar.top
    anchors.leftMargin: Style.spacing.xxxl
    anchors.rightMargin: Style.spacing.md
    anchors.topMargin: Style.spacing.xxxl
    anchors.bottomMargin: Style.spacing.lg
    contentWidth: width
    contentHeight: body.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    interactive: contentHeight > height

    ScrollBar.vertical: ScrollBar {
      policy: ScrollBar.AsNeeded
      width: Style.space(8)
      background: Item {}
      contentItem: Rectangle {
        implicitWidth: Style.space(4)
        radius: width / 2
        color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, parent.pressed ? 0.5 : parent.hovered ? 0.38 : 0.24)
        visible: details.contentHeight > details.height
      }
    }

    Column {
      id: body
      // Room on the right for the scrollbar, constant so wrapping never jumps.
      width: details.width - Style.space(12)
      spacing: Style.spacing.xxl

      // ---- preview ----
      Rectangle {
        width: parent.width
        // Capped so the facts below stay in view.
        height: Math.round(Math.min(width * 0.62, Style.space(root.isAudio || root.isDocument ? 120 : 220)))
        radius: Style.cornerRadius > 0 ? Math.min(Style.cornerRadius, Style.space(6)) : 0
        color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.05)
        clip: true

        Image {
          id: preview
          anchors.fill: parent
          anchors.margins: 1
          source: root.previewPath !== "" ? Model.fileUri(root.previewPath) : ""
          asynchronous: true
          cache: false
          fillMode: Image.PreserveAspectFit
          sourceSize.width: Math.min(1024, Math.round(width * 2))
          sourceSize.height: Math.min(1024, Math.round(height * 2))
          opacity: status === Image.Ready ? 1 : 0
          Behavior on opacity { NumberAnimation { duration: Style.duration(160) } }
        }

        Column {
          visible: preview.status !== Image.Ready
          anchors.centerIn: parent
          spacing: Style.spacing.sm
          Text {
            anchors.horizontalCenter: parent.horizontalCenter
            textFormat: Text.PlainText
            text: Model.icon(root.isVideo ? "videoFile" : root.isAudio ? "musicFile"
                             : root.isDocument ? (root.row.format === "pdf" ? "pdfFile" : "document")
                             : root.isArchiveCat && root.row ? (root.row.kind === "folder" ? "folderItem"
                                                    : root.row.kind === "archive" ? "zipBox" : "file")
                             : "file")
            color: root.dim
            font.family: Style.font.family
            font.pixelSize: Style.font.display * 1.4
          }
          Text {
            anchors.horizontalCenter: parent.horizontalCenter
            textFormat: Text.PlainText
            text: root.row ? Model.formatLabel(root.row.format) : ""
            color: root.muted
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            font.bold: true
          }
          Small {
            anchors.horizontalCenter: parent.horizontalCenter
            text: root.isArchiveCat && root.row ? (root.row.kind === "folder" ? "folder"
                                       : root.row.kind === "archive" ? (Model.archiveSummary(root.srcMedia) || "archive")
                                       : "file")
                : root.isDocument ? (Model.documentSummary(root.srcMedia) || "document")
                : root.isVideo ? (Model.videoDetail(root.srcMedia) || "video") + " · no preview"
                : root.isAudio ? (root.srcMedia && !root.srcMedia.error && root.srcMedia.duration !== null
                                  ? Model.formatDuration(root.srcMedia.duration)
                                    + (root.srcMedia.audioStreams === 0 ? " · no audio track" : (root.row && root.row.kind === "video") ? " · audio track" : "")
                                  : (root.row && root.row.kind === "video") ? "video · audio track is converted" : "audio")
                : preview.status === Image.Loading ? "loading preview…"
                : root.previewPath === "" ? "no preview for this format"
                : "preview unavailable"
          }
        }

        Rectangle {
          visible: preview.status === Image.Ready
          anchors.left: parent.left
          anchors.bottom: parent.bottom
          anchors.margins: Style.spacing.md
          width: tag.implicitWidth + Style.spacing.lg * 2
          height: tag.implicitHeight + Style.spacing.xs * 2
          radius: height / 2
          color: Qt.rgba(Commons.Color.background.r, Commons.Color.background.g, Commons.Color.background.b, 0.75)
          Small { id: tag; anchors.centerIn: parent; text: root.previewOutput ? "OUTPUT" : "ORIGINAL"; font.bold: true }
        }
      }

      // ---- identity ----
      Column {
        width: parent.width
        spacing: Style.spacing.xxs
        Text {
          width: parent.width
          textFormat: Text.PlainText
          text: root.row ? root.row.name : ""
          wrapMode: Text.WrapAtWordBoundaryOrAnywhere
          color: root.fg
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          font.bold: true
        }
        Small {
          visible: root.done && !!root.job.outputName
          width: parent.width
          text: root.done ? "→ " + root.job.outputName : ""
          color: root.fg
        }
        Small {
          width: parent.width
          text: !root.row ? "" : root.isArchiveCat
                ? (root.app.archiveMode === "create"
                   ? "Part of " + (root.app.archiveName || root.app.defaultArchiveName) + "."
                     + (Model.isSingleArchive(root.app.target) ? root.row.name + "." : "") + root.app.target
                   : root.app.archiveMode === "extract" ? Model.formatLabel(root.row.format) + " → folder"
                   : Model.formatLabel(root.row.format) + " → " + Model.targetLabel(root.app.target))
                : [Model.formatLabel(root.row.format) + " → " + Model.targetLabel(root.app.target),
                                  root.isDocument ? Model.documentSummary(root.srcMedia)
                                  : root.isVideo ? Model.videoSummary(root.srcMedia)
                                  : root.isAudio ? Model.audioSummary(root.srcMedia) : (root.app.dims[root.row.path] || ""),
                                  root.app.strip && !root.isDocument ? (root.isAudio ? "tags stripped" : "metadata stripped") : ""]
                                  .filter(function(s) { return s !== "" }).join(" · ")
        }
      }

      // ---- sizes (actual sizes only; the converted bar appears once a file exists) ----
      Column {
        width: parent.width
        spacing: Style.spacing.sm

        Small { text: "SIZE COMPARISON"; font.bold: true; font.letterSpacing: 1; color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.62) }

        Item {
          width: parent.width; height: origLabel.implicitHeight
          Small { id: origLabel; text: "Original" }
          Small {
            anchors.right: parent.right
            color: root.fg
            text: root.row ? Model.formatBytes(root.job && root.job.inputBytes !== null ? root.job.inputBytes : root.row.size) : ""
          }
        }
        SizeMeter { width: parent.width; fg: root.fg; ratio: 1; tone: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.45) }

        Item {
          width: parent.width; height: Math.max(outLabel.implicitHeight, outValue.implicitHeight)
          Small { id: outLabel; text: "Converted" }
          Small {
            anchors.right: parent.right
            width: parent.width - outLabel.implicitWidth - Style.spacing.lg
            horizontalAlignment: Text.AlignRight
            id: outValue
            color: root.done ? root.fg : root.muted
            font.bold: root.done
            text: Model.convertedDetail(root.row)
          }
        }
        // Only a real output gets a meter; nothing is drawn for a result that doesn't exist.
        SizeMeter {
          visible: root.done
          width: parent.width
          fg: root.fg
          ratio: root.done && root.job.inputBytes ? root.job.outputBytes / root.job.inputBytes : 0
        }
      }

      // ---- audio details (advanced; dashboard only hosts the inspector) ----
      Column {
        visible: root.isVideo
        width: parent.width
        spacing: Style.spacing.xxs
        Small { width: parent.width; text: "Video    " + root.videoLine(root.srcMedia) }
        Small { width: parent.width; text: "Audio    " + (root.srcMedia && !root.srcMedia.error && root.srcMedia.audioStreams === 0 ? "none" : root.mediaLine(root.srcMedia)) }
        Small { visible: root.done; width: parent.width; text: "Output   " + root.videoLine(root.outMedia) }
        Small {
          width: parent.width
          text: root.app.videoMode === "copy"
                ? "Mode     Copy streams · video and audio unchanged"
                : "Preset   " + Model.QUALITIES.filter(function(q) { return q.value === root.app.quality })[0].label
                  + " · " + Model.presetDetail(root.app.target, root.app.quality, "video", root.app.videoCodec)
                  + (root.app.target === "gif" ? "" : " · " + Model.resolutionLabel(root.app.resolution))
        }
      }
      // ---- archives ----
      Column {
        visible: root.isArchiveCat
        width: parent.width
        spacing: Style.spacing.xxs
        Small {
          visible: root.app.archiveMode === "create"
          width: parent.width
          text: !root.row ? "" : "Archive  " + (Model.isSingleArchive(root.app.target)
                               ? root.row.name + "." + root.app.target
                               : (root.app.archiveName || root.app.defaultArchiveName) + "." + root.app.target)
                + " · " + Model.plural(root.app.visibleFiles.length, "item")
        }
        Small {
          visible: root.app.archiveMode === "create"
          width: parent.width
          text: "Saved in " + (Model.archiveDestination(root.app.visibleFiles, root.app.outputDir) || "—")
                + (Model.archiveDestinationNote(root.app.visibleFiles, root.app.outputDir)
                   ? " (" + Model.archiveDestinationNote(root.app.visibleFiles, root.app.outputDir) + ")" : "")
        }
        Small {
          visible: root.app.archiveMode !== "create" && !!root.row && root.row.kind === "archive"
          width: parent.width
          text: "Contents " + root.archiveLine(root.srcArchive)
        }
        Small {
          visible: root.app.archiveMode !== "create" && !!root.srcArchive && !root.srcArchive.singleFile
                   && !root.srcArchive.encrypted
          width: parent.width
          text: "Size     " + root.ratioLine(root.srcArchive)
        }
        Small {
          visible: root.app.archiveMode !== "create" && !!root.srcArchive
          width: parent.width
          text: "Encrypted " + Model.encryptionSummary(root.srcArchive)
                + (root.srcArchive && root.srcArchive.encrypted ? " · password needed" : "")
        }
        // This archive's own password (for this run only; else the batch password).
        Row {
          visible: root.app.archiveMode !== "create" && !!root.srcArchive && root.srcArchive.encrypted && !root.done
          spacing: Style.spacing.md
          Small { anchors.verticalCenter: parent.verticalCenter; text: "Password" }
          TextField {
            anchors.verticalCenter: parent.verticalCenter
            width: Style.space(180)
            foreground: root.fg
            // echoMode set directly: the kit's masked letter spacing loops on font
            echoMode: root.app.showPasswords ? TextInput.Normal : TextInput.Password
            verticalPadding: Style.spacing.xxs
            placeholderText: root.app.batchPassword ? "batch password" : "this archive's password"
            text: root.row ? (root.app.archivePasswords[root.row.path] || "") : ""
            onTextEdited: if (root.row) root.app.setArchivePassword(root.row.path, text)
          }
        }
        Small {
          visible: root.app.archiveMode === "extract" && !root.done && !!root.row && root.row.kind === "archive"
          width: parent.width
          text: !root.row ? "" : "Into     " + (root.app.outputDir || Model.dirName(root.row.path)) + "/"
                + Model.archiveStem(root.row.path) + (Model.isSingleArchive(root.row.format) ? "" : "/")
        }
        Small {
          visible: root.done && !!root.outArchive
          width: parent.width
          text: "Output   " + root.archiveLine(root.outArchive)
        }
        Small {
          visible: root.done && root.app.archiveMode !== "extract" && !!root.outArchive
          width: parent.width
          text: "Output encrypted " + Model.encryptionSummary(root.outArchive)
        }
        Small {
          visible: root.app.archiveMode === "create" && root.app.encrypting && !root.done
          width: parent.width
          text: "Encryption AES-256" + (root.app.target === "7z" && root.app.encryptNames ? " · names hidden" : " · names readable")
        }
        Small {
          visible: !!root.srcArchive && root.srcArchive.unsafe.length > 0
          width: parent.width
          wrapMode: Text.Wrap
          color: Commons.Color.urgent
          text: root.srcArchive && root.srcArchive.unsafe.length > 0 ? "Unsafe: " + root.srcArchive.unsafe[0] : ""
        }
        // A short, bounded look inside (from `info`; nothing is extracted).
        Repeater {
          model: root.app.archiveMode !== "create" && root.srcArchive ? root.srcArchive.entries.slice(0, 6) : []
          delegate: Small {
            required property var modelData
            width: body.width
            elide: Text.ElideMiddle
            wrapMode: Text.NoWrap
            color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.68)
            text: "  " + modelData.name
          }
        }
        Small {
          visible: root.app.archiveMode !== "create" && !!root.srcArchive && root.srcArchive.entryCount > 6
          width: parent.width
          color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.68)
          text: root.srcArchive ? "  … " + (root.srcArchive.entryCount - 6) + " more" : ""
        }
      }
      Column {
        visible: root.isDocument
        width: parent.width
        spacing: Style.spacing.xxs
        Small { width: parent.width; text: "Type     " + Model.conversionKind(root.row ? root.row.format : "", root.app.target) }
        Small { width: parent.width; text: "Source   " + root.documentLine(root.srcMedia) }
        Small { visible: root.done; width: parent.width; text: "Output   " + root.documentLine(root.outMedia) }
      }
      Column {
        visible: root.isAudio
        width: parent.width
        spacing: Style.spacing.xxs
        Small { width: parent.width; text: "Source   " + root.mediaLine(root.srcMedia) }
        Small {
          visible: root.done
          width: parent.width
          text: "Output   " + root.mediaLine(root.outMedia)
        }
        Small {
          width: parent.width
          text: "Preset   " + (Model.qualityApplies(root.app.target, root.app.category)
                ? Model.QUALITIES.filter(function(q) { return q.value === root.app.quality })[0].label
                  + (Model.presetDetail(root.app.target, root.app.quality, root.app.category) ? " · " + Model.presetDetail(root.app.target, root.app.quality, root.app.category) : "")
                : "Lossless · no preset")
        }
      }

      // ---- problems ----
      Column {
        visible: !!root.job && (!!root.job.error || root.job.warnings.length > 0)
        width: parent.width
        spacing: Style.spacing.xs
        Text {
          visible: !!root.job && !!root.job.error
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.job && root.job.error ? Model.icon("alert") + " " + root.job.error.message : ""
          color: root.row && root.row.status === "failed" ? Commons.Color.urgent : root.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.bodySmall
        }
        Small {
          visible: !!root.job && !!root.job.error && root.job.error.hint !== ""
          width: parent.width
          wrapMode: Text.Wrap
          text: root.job && root.job.error ? root.job.error.hint : ""
        }
        Repeater {
          model: root.job ? root.job.warnings : []
          delegate: Small {
            required property var modelData
            width: body.width
            wrapMode: Text.Wrap
            text: "warning: " + modelData.message
            font.italic: true
          }
        }
      }

      // ---- output ----
      Small {
        visible: root.done
        width: parent.width
        text: root.done ? root.job.output : ""
      }
    }
  }

  // ---- actions: pinned, always reachable ----
  Rectangle {
    visible: !!root.row && details.contentHeight > details.height
    anchors.left: actionBar.left
    anchors.right: parent.right
    anchors.rightMargin: Style.spacing.xxxl
    anchors.bottom: actionBar.top
    anchors.bottomMargin: Style.spacing.sm
    height: 1
    color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.08)
  }
  Row {
    id: actionBar
    visible: !!root.row
    anchors.left: parent.left
    anchors.bottom: parent.bottom
    anchors.leftMargin: Style.spacing.xxxl
    anchors.bottomMargin: Style.spacing.xxxl
    spacing: Style.spacing.md
    GhostButton {
      enabled: root.actionPath !== ""
      iconText: Model.icon("open")
      text: root.done ? "Open" : "Open original"
      tooltipText: root.actionPath
      onClicked: root.app.openFile(root.actionPath)
    }
    GhostButton {
      enabled: root.actionPath !== ""
      iconText: Model.icon("folder")
      text: "Show in folder"
      onClicked: root.app.showInFolder(root.actionPath)
    }
  }
}
