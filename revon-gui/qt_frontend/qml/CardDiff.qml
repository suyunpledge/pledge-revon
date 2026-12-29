import QtQuick
import QtQuick.Controls

Rectangle {
    id: panel
    required property string patch
    radius:11; color:"#0c1522";clip:true
    implicitHeight:Math.max(66, Math.min(280,(patch.split("\n").length)*23+23))
    ListView {
        id: lines;objectName:"cardDiffLines"
        anchors.fill:parent;anchors.margins:7
        model:panel.patch.split("\n");clip:true
        boundsBehavior:Flickable.StopAtBounds
        flickableDirection:Flickable.AutoFlickDirection
        contentWidth:Math.max(width,Math.min(20000,model.reduce((w,line)=>Math.max(w,line.length),0)*12+28))
        ScrollBar.vertical:AppScrollBar{}
        ScrollBar.horizontal:AppScrollBar{}
        delegate:Rectangle {
            id:entry
            required property string modelData
            readonly property bool plus:modelData.startsWith("+")&&!modelData.startsWith("+++")
            readonly property bool minus:modelData.startsWith("-")&&!modelData.startsWith("---")
            width:lines.contentWidth;height:23
            color:plus?"#243aaf80":minus?"#30ce5769":"transparent"
            TextEdit {
                x:8;y:2;width:parent.width-16;height:20
                readOnly:true;selectByMouse:true;textFormat:TextEdit.PlainText;text:entry.modelData
                color:entry.plus?"#a2efd0":entry.minus?"#ffb1b7":entry.modelData.startsWith("@@")?"#a1ccf8":Theme.textBody
                font.family:"Consolas";font.pixelSize:13
            }
        }
    }
}
