import QtQuick

Item {
    id: glass
    required property var material
    property bool flat: false
    property real radius: 18
    property real emphasis: 0
    property real hoverAmount: 0
    property point pointer: Qt.point(width / 2, 0)
    property color tint: Theme.glassTint
    Behavior on hoverAmount { NumberAnimation { duration: glass.material.reduced ? 0 : 160; easing.type: Easing.OutCubic } }
    Behavior on emphasis { NumberAnimation { duration: glass.material.reduced ? 0 : 180; easing.type: Easing.OutCubic } }
    readonly property bool useShader: !flat && material.hardware && !material.solid
    // mapToItem alone does not subscribe to ancestor transforms. Read the chain
    // explicitly: Popup reparents its content into Overlay only when it opens.
    readonly property point scenePoint: {
        const epoch = material.epoch
        const transforms = []
        for (let item = glass; item; item = item.parent)
            transforms.push(item.x, item.y, item.width, item.height, item.scale, item.rotation)
        return mapToItem(material.scene, 0, 0)
    }
    Rectangle {
        anchors.fill: parent
        visible: !glass.useShader
        radius: glass.flat ? Math.min(glass.radius, 2) : glass.radius
        color: glass.flat ? (glass.emphasis >= 1 ? "#303b48" : glass.hoverAmount > 0 ? "#30353d" : glass.tint) : glass.emphasis > 0 ? Theme.solidSelected : Theme.solidSurface
        border.color: glass.flat ? "#689cdb" : Theme.solidBorder
        border.width: glass.flat ? (glass.emphasis > 0 && glass.emphasis < 1 ? 1 : 0) : glass.activeFocus ? 2 : 1
    }
    ShaderEffect {
        id: lens
        objectName: "glassShader"
        visible: glass.useShader
        x: -14; y: -14; width: glass.width + 28; height: glass.height + 28
        property var backgroundTexture: glass.material.raw
        property var blurredTexture: glass.material.blurred
        property vector2d surfaceSize: Qt.vector2d(glass.width, glass.height)
        property vector2d sceneSize: Qt.vector2d(glass.material.scene.width, glass.material.scene.height)
        property vector2d sceneOrigin: Qt.vector2d(glass.scenePoint.x, glass.scenePoint.y)
        property vector2d pointerPosition: glass.material.reduced ? Qt.vector2d(glass.width / 2, 0) : Qt.vector2d(glass.pointer.x, glass.pointer.y)
        property color tintColor: glass.tint
        property real cornerRadius: glass.radius
        property real shadowPadding: 14
        property real refractionStrength: 7 + glass.material.strength * 20
        property real frostAmount: 0.78 - glass.material.strength * 0.44
        property real hoverAmount: glass.hoverAmount
        property real selectedAmount: glass.emphasis
        fragmentShader: "../shaders/glass.frag.qsb"
        onStatusChanged: if (status === ShaderEffect.Error) console.error("Glass shader:", log)
    }
}
