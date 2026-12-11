import QtQuick
import QtQuick.Templates as T

T.Slider {
    id: control
    property var material: null
    property bool prominent: false
    readonly property real travel: Math.max(0, availableWidth - handle.width)
    function centerAt(visualFraction: real): real {
        return leftPadding + handle.width / 2 + visualFraction * travel
    }
    // One flag for each discrete value. Unavailable stops stay visible.
    property var stops: []
    implicitWidth: 160
    implicitHeight: 34
    padding: 2
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    opacity: enabled ? 1 : 0.55

    background: Rectangle {
        id: rail
        readonly property real cap: control.prominent ? height / 2 : 0
        x: control.centerAt(0) - cap
        y: control.topPadding + (control.availableHeight - height) / 2
        width: control.travel + 2 * cap
        height: control.prominent ? 24 : (control.stops.length ? 8 : 6)
        radius: height / 2
        color: "#344356"; border.color: "#67809a"
        Rectangle {
            width: control.position * control.travel + 2 * rail.cap; height: rail.height
            x: control.mirrored ? rail.width - width : 0
            radius: rail.radius
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: control.mirrored ? "#93d8e4" : Theme.accent }
                GradientStop { position: 1; color: control.mirrored ? Theme.accent : "#93d8e4" }
            }
        }
        Repeater {
            model: control.stops
            Rectangle {
                required property bool modelData
                required property int index
                readonly property real fraction: index / Math.max(1, control.stops.length - 1)
                x: control.centerAt(control.mirrored ? 1 - fraction : fraction) - rail.x - width / 2
                anchors.verticalCenter: parent.verticalCenter
                width: modelData ? 6 : 4; height: width; radius: width / 2
                color: modelData ? "#e5f2fb" : "#526579"
                border.width: 1; border.color: "#34485b"
            }
        }
    }
    handle: GlassThumb {
        width: control.prominent ? 38 : 32; height: control.prominent ? 34 : 26
        restingSize: control.prominent ? Qt.size(28, 28) : Qt.size(21, 17)
        x: control.centerAt(control.visualPosition) - width / 2
        y: control.topPadding + (control.availableHeight - height) / 2
        rail: control.background
        railCenter: Qt.point(control.centerAt(control.visualPosition) - rail.x, rail.height / 2)
        material: control.material
        held: control.pressed; hot: control.hovered; keyboardFocus: control.visualFocus
    }
}
