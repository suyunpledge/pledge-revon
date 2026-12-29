import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AbstractButton {
    id: row
    required property var material
    property string glyph: "plug"
    property bool illustrated: false
    property url iconUrl: ""
    property string detail: ""
    property string status: ""
    property color statusColor: Theme.textMuted
    property color glyphInk: row.checked ? Theme.accent : Theme.textSecondary
    property color actionInk: row.checked ? Theme.accent : Theme.textDim
    property string actionGlyph: "chevron-right"
    implicitHeight: 48
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    padding: 12
    Accessible.name: text + (status ? "，" + status : "")
    background: GlassSurface {
        material: row.material; radius: 12; tint: "#38223042"
        emphasis: row.checked ? 0.65 : row.activeFocus ? 0.45 : 0
        hoverAmount: row.hovered ? 1 : 0; pointer: hoverPoint.point.position

    }
    HoverHandler { id: hoverPoint; cursorShape: Qt.PointingHandCursor }
    contentItem: RowLayout {
        spacing: 12
        Image {
            id: brand
            source: row.iconUrl; visible: status === Image.Ready
            Layout.preferredWidth: 20; Layout.preferredHeight: 20; fillMode: Image.PreserveAspectFit
            sourceSize.width: 20 * Screen.devicePixelRatio; sourceSize.height: 20 * Screen.devicePixelRatio
            asynchronous: true
        }
        Glyph {
            name: row.glyph; ink: row.glyphInk; visible: !brand.visible
            illustrated: row.illustrated; emphasized: row.illustrated && row.checked
            Layout.preferredWidth: 20; Layout.preferredHeight: row.illustrated ? 20 : 18
        }
        Text {
            objectName: "glassRowTitle"
            text: row.text.replace(/[\r\n\u2028\u2029]+/g, " ")
            textFormat: Text.PlainText; maximumLineCount: 1
            color: Theme.textPrimary; font.pixelSize: 14; font.weight: Font.Medium; elide: Text.ElideRight
            Layout.fillWidth: true; Layout.preferredWidth: 190
        }
        Text {
            objectName: "glassRowDetail"
            text: row.detail.replace(/[\r\n\u2028\u2029]+/g, " ")
            textFormat: Text.PlainText; maximumLineCount: 1
            color: Theme.textMuted; font.pixelSize: 12; elide: Text.ElideRight
            visible: row.width > 360 && !!text; Layout.fillWidth: true; Layout.preferredWidth: 280
        }
        Text { text: row.status; color: row.statusColor; font.pixelSize: 12; elide: Text.ElideRight; Layout.maximumWidth: 120; visible: !!text }
        Glyph { name: row.actionGlyph; ink: row.actionInk; Layout.preferredWidth: 15; Layout.preferredHeight: 15 }
    }
    Keys.onReturnPressed: clicked()
}
