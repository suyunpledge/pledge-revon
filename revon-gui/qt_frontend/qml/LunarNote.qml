import QtQuick

Rectangle {
    x:-16;y:-26;width:32;height:52
    radius:3;color:"#ba2924";border.color:"#772027";border.width:2.5
    Rectangle {anchors.fill:parent;anchors.margins:3;radius:1;color:"transparent";border.color:"#ef9f4f";border.width:1.6}
    Rectangle {x:6;y:16;width:20;height:20;rotation:45;color:"#ffcb70";radius:2}
    Text {
        anchors.centerIn:parent;text:"福";color:"#ad2821"
        font.family:"Microsoft YaHei UI";font.pixelSize:15;font.bold:true
    }
}
