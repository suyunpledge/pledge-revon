import QtQuick
import "AuroraMini.js" as Mini

// Sample the desktop companion's original reaction atlas with the same cell boundaries.
Item {
    id: fox
    property int frame: 0
    property bool animated: false
    property int emphasis: -1
    readonly property var box: Mini.rect(6, emphasis < 0 ? frame : emphasis)
    function respond() {
        if (!animated) return
        emphasis = frame === 2 ? 1 : 2
        settle.restart()
    }
    Timer { id:settle; interval:1050; onTriggered:fox.emphasis=-1 }
    Image {
        objectName:"foxMentorSprite"
        anchors.fill:parent
        source: fox.visible ? "../pets/aurora/reactions.png" : ""
        sourceClipRect: Qt.rect(fox.box[0],fox.box[1],fox.box[2],fox.box[3])
        smooth:true; mipmap:true; fillMode:Image.PreserveAspectFit
        asynchronous:true
    }
    TapHandler { enabled:fox.animated; onTapped:fox.respond() }
}
