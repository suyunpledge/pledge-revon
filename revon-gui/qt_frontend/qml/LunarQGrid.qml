import QtQuick
import QtQuick.Controls
import "LunarMini.js" as Lunar

// Use a clipped thumbnail of the same pose the live pet will play. No
// full-size actor, animation clocks or off-tile children in the gallery.
Grid {
    id:grid
    required property var pets
    property var actor:null
    property string prefix:"try_q_"
    property string selected:""
    readonly property var sheets:pets.current.lunarSheets || ({})
    readonly property var choices:Lunar.actionList(sheets)
    signal chosen(string key)
    columns:4
    columnSpacing:8
    rowSpacing:7
    width:348
    Repeater {
        model:grid.visible ? grid.choices : []
        delegate:AbstractButton {
            id:choice
            required property var modelData
            readonly property string key:modelData[0]
            readonly property var region:Lunar.pose(modelData[2],modelData[3]).box
            readonly property bool marked:(grid.actor ? grid.actor.key : grid.selected)===key
            objectName:grid.prefix+key
            width:(grid.width-3*grid.columnSpacing)/4
            height:86
            text:modelData[1]
            Accessible.name:"Q 版 · "+text
            focusPolicy:Qt.StrongFocus
            hoverEnabled:true
            clip:true
            onClicked:{
                grid.selected=key
                grid.pets.play("q:"+key)
                grid.chosen(key)
            }
            background:Rectangle {
                radius:13
                border.color:choice.marked||choice.visualFocus ? "#ffda8b" :
                             choice.hovered ? "#c99399" : "#70485c"
                border.width:choice.marked ? 1.7 : 1
                gradient:Gradient {
                    GradientStop {position:0;color:choice.down ? "#922944" : choice.marked ? "#9e3c48" : choice.hovered ? "#68364a" : "#4d293e"}
                    GradientStop {position:1;color:choice.marked ? "#692135" : "#2c1b31"}
                }
            }
            contentItem:Item {
                Image {
                    anchors.horizontalCenter:parent.horizontalCenter
                    anchors.top:parent.top;anchors.topMargin:5
                    width:58;height:56
                    sourceClipRect:Qt.rect(choice.region[0],choice.region[1],choice.region[2],choice.region[3])
                    source:grid.sheets[choice.modelData[2]] || ""
                    fillMode:Image.PreserveAspectFit
                    asynchronous:true
                    cache:false
                    mipmap:true
                }
                Text {
                    anchors.horizontalCenter:parent.horizontalCenter
                    anchors.bottom:parent.bottom;anchors.bottomMargin:5
                    font.pixelSize:12
                    color:choice.marked ? "#ffe7a8" : "#fae6ed"
                    text:choice.text
                }
            }
        }
    }
}
