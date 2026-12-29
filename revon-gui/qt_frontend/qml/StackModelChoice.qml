import QtQuick
import QtQuick.Controls

AppComboBox {
    id: control
    textRole:"text"; valueRole:"key"
    iconSources:indexIcons(model || [], row=>row.key, row=>row.icon)
    rightPadding: 32
    padding: 8
    palette.text: "#e6effd"
    palette.buttonText: "#e6effd"
    palette.base: "#142031"
    palette.window: "#162337"
    palette.highlight: "#294466"
    palette.highlightedText: "#ffffff"
    background: Rectangle {
        color:control.hovered ? "#182b41" : "#101a28"
        radius:9
        border.color:control.visualFocus || control.popup.visible ? "#88bdfa" : "#34496a"
    }
    contentItem: Text {
        verticalAlignment:Text.AlignVCenter
        text:control.displayText; textFormat:Text.PlainText
        color:"#e7eff9"; font.pixelSize:14; elide:Text.ElideMiddle
    }
    indicator: Glyph {
        x: control.width-26; y:(control.height-height)/2
        width:16; height:16; ink:"#adbed5"; name:"chevron-down"
    }
    popup.background: Rectangle { color:"#152235"; border.color:"#425774"; radius:9 }
    popup.padding: 5
    popup.height: Math.min(244, Math.max(46,control.count * 38 + 10))
    delegate: ItemDelegate {
        required property int index
        width:ListView.view.width - 8; height:38
        highlighted:index===control.highlightedIndex
        text:control.textAt(index)
        icon.source:control.iconAt(index); icon.width:17; icon.height:17; icon.color:"transparent"
        palette.text: "#e6effd"; palette.buttonText:"#e6effd"; palette.highlightedText:"#ffffff"
        background: Rectangle {
            radius:6
            color: parent.highlighted || parent.hovered ? "#314d71" : (parent.index===control.currentIndex?"#233952":"transparent")
        }
    }
}
