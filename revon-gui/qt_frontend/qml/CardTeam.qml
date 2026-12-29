import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Column {
    id: group
    property var feed
    required property var material
    property bool showEmpty:false
    signal settingsRequested()
    readonly property var members:feed?.team||[]
    visible:showEmpty||members.length>0
    spacing:7
    Text {width:parent.width; text:group.members.length?"子 Agent · "+group.members.filter(x=>x.phase==="done").length+" / "+group.members.length:"当前没有运行中的子 Agent。"
        textFormat:Text.PlainText; font.pixelSize:14;font.weight:Font.DemiBold;color:Theme.textPrimary }
    Repeater {
        model:group.members
        Rectangle {
            id:lane
            required property var modelData
            required property int index
            readonly property string phase:modelData.phase
            readonly property bool active:["running","paused","queued"].includes(phase)
            readonly property string label:({running:"执行中",queued:"待启动",paused:"已暂停",done:"已完成",
                                                  failed:"失败",stopped:"已终止",disconnected:"已结束"})[phase]||"已结束"
            width:group.width;height:61;radius:12;color:"#242c455d";border.color:"#285e8db1"
            RowLayout {
                anchors.fill:parent;anchors.margins:10;spacing:9
                Rectangle {width:8;height:8;radius:4;color:lane.phase==="done"?Theme.auroraTeal:lane.phase==="running"?Theme.accent:lane.phase==="paused"?Theme.ember:Theme.textMuted}
                ColumnLayout {
                    Layout.fillWidth:true; Layout.minimumWidth:0;spacing:3
                    Text {Layout.fillWidth:true;Layout.minimumWidth:0;elide:Text.ElideRight;text:lane.modelData.role; textFormat:Text.PlainText;color:Theme.textPrimary;font.pixelSize:14}
                    Text {Layout.fillWidth:true;Layout.minimumWidth:0;elide:Text.ElideRight;textFormat:Text.PlainText
                        text:lane.label+(lane.modelData.round>1?" · 复核 "+(lane.modelData.round-1):"")+(lane.modelData.detail?" · "+lane.modelData.detail:"")
                        color:Theme.textSecondary;font.pixelSize:12}
                }
                GlassButton {
                    objectName:"cardAgentPause_"+lane.index
                    material:group.material;visible:lane.active;embedded:true
                    text:lane.phase==="paused"?"继续":"暂停"
                    onClicked:group.feed.control(lane.modelData.uid,lane.phase==="paused"?"resume":"pause")
                }
                GlassButton {
                    objectName:"cardAgentStop_"+lane.index;material:group.material;visible:lane.active;embedded:true
                    text:"终止";danger:true;tip:"仅停止这一项，不中断其他 Agent"
                    onClicked:group.feed.control(lane.modelData.uid,"stop")
                }
            }
        }
    }
    Text {
        visible:group.members.some(x=>x.phase==="paused");width:parent.width;wrapMode:Text.Wrap
        color:Theme.textMuted;font.pixelSize:12;text:"暂停会暂缓本机读取与后续步骤。已发送的请求可能仍在服务端运行。"
    }
    GlassButton {
        visible:group.showEmpty && !group.members.length;material:group.material;glyph:"network";text:"Agent 协作设置"
        onClicked:{group.settingsRequested();workbench.navigate("agents")}
    }
}
