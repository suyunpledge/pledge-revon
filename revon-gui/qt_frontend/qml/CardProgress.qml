import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
Rectangle {
    id: strip
    property var steps:[]
    property var todos:[]
    property int elapsed:0
    readonly property int total:todos.length
    readonly property bool awaiting:controller.status.indexOf("等待")>=0
    readonly property int done:todos.filter(t=>t.status==="completed").length
    implicitHeight:60;radius:12;color:"#172944";border.color:"#4278a2b7"
    Timer {interval:500;repeat:true;running:strip.visible;triggeredOnStart:true;onTriggered:strip.elapsed=Math.max(0,Math.floor(controller.turnElapsedMs()/1000))}
    ColumnLayout {
        anchors.fill:parent;anchors.margins:12;spacing:8
        RowLayout {
            Layout.fillWidth:true
            Rectangle{width:7;height:7;radius:4;color:Theme.auroraTeal}
            Text {text:controller.status || "正在处理";textFormat:Text.PlainText;Layout.fillWidth:true;Layout.minimumWidth:0;elide:Text.ElideRight;color:Theme.textPrimary;font.pixelSize:13}
            Text {text:(strip.total?strip.done+"/"+strip.total+" 项":strip.steps.length+" 个步骤")+"  ·  "+Math.floor(strip.elapsed/60)+":"+String(strip.elapsed%60).padStart(2,"0");color:Theme.textSecondary;font.pixelSize:12}
        }
        Rectangle {
            id:bar
            Layout.fillWidth:true;Layout.preferredHeight:4;radius:2;clip:true;color:"#425676"
            property real fraction:0
            NumberAnimation on fraction {
                running:strip.visible && !strip.total && !strip.awaiting && !controller.reduceMotion
                from:-0.28;to:1;duration:1900;loops:Animation.Infinite
            }
            Rectangle {
                width:strip.total?bar.width*strip.done/strip.total:strip.awaiting?bar.width:bar.width*.28
                x:strip.total||strip.awaiting?0:bar.fraction*bar.width
                height:4;radius:2;color:strip.awaiting?Theme.ember:Theme.auroraTeal
            }
        }
    }
}
