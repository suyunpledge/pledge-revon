import QtQuick
import QtQuick.Templates as T

T.ScrollBar {
    id: bar
    implicitWidth: 10
    implicitHeight: 10
    padding: 2
    z: 5
    interactive: true
    hoverEnabled: true
    visible: policy !== T.ScrollBar.AlwaysOff && size > 0 && size < 1
    minimumSize: Math.min(0.5, 28 / Math.max(1, vertical ? availableHeight : availableWidth))
    Accessible.name: vertical ? qsTr("垂直滚动条") : qsTr("水平滚动条")

    background: Rectangle {
        radius: 5
        color: bar.hovered || bar.pressed ? "#28141c28" : "transparent"
        Behavior on color { ColorAnimation { duration: 140 } }
    }
    contentItem: Rectangle {
        radius: 3
        color: bar.pressed ? Theme.focusRing : bar.hovered ? "#a8c6e2f8" : "#5c9eb6cf"
        Behavior on color { ColorAnimation { duration: 140 } }
    }
}
