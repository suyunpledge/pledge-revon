import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: box
    required property var room
    readonly property var coach:room.coach
    readonly property bool retelling:room.page==="retell"
    readonly property bool reviewing:room.page==="response"
    readonly property var report:coach.history[room.selectedReview] || ({})
    readonly property string quote:room.selected||""
    readonly property var glass:room.glass
    property string explanation:""
    property string question:""
    spacing:12
    function restore() {
        if(reviewing){feed.contentY=0;return}
        input.text=retelling?explanation:question
        if(visible)input.forceActiveFocus()
    }
    onVisibleChanged:if(visible)Qt.callLater(restore)
    Connections {
        target:box.room
        function onLessonKeyChanged(){box.explanation="";box.question="";input.clear()}
        function onPageChanged(){if(box.visible)Qt.callLater(box.restore)}
    }
    RowLayout {
        Layout.fillWidth:true
        GlassButton {objectName:"foxBack"; material:box.glass;glyph:"chevron-left";text:"回白板";quiet:true
            onClicked:box.room.openMode("board")}
        Text {Layout.fillWidth:true; text:box.reviewing?(box.report.kind==="retell"?"复述点评":"白板答疑"):
                 box.retelling?"换你来讲":"举手提问"
            font.pixelSize:19; font.weight:Font.DemiBold; color:Theme.textPrimary}
        Text {text:"第 "+((box.room.course.position??0)+1)+" 节";font.pixelSize:13;color:Theme.auroraTeal}
    }
    Text {
        visible:!box.reviewing
        Layout.fillWidth:true;wrapMode:Text.Wrap; textFormat:Text.PlainText;maximumLineCount:5;elide:Text.ElideRight
        text:box.retelling?"不用照读课件。你能用自己的话解释「"+(box.room.card.title||"")+"」吗？试着补一个例子。":
             "「"+(box.quote || box.room.step.board || "")+"」"
        color:box.retelling?Theme.textBody:"#ffd393";font.pixelSize:15;lineHeight:1.16
    }
    ScrollView {
        visible:!box.reviewing
        Layout.fillWidth:true;Layout.fillHeight:true;Layout.minimumHeight:98;clip:true
        TextArea {
            id:input;objectName:"foxInput"
            padding:16;font.pixelSize:16;wrapMode:TextEdit.Wrap;textFormat:TextEdit.PlainText
            placeholderText:box.retelling?"我会这样给第一次学的人讲……":"我没想明白的是……"
            color:Theme.textPrimary;placeholderTextColor:Theme.textMuted; selectByMouse:true
            readOnly:box.coach.waiting
            onTextChanged:if(box.visible&&!box.reviewing) {
                if(box.retelling)box.explanation=text
                else box.question=text
            }
            background:Rectangle {radius:14;color:"#101a2c";border.color:input.activeFocus?"#638ab7":"#384e68"}
        }
    }
    Text {
        visible:!box.reviewing;Layout.fillWidth:true;wrapMode:Text.Wrap
        font.pixelSize:12;color:Theme.textMuted
        text:"提交后由当前模型在本对话中回复。本节保留最近四次答疑，不影响测验分数。"
    }
    RowLayout {
        visible:!box.reviewing;Layout.fillWidth:true
        Text {Layout.fillWidth:true;text:input.text.length+" / 1200";color:input.text.length>1200?Theme.ember:Theme.textMuted;font.pixelSize:12}
        GlassButton {
            visible:box.coach.waiting; material:box.glass;text:"停止";onClicked:controller.stop()
        }
        GlassButton {
            objectName:"foxSubmit";material:box.glass;primary:true
            text:box.coach.waiting?"正在听你讲…":box.retelling?"请狐娘点评":"发送提问"
            enabled:!controller.busy && !box.coach.waiting && input.text.trim().length>0 && input.text.length<=1200
            onClicked:{
                if(box.coach.submit(box.retelling?"retell":"ask",input.text,box.quote)) {
                    box.room.keepOpen=true
                }
            }
        }
    }
    Flickable {
        id:feed; visible:box.reviewing
        Layout.fillWidth:true; Layout.fillHeight:true; clip:true
        contentWidth:width; contentHeight:feedback.implicitHeight+8
        boundsBehavior:Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar{}
        Column {
            id:feedback; width:feed.width-14; spacing:10
            Text {
                width:parent.width; color:Theme.textMuted; font.pixelSize:13;textFormat:Text.PlainText
                text:box.report.quote?"选中「"+box.report.quote+"」":box.report.kind==="retell"?"你的复述":"你的问题"
                wrapMode:Text.Wrap
            }
            Text {
                width:parent.width; color:Theme.textBody; font.pixelSize:15;textFormat:Text.PlainText
                text:box.report.message||""; wrapMode:Text.Wrap
            }
            Repeater {
                model:box.report.lines||[]
                Rectangle {
                    id:lineItem
                    required property var modelData
                    width:feedback.width; height:part.height+24; radius:12
                    color:modelData.label==="需修正"||modelData.label==="还缺少"?"#26d7964c":modelData.label==="讲清了"?"#2043bfaa":"#204885ce"
                    Column {
                        id:part; x:14; y:12; width:parent.width-28;spacing:6
                        Text {text:lineItem.modelData.label;font.pixelSize:13;font.weight:Font.DemiBold
                            color:lineItem.modelData.label==="需修正"||lineItem.modelData.label==="还缺少"?Theme.ember:
                                  lineItem.modelData.label==="讲清了"?Theme.auroraTeal:Theme.activeIcon}
                        Text {
                            visible:!!lineItem.modelData.quote; width:parent.width;text:"「"+lineItem.modelData.quote+"」"
                            color:Theme.textSecondary;textFormat:Text.PlainText;font.pixelSize:14;wrapMode:Text.Wrap
                        }
                        Text {
                            width:parent.width; text:lineItem.modelData.text; font.pixelSize:15;lineHeight:1.18
                            color:Theme.textPrimary;textFormat:Text.PlainText;wrapMode:Text.Wrap
                        }
                    }
                }
            }
        }
    }
    RowLayout {
        visible:box.reviewing; Layout.fillWidth:true
        GlassButton {material:box.glass;glyph:"chevron-left";tip:"较新记录";enabled:box.room.selectedReview>0
            onClicked:{box.room.selectedReview--;feed.contentY=0}}
        Text {text:(box.room.selectedReview+1)+" / "+box.coach.history.length; font.pixelSize:12;color:Theme.textSecondary}
        GlassButton {material:box.glass;glyph:"chevron-right";tip:"更早记录";enabled:box.room.selectedReview+1<box.coach.history.length
            onClicked:{box.room.selectedReview++;feed.contentY=0}}
        Item {Layout.fillWidth:true}
        GlassButton {
            objectName:"foxPractice";material:box.glass;text:"针对性加练"
            visible:(box.report.lines||[]).some(x=>x.label==="需修正"||x.label==="还缺少")
            tip:"把需要修正的内容填入新课计划，确认后再备课"
            onClicked:box.room.practice(box.report.lines.filter(x=>x.label==="需修正"||x.label==="还缺少").map(x=>x.text).join("；"))
        }
        GlassButton {
            objectName:"foxAgain"; material:box.glass;selected:true
            text:box.report.kind==="retell"?"修改后再讲":"继续问"
            onClicked: {
                const r=box.report
                if(r.kind==="retell") {
                    box.explanation=r.message
                    box.room.openMode("retell")
                } else {
                    box.question=""
                    box.coach.go(r.step)
                    box.room.openMode("ask",r.quote)
                }
            }
        }
    }
}
