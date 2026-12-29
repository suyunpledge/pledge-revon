import QtQuick
import QtQuick.Controls

AbstractButton {
    id: action
    property bool primary: false
    property bool small: false
    property string tip: ""
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.name: text
    Accessible.description: tip
    implicitWidth: Math.ceil(caption.implicitWidth) + (small ? 18 : 28)
    implicitHeight: small ? 30 : 36
    opacity: enabled ? 1 : .5
    background: Rectangle {
        radius: action.small ? 10 : height / 2
        color: action.primary ? (action.down ? "#b7cede" : action.hovered ? "#ffffff" : "#e9f1fa") :
               action.down ? "#35546f" : action.hovered ? "#2a4057" : "#143a5770"
        border.color: action.visualFocus ? Theme.focusRing : action.primary ? "transparent" : "#475e7992"
        border.width: action.visualFocus ? 2 : 1
    }
    contentItem: Text {
        id: caption
        text: action.text
        textFormat: Text.PlainText
        font.pixelSize: 13
        font.weight: action.primary ? Font.DemiBold : Font.Medium
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        color: action.primary ? "#102039" : Theme.textBody
    }
    ToolTip.visible: hovered && !!tip
    ToolTip.delay: 600
    ToolTip.text: tip
    HoverHandler { cursorShape: parent.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
}
