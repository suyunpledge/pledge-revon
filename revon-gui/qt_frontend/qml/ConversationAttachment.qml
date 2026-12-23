import QtQuick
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
        anchors.fill: parent
        anchors.rightMargin: card.removable ? 30 : 0
        enabled: !!card.attachment.ref && !card.removable && !!card.attachment.image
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
                Text { anchors.centerIn: parent; visible: !card.attachment.image; color: Theme.textMuted; text: "▤" }
            }
            Column {
                width: Math.max(0, parent.width - 44)
                anchors.verticalCenter: parent.verticalCenter
                Text { width: parent.width; elide: Text.ElideMiddle; color: Theme.textPrimary; text: card.attachment.name; font.pixelSize: 12 }
                Text { color: Theme.textMuted; text: card.attachment.status; font.pixelSize: 11 }
            }
        }
    }
    ToolButton {
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: 29; height: 32
        text: "×"
        visible: card.removable
        Accessible.name: "移除附件 " + card.attachment.name
        onClicked: card.remove()
    }
}
