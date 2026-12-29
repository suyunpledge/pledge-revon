import QtQuick
import "AuroraAssets.js" as Art

// A single native, clipped image. No blur, offscreen layer or per-frame sampling.
Item {
    id: artwork
    required property string scene
    property color ground: "#0c122b"
    readonly property bool symbol: ["terminalStar","fox","cloudStar"].includes(scene)
    property bool feather: !symbol
    readonly property var area: Art.regions[scene]
    readonly property bool ready: picture.status === Image.Ready
    implicitWidth: 96
    implicitHeight: area ? Math.round(implicitWidth * area[3] / area[2]) : 96
    Accessible.ignored: true

    Image {
        id: picture
        objectName: "auroraArt_" + artwork.scene
        anchors.centerIn: parent
        width: artwork.area ? Math.min(artwork.width, artwork.height * artwork.area[2] / artwork.area[3]) : 0
        height: artwork.area ? width * artwork.area[3] / artwork.area[2] : 0
        source: !artwork.visible || !artwork.area ? ""
                : artwork.symbol ? "../office/brand/" + artwork.scene + ".svg"
                : "../office/brand/revon-fox.png"
        sourceClipRect: !artwork.symbol && artwork.area ? Qt.rect(artwork.area[0], artwork.area[1], artwork.area[2], artwork.area[3]) : Qt.rect(0,0,0,0)
        asynchronous: true
        cache: true
        mipmap: true
        smooth: true
        fillMode: Image.PreserveAspectFit
        readonly property color clear: Qt.rgba(artwork.ground.r, artwork.ground.g, artwork.ground.b, 0)
        Rectangle {
            visible: artwork.feather
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: artwork.ground }
                GradientStop { position: .12; color: picture.clear }
                GradientStop { position: .88; color: picture.clear }
                GradientStop { position: 1; color: artwork.ground }
            }
        }
        Rectangle {
            visible: artwork.feather
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0; color: artwork.ground }
                GradientStop { position: .064; color: picture.clear }
                GradientStop { position: .94; color: picture.clear }
                GradientStop { position: 1; color: artwork.ground }
            }
        }
    }
}
