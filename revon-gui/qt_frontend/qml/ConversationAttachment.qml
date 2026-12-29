import QtQuick
import "AuroraAssets.js" as Art
import QtQuick.Controls

Item {
    id: card
    required property var attachment
    property bool removable: false
    signal activate()
    signal remove()
    width: Math.min(parent ? parent.width : 210, 210)
    height: 54

    Button {
        id: open
        objectName: card.removable ? "draftFilePreview" : "sentFilePreview"
        anchors.fill: parent
        anchors.rightMargin: card.removable ? 30 : 0
        enabled: !!card.attachment.previewUrl || (!!card.attachment.ref && !card.removable && !!card.attachment.image)
        ToolTip.visible: hovered && !!card.attachment.previewUrl
        ToolTip.text: "在本机预览"
        Accessible.name: card.attachment.name + "，" + card.attachment.status
        onClicked: card.activate()
        background: Rectangle {
            radius: 9
            color: open.hovered ? Theme.overlayCard : Theme.solidSurface
            border.color: open.activeFocus ? Theme.focusRing : Theme.solidBorder
        }
        contentItem: Row {
            spacing: 8
            Item {
                width: 36; height: 36
                Image {
                    anchors.fill: parent; visible: !!card.attachment.image
                    source: card.attachment.image || ""
                    fillMode: Image.PreserveAspectFit; asynchronous: true
                }
                Glyph {
                    anchors.centerIn: parent
                    visible: !card.attachment.image
                    width: 31; height: 31
                    name: visible ? Art.fileGlyph(card.attachment.name) : ""
                    ink: Theme.textMuted
                }
            }
            Column {
                width: Math.max(0, parent.width - 44)
                anchors.verticalCenter: parent.verticalCenter
                Text { width: parent.width; textFormat: Text.PlainText; elide: Text.ElideMiddle; color: Theme.textPrimary; text: card.attachment.name; font.pixelSize: 12 }
                Text { width: parent.width; elide: Text.ElideRight; color: Theme.textMuted; text: card.attachment.status; font.pixelSize: 11 }
            }
        }
    }
    ToolButton {
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: 29; height: 32
        text: "×"
        hoverEnabled: true
        contentItem: Text {
            text: parent.text
            font.pixelSize: 17
            color: parent.hovered || parent.activeFocus ? Theme.textPrimary : Theme.textMuted
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: width / 2
            color: parent.hovered || parent.activeFocus ? Theme.overlayCard : "transparent"
            border.width: parent.activeFocus ? 1 : 0
            border.color: Theme.focusRing
        }
        visible: card.removable
        Accessible.name: "移除附件 " + card.attachment.name
        onClicked: card.remove()
    }
}
