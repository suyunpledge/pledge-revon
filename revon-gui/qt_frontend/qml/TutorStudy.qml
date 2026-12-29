import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: study
    required property var host
    readonly property var book: host.lesson
    readonly property var card: book.card || ({})
    readonly property var state: book.state || ({})
    readonly property int current: book.position ?? 0
    readonly property int picked: state.picked ?? -1
    readonly property bool success: !!state.correct && picked >= 0
    readonly property bool revealed: !!state.revealed
    readonly property bool answered: picked >= 0
    readonly property bool narrow: width < 820
    readonly property var service: host.service
    readonly property var glass: host.material
    spacing: narrow?14:20
    function resetView() {
        scroll.contentY = 0
        if (graph.item) graph.item.resetPoint()
    }
    onCurrentChanged:resetView()
    onVisibleChanged:if (visible) resetView()

    Rectangle {
        Layout.preferredWidth:study.narrow?184:235; Layout.fillHeight:true; radius:17
        color:"#88101a2c"; border.color:"#2f8fadc9"
        ColumnLayout {
            anchors.fill:parent; anchors.margins:14; spacing:12
            Text {
                Layout.fillWidth:true; text:study.book.title || ""; font.pixelSize:17; font.weight:Font.DemiBold
                textFormat:Text.PlainText; color:Theme.textPrimary; wrapMode:Text.Wrap
                maximumLineCount:3; elide:Text.ElideRight
            }
            Text {
                Layout.fillWidth:true; text:study.book.goal || ""; font.pixelSize:12; color:Theme.textSecondary
                textFormat:Text.PlainText; wrapMode:Text.Wrap;maximumLineCount:4; elide:Text.ElideRight
            }
            RowLayout {
                Layout.fillWidth:true
                Text { text:"已答对"; color:Theme.textSecondary; font.pixelSize:12 }
                Item { Layout.fillWidth:true }
                Text { text:(study.book.done || 0)+" / "+(study.book.total || 0); color:Theme.auroraTeal; font.pixelSize:13; font.weight:Font.DemiBold }
            }
            Rectangle {
                Layout.fillWidth:true; Layout.preferredHeight:5; radius:3; color:"#2f425a"
                Rectangle { width:parent.width*(study.book.done || 0)/Math.max(1,study.book.total||1); height:parent.height; radius:3; color:Theme.auroraTeal }
            }
            AppListView {
                id: outline
                Layout.fillWidth:true; Layout.fillHeight:true; clip:true; spacing:6
                model:study.book.outline || []
                currentIndex:study.current
                delegate:AbstractButton {
                    id: node
                    required property var modelData
                    objectName:"tutorNode_"+modelData.index
                    width:outline.rowWidth; height:50;hoverEnabled:true
                    Accessible.name:modelData.title
                    background:Rectangle {
                        radius:11; color:node.modelData.index===study.current?"#394d89ce":node.hovered?"#16d4edff":"transparent"
                        border.color:node.visualFocus?Theme.focusRing:"transparent"
                    }
                    contentItem:RowLayout {
                        spacing:8
                        Item { Layout.preferredWidth:3 }
                        Text {text:node.modelData.done?"✓":node.modelData.wrong?"!":String(node.modelData.index+1).padStart(2,"0")
                            color:node.modelData.done?Theme.auroraTeal:node.modelData.wrong?Theme.ember:Theme.activeIcon
                            font.pixelSize:13; font.weight:Font.DemiBold; Layout.preferredWidth:18}
                        Text {
                            Layout.fillWidth:true; font.pixelSize:13; color:Theme.textPrimary; textFormat:Text.PlainText
                            text:node.modelData.title; wrapMode:Text.Wrap; maximumLineCount:2; elide:Text.ElideRight
                        }
                    }
                    onClicked:study.service.go(modelData.index)
                }
            }
            GlassButton {
                objectName:"tutorFoxHere"; Layout.fillWidth:true; material:study.glass
                text:"跟狐娘学这一节"; glyph:"play"; selected:true
                onClicked:study.host.show("coach")
            }
            GlassButton {
                objectName:"tutorNote"; Layout.fillWidth:true; material:study.glass; glyph:"pencil"
                text:study.state.note?"查看笔记":"记笔记"
                onClicked:{ noteText.text=study.state.note||""; noteBox.open() }
            }
            GlassButton {
                objectName:"tutorAsk"; Layout.fillWidth:true; material:study.glass
                text:"问老师"; glyph:"message-circle-question"; selected:true
                enabled:!controller.busy; tip:"把本题和你的想法带回输入框"
                onClicked:{ study.service.ask(); study.host.close() }
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth:true;Layout.fillHeight:true;spacing:12
        RowLayout {
            Layout.fillWidth:true;spacing:10
            Text { text:"第 "+(study.current+1)+" 节"; color:Theme.auroraTeal; font.pixelSize:14; font.weight:Font.Medium }
            Text {
                text:study.card.title || ""; Layout.fillWidth:true; elide:Text.ElideRight; textFormat:Text.PlainText
                font.pixelSize:19; font.weight:Font.DemiBold; color:Theme.textPrimary
            }
            Text { text:"单选"; font.pixelSize:12; color:Theme.textMuted }
        }
        Flickable {
            id:scroll
            objectName:"tutorLessonScroll"
            Layout.fillHeight:true; Layout.fillWidth:true
            contentWidth:width; contentHeight:body.implicitHeight + 8; clip:true
            boundsBehavior:Flickable.StopAtBounds
            ScrollBar.vertical:AppScrollBar {}
            ColumnLayout {
                id:body
                width:scroll.width-14;spacing:12
                Rectangle {
                    visible:!!study.card.concept && !study.revealed
                    Layout.fillWidth:true; implicitHeight:knowledge.implicitHeight+28; radius:14
                    color:"#192e47"; border.color:"#365373"
                    Column {
                        id:knowledge
                        x:16; y:13; width:parent.width-32; spacing:7
                        Text {text:"知识卡"; color:Theme.activeIcon; font.pixelSize:13; font.weight:Font.DemiBold}
                        Text {
                            text:study.card.concept||""; width:parent.width; color:Theme.textBody; font.pixelSize:15
                            textFormat:Text.PlainText; wrapMode:Text.Wrap; lineHeight:1.25
                        }
                    }
                }
                Text {
                    Layout.fillWidth:true; text:study.card.question||""; textFormat:Text.PlainText; wrapMode:Text.Wrap
                    color:Theme.textPrimary; font.pixelSize:study.narrow?17:19; font.weight:Font.Medium; lineHeight:1.25
                }
                GridLayout {
                    Layout.fillWidth:true; columnSpacing:10; rowSpacing:8
                    columns:(study.card.choices||[]).length===4 && (study.card.choices||[]).every(s=>s.length<19)?2:1
                    Repeater {
                        model:study.card.choices||[]
                        AbstractButton {
                            id: option
                            required property int index
                            required property string modelData
                            objectName:"tutorAnswer_"+index
                            readonly property bool correct:study.revealed && study.book.answerIndex===index
                            readonly property bool wrong:study.picked===index && !study.success
                            Layout.fillWidth:true; Layout.preferredWidth:1; Layout.minimumWidth:0
                            Layout.preferredHeight:Math.max(45,answerText.implicitHeight+20)
                            hoverEnabled:true; enabled:!study.revealed && !study.success
                            Accessible.name:"ABCD"[index]+" "+modelData
                            background:Rectangle {
                                radius:12; color:option.correct?"#2549d4b5":option.wrong?"#30e88e59":option.hovered?"#30456389":"#132c405e"
                                border.color:option.correct?"#69cbb4":option.wrong?"#df965c":option.visualFocus||option.hovered?Theme.accent:"#475971"
                            }
                            contentItem:Item {
                                Rectangle {
                                    x:11; width:26; height:26;radius:8; anchors.verticalCenter:parent.verticalCenter
                                    color:option.correct?"#226458":option.wrong?"#795035":"#34475d"
                                    Text {anchors.centerIn:parent; text:"ABCD"[option.index]; color:"#eaf4ff"; font.pixelSize:13;font.weight:Font.DemiBold}
                                }
                                Text {
                                    id:answerText
                                    x:48; width:Math.max(1,parent.width-76); anchors.verticalCenter:parent.verticalCenter
                                    text:option.modelData; textFormat:Text.PlainText; wrapMode:Text.Wrap; font.pixelSize:14; color:Theme.textBody
                                }
                                Text {
                                    anchors.right:parent.right;anchors.rightMargin:12;anchors.verticalCenter:parent.verticalCenter
                                    text:option.correct?"✓":option.wrong?"×":""; font.pixelSize:16; color:option.correct?Theme.auroraTeal:Theme.ember
                                }
                            }
                            onClicked:study.service.answer(index)
                        }
                    }
                }
                Rectangle {
                    visible:study.answered || study.state.hinted || study.revealed
                    Layout.fillWidth:true; implicitHeight:feedback.implicitHeight+26; radius:13
                    color:study.success?"#2034bda5":"#1adcaa63"
                    Column {
                        id:feedback
                        x:14;y:12; width:parent.width-28; spacing:6
                        Text {
                            text:study.success?"答对了":study.revealed?"解题思路":study.answered?"还差一步，换个角度想想":"提示"
                            color:study.success?Theme.auroraTeal:Theme.ember; font.pixelSize:14; font.weight:Font.DemiBold
                        }
                        Text {
                            width:parent.width; wrapMode:Text.Wrap; textFormat:Text.PlainText; lineHeight:1.2
                            text:(study.revealed?study.card.explanation:study.card.hint)||""; color:Theme.textBody; font.pixelSize:14
                        }
                    }
                }
                Rectangle {
                    visible:study.revealed && !!study.card.board
                    Layout.fillWidth:true;implicitHeight:chalk.implicitHeight+28;radius:12
                    color:"#0b2029";border.color:"#345669"
                    TextEdit {
                        id:chalk
                        x:16;y:14;width:parent.width-32;readOnly:true;selectByMouse:true
                        color:"#bbf3e6";font.pixelSize:15;font.family:"Microsoft YaHei UI"
                        textFormat:TextEdit.PlainText; wrapMode:TextEdit.Wrap;text:study.card.board||""
                    }
                }
                Loader {
                    id:graph
                    active:study.revealed && !!study.card.curve
                    visible:active; Layout.fillWidth:true
                    sourceComponent:TutorGraph {curve:study.card.curve || ({});compact:study.narrow}
                }
                Text {visible:study.revealed && !!study.card.source; Layout.fillWidth:true; wrapMode:Text.Wrap
                    text:"资料  "+(study.card.source||""); textFormat:Text.PlainText;color:Theme.textMuted;font.pixelSize:12}
            }
        }
        Rectangle { Layout.fillWidth:true;Layout.preferredHeight:1;color:Theme.divider }
        RowLayout {
            Layout.fillWidth:true; spacing:8
            GlassButton {
                objectName:"tutorHint"; material:study.glass; text:"提示"; glyph:"sparkles"
                visible:!study.revealed; enabled:!study.state.hinted
                onClicked:study.service.action("hint")
            }
            GlassButton {
                objectName:"tutorExplain"; material:study.glass; text:"看讲解"; visible:!study.revealed
                onClicked:study.service.action("explain")
            }
            GlassButton {
                objectName:"tutorRetry";material:study.glass;text:"再试一次";glyph:"refresh-cw"
                visible:study.revealed && !study.success
                onClicked:{study.service.action("retry");study.resetView()}
            }
            Text {
                visible:study.success; text:"已保存进度"; color:Theme.auroraTeal; font.pixelSize:12
            }
            Item {Layout.fillWidth:true}
            GlassButton {
                material:study.glass;glyph:"chevron-left"; text:study.narrow?"":"上一节"; tip:"上一节"
                enabled:study.current>0;onClicked:study.service.go(study.current-1)
            }
            GlassButton {
                objectName:"tutorNext";material:study.glass;primary:true;glyph:"chevron-right"
                text:study.current+1<(study.book.total||0)?"下一节":"回顾本课"
                onClicked: {
                    if (study.current+1<study.book.total) study.service.go(study.current+1)
                    else study.host.show("review")
                }
            }
        }
    }
    Popup {
        id:noteBox;parent:Overlay.overlay;anchors.centerIn:parent
        width:Math.min(530,parent.width-80);height:350;modal:true;focus:true;padding:20
        background:Rectangle { radius:18; color:"#1b2a40";border.color:"#547298" }
        closePolicy:Popup.NoAutoClose
        contentItem:ColumnLayout {
            spacing:12
            Text {Layout.fillWidth:true;text:"课堂笔记 · "+(study.card.title||"");textFormat:Text.PlainText;elide:Text.ElideRight
                font.pixelSize:18;font.weight:Font.DemiBold;color:Theme.textPrimary}
            ScrollView {
                Layout.fillWidth:true; Layout.fillHeight:true;clip:true
                TextArea {
                    id:noteText; objectName:"tutorNoteText"
                    wrapMode:TextEdit.Wrap; textFormat:TextEdit.PlainText; padding:14;selectByMouse:true
                    color:Theme.textPrimary; font.pixelSize:15
                    placeholderText:"试着用自己的话总结这一节。";placeholderTextColor:Theme.textMuted
                    background:Rectangle {color:"#0e192b";radius:12}
                }
            }
            RowLayout {
                Layout.fillWidth:true
                Text {text:noteText.text.length+" / 1800";color:Theme.textMuted;font.pixelSize:12}
                Item {Layout.fillWidth:true}
                GlassButton {material:study.glass;text:"取消";onClicked:noteBox.close()}
                GlassButton {objectName:"tutorSaveNote";material:study.glass;text:"保存";primary:true
                    enabled:noteText.text.length<=1800;onClicked:if (study.service.note(noteText.text)) noteBox.close()}
            }
        }
    }
}
