import QtQuick
import QtQuick.Controls
import "LunarActions.js" as Actions

Grid {
    id: gallery
    required property var pets
    required property var player
    required property var keys
    columns:3
    rowSpacing:8
    columnSpacing:8
    Repeater {
        model:gallery.keys
        delegate: AbstractButton {
            id: choice
            required property string modelData
            readonly property string name:modelData
            readonly property bool selected:gallery.player?.actionKey===name
            readonly property bool stopping:selected && name==="lantern"
            readonly property bool waking:selected && name==="gold" && !!gallery.player?.sleeping
            objectName:"lunar_"+name
            width:110; height:116
            clip:true
            text:stopping ? "停止散步" : waking ? "叫醒雪狐" : Actions.title(name)
            Accessible.name:text
            focusPolicy:Qt.StrongFocus
            hoverEnabled:true
            onClicked:gallery.pets.play(waking ? "wake" : name)
            background:Rectangle {
                radius:14
                border.width:choice.selected || choice.visualFocus ? 1.5 : 1
                border.color:choice.selected || choice.visualFocus ? "#ffd69b" : choice.hovered ? "#ad756a" : "#674452"
                gradient:Gradient {
                    GradientStop {position:0; color:choice.down ? "#703144" : choice.selected ? "#813343" : choice.hovered ? "#5d3446" : "#49293a"}
                    GradientStop {position:1; color:choice.selected ? "#5c1e36" : "#2a1a2d"}
                }
            }
            contentItem:Item {
                Loader {
                    active:gallery.visible
                    x:parent.width/2
                    y:81
                    sourceComponent:LunarStrip {
                        boards:gallery.pets.current.lunarSheets || ({})
                        actionKey:choice.name
                        source:gallery.pets.current.lunarActions?.[actionKey] || ""
                        frame:Actions.clips[actionKey].preview
                        still:true
                        fitHeight:actionKey==="startle"?81:actionKey==="gold"?73:actionKey==="drop"?68:77
                    }
                }
                Text {
                    anchors.horizontalCenter:parent.horizontalCenter
                    anchors.bottom:parent.bottom; anchors.bottomMargin:5
                    text:choice.text
                    font.pixelSize:14
                    font.weight:choice.selected?Font.DemiBold:Font.Medium
                    color:choice.selected ? "#ffdea4" : "#fff1df"
                }
            }
        }
    }
}
