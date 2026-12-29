import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: setup
    required property var host
    property int level:0
    property int count:3
    property bool remote:false
    property bool confirmSend:false
    readonly property var online: host.service.online
    readonly property var job: online.state
    readonly property bool compact: host.small
    readonly property string requestText: topic.text.trim() + "\n" + ["从零开始","已有基础","考前复习"][level] + "，共 " + count + " 节。"
    spacing:compact ? 14 : 24
    onRequestTextChanged:confirmSend=false
    onVisibleChanged:if (!visible) confirmSend=false
    Connections {
        target: controller
        property string scope:controller.sessionId
        function onChanged(){
            if (scope!==controller.sessionId) {
                scope=controller.sessionId
                topic.clear()
                setup.confirmSend=false
                setup.remote=false
            }
        }
    }
    Flickable {
        Layout.fillWidth:true; Layout.fillHeight:true; Layout.preferredWidth:490; Layout.minimumWidth:320
        contentWidth:width;contentHeight:form.implicitHeight
        clip:true; boundsBehavior:Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        ColumnLayout {
            id: form
            width:parent.width-12; spacing:setup.compact ? 9 : 14
            Text {
                text:"你想学会什么？"; font.pixelSize:setup.compact?21:25; font.weight:Font.DemiBold; color:Theme.textPrimary
            }
            Text {
                Layout.fillWidth:true; text:"选个主题，按你的基础定制问题、提示与讲解。"
                color:Theme.textSecondary; font.pixelSize:13; wrapMode:Text.Wrap
            }
            TextArea {
                id:topic
                objectName:"tutorTopic"
                Layout.fillWidth:true; Layout.preferredHeight:setup.compact ? 76 : 96
                placeholderText:"例如，如何用导数找到函数的极值？"
                placeholderTextColor:Theme.textMuted; color:Theme.textPrimary
                font.pixelSize:15; wrapMode:TextEdit.Wrap; selectByMouse:true
                textFormat:TextEdit.PlainText; padding:14; clip:true
                background:Rectangle {
                    radius:14; color:"#970d1524"; border.color:topic.activeFocus?Theme.accent:"#4249617f"
                }
                Accessible.name:"学习主题"
            }
            Text { text:"学习起点"; color:Theme.textSecondary; font.pixelSize:13; font.weight:Font.DemiBold }
            RowLayout {
                Layout.fillWidth:true; spacing:7
                Repeater {
                    model:["从零开始","已有基础","考前复习"]
                    GlassButton {
                        required property string modelData
                        required property int index
                        objectName:"tutorLevel_"+index; material:setup.host.material
                        Layout.fillWidth:true; Layout.preferredWidth:108; text:modelData
                        selected:setup.level===index; onClicked:setup.level=index
                    }
                }
            }
            Text { text:"课程长度"; color:Theme.textSecondary; font.pixelSize:13; font.weight:Font.DemiBold }
            RowLayout {
                Layout.fillWidth:true; spacing:7
                Repeater {
                    model:[1,3,5]
                    GlassButton {
                        required property int modelData
                        objectName:"tutorCount_"+modelData; material:setup.host.material
                        Layout.fillWidth:true; Layout.preferredWidth:108
                        text:modelData===1?"1 节 · 速学":modelData===3?"3 节 · 标准":"5 节 · 深入"
                        selected:setup.count===modelData; onClicked:setup.count=modelData
                    }
                }
            }
            Text { text:"生成方式"; color:Theme.textSecondary; font.pixelSize:13; font.weight:Font.DemiBold }
            RowLayout {
                Layout.fillWidth:true; spacing:7
                Repeater {
                    model:["当前模型","OpenMAIC 在线"]
                    GlassButton {
                        required property int index
                        required property string modelData
                        objectName:"tutorMode_"+index; material:setup.host.material; Layout.fillWidth:true
                        text:modelData; glyph:index===0?"bot":"globe"; illustrated:true
                        selected:setup.remote===(index===1)
                        onClicked:{ setup.remote=index===1; setup.confirmSend=false }
                    }
                }
            }
            Text {
                Layout.fillWidth:true; color:setup.remote?Theme.ember:Theme.textMuted; font.pixelSize:12
                text:setup.remote ? "仅向 open.maic.chat 发送学习主题、起点和节数。在线课程在浏览器中打开，使用第三方服务。" :
                    "使用当前对话的模型生成，在 Revon 内上课。不会发送输入框中未发送的草稿或附件。"
                wrapMode:Text.Wrap
            }
            Text {
                visible:setup.confirmSend
                Layout.fillWidth:true; wrapMode:Text.Wrap; textFormat:Text.PlainText; color:Theme.textPrimary; font.pixelSize:13
                text:"将发送以下内容，请确认不含私密信息。\n"+setup.requestText
            }
            RowLayout {
                Layout.fillWidth:true
                GlassButton {
                    objectName:"tutorGenerate"; material:setup.host.material; primary:true
                    Layout.fillWidth:true; Layout.preferredHeight:42
                    text:!setup.remote?"生成互动课":setup.confirmSend?"确认发送至 OpenMAIC":"预览发送内容"
                    glyph:setup.remote?"globe":"sparkles"
                    enabled:topic.text.trim().length>0 && topic.text.trim().length<=300 && !controller.busy &&
                            (!setup.remote || !setup.online.busy)
                    onClicked:{
                        if (!setup.remote) {
                            if (setup.host.service.create(topic.text.trim(),setup.level,setup.count)) setup.host.close()
                        } else if (setup.confirmSend) {
                            setup.confirmSend=false
                            setup.online.submit(setup.requestText)
                        } else { setup.confirmSend=true }
                    }
                }
                GlassButton {
                    visible:setup.confirmSend; material:setup.host.material; text:"取消"
                    onClicked:setup.confirmSend=false
                }
            }
            Text { visible:topic.text.trim().length>300; text:"主题最多 300 字。"; color:Theme.ember; font.pixelSize:12 }
            RowLayout {
                Layout.fillWidth:true
                visible:setup.remote && !!setup.job.status
                Text {
                    Layout.fillWidth:true; wrapMode:Text.Wrap; textFormat:Text.PlainText
                    color:Theme.textSecondary; font.pixelSize:12; text:setup.job.status || ""
                }
                GlassButton {
                    visible:setup.online.busy || !!setup.job.poll || !!setup.job.id
                    material:setup.host.material; text:setup.online.busy?"停止等待":setup.job.id?"打开课堂":"继续查询"
                    onClicked: {
                        if (setup.online.busy) setup.online.stop()
                        else if (setup.job.id) setup.online.openClass()
                        else setup.online.resume()
                    }
                }
            }
        }
    }
    Rectangle {
        Layout.preferredWidth:360; Layout.minimumWidth:282; Layout.fillWidth:true; Layout.fillHeight:true; radius:20
        gradient:Gradient {
            GradientStop {position:0;color:"#1c4050"}
            GradientStop {position:1;color:"#162640"}
        }
        border.color:"#414cbab8"
        ColumnLayout {
            anchors.fill:parent; anchors.margins:setup.compact?16:22; spacing:setup.compact?10:14
            RowLayout {
                Layout.fillWidth:true
                Glyph {name:"book-open"; width:20; height:20; illustrated:true}
                Text {text:"示例课"; font.pixelSize:13;font.weight:Font.DemiBold;color:Theme.auroraTeal}
                Item {Layout.fillWidth:true}
                Text {text:"3 节  ·  可离线体验";color:"#bad6e1";font.pixelSize:12}
            }
            Text {
                text:"从打车计费看一次函数"; Layout.fillWidth:true; wrapMode:Text.Wrap
                font.pixelSize:setup.compact?18:21; font.weight:Font.DemiBold; color:Theme.textPrimary
            }
            Text {
                text:"起步价和每公里单价，分别改变直线的什么？"; Layout.fillWidth:true; wrapMode:Text.Wrap
                color:"#c3dce7"; font.pixelSize:13
            }
            TutorGraph { curve:({a:0,b:2,c:6,nonnegative:true}); compact: setup.compact; Layout.fillWidth:true }
            Text {
                visible:!setup.compact; text:"先自己想一想。遇到难点可以看提示，答完再拆解每一步。"
                Layout.fillWidth:true; wrapMode:Text.Wrap; color:Theme.textSecondary; font.pixelSize:13
            }
            Item {Layout.fillHeight:true}
            GlassButton {
                objectName:"tutorSample"; material:setup.host.material
                text:"体验示例课"; glyph:"play"; selected:true
                Layout.fillWidth:true; Layout.preferredHeight:40
                onClicked:if (setup.host.service.sample()) setup.host.show("study")
            }
        }
    }
}
