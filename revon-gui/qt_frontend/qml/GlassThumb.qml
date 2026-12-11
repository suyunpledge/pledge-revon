import QtQuick

Item {
    id: thumb
    required property Item rail
    // Centre of the lens in the rail's local coordinates.
    required property point railCenter
    property var material: null
    property bool held: false
    property bool hot: false
    property bool keyboardFocus: false
    property size restingSize: Qt.size(21, 17)
    readonly property bool opaque: !!material && material.solid
    readonly property bool reduced: !!material && material.reduced
    readonly property bool optics: held && !!material && material.hardware && !opaque
    property real expansion: held ? 1 : hot ? 0.22 : 0
    Behavior on expansion {
        enabled: !thumb.reduced
        NumberAnimation { duration: 130; easing.type: Easing.OutCubic }
    }

    Rectangle {
        anchors.fill: shell; anchors.margins: -1
        radius: height / 2; color: "transparent"; border.color: "#88203145"
    }
    Rectangle {
        id: shell
        anchors.centerIn: parent
        width: Math.min(thumb.width, thumb.restingSize.width + 9 * thumb.expansion)
        height: Math.min(thumb.height, thumb.restingSize.height + 4 * thumb.expansion)
        radius: height / 2
        antialiasing: true
        gradient: Gradient {
            GradientStop { position: 0; color: thumb.opaque ? "#edf3f9" : "#e4ecf5fb" }
            GradientStop { position: 0.38; color: thumb.opaque ? "#c2cedd" : "#a8bccddf" }
            GradientStop { position: 0.68; color: thumb.opaque ? "#9caec2" : "#905b7390" }
            GradientStop { position: 1; color: thumb.opaque ? "#c7d6e6" : "#d6c2d4e4" }
        }
        border.color: "#d8ecf5ff"
        Loader {
            anchors.fill: parent
            active: thumb.optics
            sourceComponent: Component {
                ShaderEffect {
                    objectName: "railLens"
                    property vector2d lensSize: Qt.vector2d(width, height)
                    property vector2d railSize: Qt.vector2d(thumb.rail.width, thumb.rail.height)
                    property vector2d railCenter: Qt.vector2d(thumb.railCenter.x, thumb.railCenter.y)
                    property real strength: thumb.material ? thumb.material.strength : 0
                    // Only the rail is captured. The lens is a sibling and cannot feed back.
                    property var railTexture: ShaderEffectSource {
                        sourceItem: thumb.rail
                        smooth: true
                        visible: false
                    }
                    fragmentShader: "../shaders/rail_lens.frag.qsb"
                }
            }
        }
        Rectangle {
            anchors.fill: parent; anchors.margins: -3
            visible: thumb.keyboardFocus
            radius: height / 2; color: "transparent"
            border.width: Theme.focusRingWidth; border.color: Theme.focusRing
        }
    }
}
