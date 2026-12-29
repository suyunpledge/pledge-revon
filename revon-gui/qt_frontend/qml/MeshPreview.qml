import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick3D
import QtQuick3D.AssetUtils

Item {
    id: surface
    objectName: "meshStage"
    property url assetUrl: ""
    property int triangles: 0
    property real yaw: -18
    property real tilt: 7
    property real zoom: 1
    property vector3d center: Qt.vector3d(0,0,0)
    property vector3d extent: Qt.vector3d(1,1,1)
    readonly property real span: Math.max(.000001,extent.x,extent.y,extent.z)
    readonly property real fit: Math.max(extent.y,Math.max(extent.x,extent.z)
                                          * view.height/Math.max(1,view.width)) / span
    readonly property bool ready: importer.status === RuntimeLoader.Success && span > .000001
    signal failed(string message)
    activeFocusOnTab: true
    clip: true
    Accessible.role: Accessible.Graphic
    Accessible.name: "旋转查看 3D 模型。方向键旋转，加减键缩放，Home 复位。"

    function reset() { yaw = -18; tilt = 7; zoom = 1 }
    function scaleBy(value) { zoom = Math.min(4,Math.max(.6,zoom * value)) }
    function lift(delta) { tilt = Math.max(-84,Math.min(84,tilt+delta)) }
    function preset(angle) { yaw = angle; tilt = 0; zoom = 1 }
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Left) yaw -= 12
        else if (event.key === Qt.Key_Right) yaw += 12
        else if (event.key === Qt.Key_Up) lift(-8)
        else if (event.key === Qt.Key_Down) lift(8)
        else if (event.key === Qt.Key_Plus || event.key === Qt.Key_Equal) scaleBy(1.2)
        else if (event.key === Qt.Key_Minus) scaleBy(1/1.2)
        else if (event.key === Qt.Key_Home || event.key === Qt.Key_0) reset()
        else return
        event.accepted = true
    }
    Rectangle {
        anchors.fill: parent
        radius: 12
        gradient: Gradient {
            GradientStop { position: 0; color: "#202b41" }
            GradientStop { position: 1; color: "#101722" }
        }
        border.color: surface.activeFocus ? Theme.focusRing : "#33425b"
    }
    View3D {
        id: view
        anchors { top: parent.top; left: parent.left; right: parent.right; bottom: toolbar.top; margins: 4 }
        environment: SceneEnvironment {
            backgroundMode: SceneEnvironment.Transparent
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.Medium
        }
        PerspectiveCamera {
            z: 290; clipNear: 2; clipFar: 760
            fieldOfView: Math.min(110, Math.max(3, Math.atan(.211 * surface.fit/surface.zoom) * 360 / Math.PI))
        }
        DirectionalLight { eulerRotation.x: -28; eulerRotation.y: -33; brightness: 1.1; ambientColor: "#747686" }
        DirectionalLight { eulerRotation.x: 12; eulerRotation.y: 46; brightness: .59; color: "#dceaff" }
        DirectionalLight { eulerRotation.x: -48; eulerRotation.y: 161; brightness: .86; color: "#fff2dc" }
        Node {
            eulerRotation.x: surface.tilt
            Node {
                eulerRotation.y: surface.yaw
                Node {
                    readonly property real ratio: 100 / surface.span
                    scale: Qt.vector3d(ratio,ratio,ratio)
                    RuntimeLoader {
                        id: importer
                        objectName: "meshImporter"
                        source: surface.assetUrl
                        position: Qt.vector3d(-surface.center.x,-surface.center.y,-surface.center.z)
                        onBoundsChanged: {
                            const a = bounds.minimum, b = bounds.maximum
                            if (b.x>a.x || b.y>a.y || b.z>a.z) {
                                surface.center = a.plus(b).times(.5)
                                surface.extent = b.minus(a)
                            }
                        }
                        onStatusChanged: {
                            if (status === RuntimeLoader.Error)
                                Qt.callLater(function() { surface.failed("三维视图不可用，保留四视图。") })
                        }
                    }
                }
            }
        }
        MouseArea {
            id: orbit
            objectName: "orbitModel"
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton
            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
            property real lastX: 0
            property real lastY: 0
            onPressed: mouse => {
                surface.forceActiveFocus()
                lastX = mouse.x; lastY = mouse.y
            }
            onPositionChanged: mouse => {
                if (!pressed) return
                surface.yaw = (surface.yaw + (mouse.x-lastX)*.6) % 360
                surface.lift((mouse.y-lastY)*.48)
                lastX = mouse.x; lastY = mouse.y
            }
            onWheel: wheel => {
                const delta = wheel.angleDelta.y || wheel.pixelDelta.y
                if (delta) surface.scaleBy(Math.pow(1.15,delta/120))
                wheel.accepted = true
            }
            onDoubleClicked: surface.reset()
        }
    }
    Column {
        id: toolbar
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom; anchors.bottomMargin: 9
        spacing: 5
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: surface.ready ? surface.triangles.toLocaleString(Qt.locale("zh_CN"),"f",0) + " 面  ·  " + Math.round(zoom*100) + "%" : "正在读取网格…"
            color: Theme.textMuted; font.pixelSize: 11
        }
        Row {
            spacing: 3
            IdeButton { text: "正面"; tip: "正视"; onClicked: surface.preset(0) }
            IdeButton { text: "侧面"; tip: "侧视"; onClicked: surface.preset(-90) }
            IdeButton { text: "背面"; tip: "背视"; onClicked: surface.preset(180) }
            IdeButton { visible: surface.width >= 260; glyph: "minus"; tip: "缩小"; onClicked: surface.scaleBy(1/1.2) }
            IdeButton { visible: surface.width >= 260; glyph: "plus"; tip: "放大"; onClicked: surface.scaleBy(1.2) }
            IdeButton { glyph: "refresh-cw"; tip: "复位 · 双击模型"; onClicked: surface.reset() }
        }
    }
}
