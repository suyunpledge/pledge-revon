import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Column {
    id: group
    required property var refs
    property bool expanded:false
    spacing:7
    AbstractButton {
        id:toggle
        objectName:"writerSources"
        width:Math.min(group.width,caption.implicitWidth+70);height:34
        hoverEnabled:true
        Accessible.name:caption.text
        text:caption.text
        background:Rectangle {color:toggle.hovered?"#27445a":"#e1152738";border.color:toggle.visualFocus?Theme.focusRing:"#456076";radius:11}
        contentItem:RowLayout {
            spacing:7
            Glyph {Layout.leftMargin:9;name:"book-open";ink:Theme.auroraTeal;width:15;height:15}
            Text {id:caption;Layout.fillWidth:true;Layout.minimumWidth:0;color:Theme.textBody;font.pixelSize:13;elide:Text.ElideRight;textFormat:Text.PlainText
                  text:"本轮参考 "+group.refs.length+" 段　"+[...new Set(group.refs.map(r=>r.name))].join(" · ")}
            Glyph {Layout.rightMargin:8;name:group.expanded?"chevron-up":"chevron-down";width:14;height:14}
        }
        onClicked:group.expanded=!group.expanded
    }
    Repeater {
        model:group.expanded?group.refs:[]
        Rectangle {
            id:source
            required property var modelData
            width:group.width;height:info.implicitHeight+24;radius:12;color:"#ed132336";border.color:"#364c60"
            Column {
                id:info;x:14;y:12;width:parent.width-28;spacing:6
                Text {
                    width:parent.width;wrapMode:Text.Wrap;font.pixelSize:13;color:Theme.auroraTeal;font.weight:Font.DemiBold;textFormat:Text.PlainText
                    text:source.modelData.kind+"  ·  "+source.modelData.name+(source.modelData.heading?"  /  "+source.modelData.heading:"")+
                         (source.modelData.index?"  ·  第 "+source.modelData.index+" 段":"")+(source.modelData.pinned?"  ·  常驻":"")
                }
                TextEdit {
                    width:parent.width;text:source.modelData.text||"";textFormat:TextEdit.PlainText;wrapMode:TextEdit.Wrap
                    readOnly:true;selectByMouse:true;color:Theme.textBody;font.pixelSize:14
                }
            }
        }
    }
}
