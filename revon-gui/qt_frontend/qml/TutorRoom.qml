import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: room
    objectName: "tutorRoom"
    required property var material
    required property var service
    property string page: "new"
    property var courses: []
    readonly property var lesson: service.course
    readonly property bool hasLesson: !!lesson.id
    readonly property bool small: height < 650
    modal: true; focus: true
    width: Math.min(994,parent.width-44); height: Math.min(734,parent.height-40)
    anchors.centerIn: parent
    padding: small ? 16 : 22
    closePolicy: Popup.CloseOnEscape
    onClosed: service.coach.voice.stop()
    Overlay.modal: Rectangle { color: "#97030913" }
    background: Rectangle {
        radius: 24; border.color: "#435771"; border.width: 1
        gradient: Gradient {
            GradientStop { position: 0; color: "#1c2b41" }
            GradientStop { position: .46; color: "#121e30" }
            GradientStop { position: 1; color: "#101a29" }
        }
    }
    function openCoach() {
        if (!service.enabled) return
        service.refresh()
        page="coach"
        open()
    }
    function openClassroom(key) {
        if (!service.enabled) return
        service.refresh()
        if (key && !service.choose(key)) page="library"
        else page=service.course.id ? "study" : "new"
        if (page === "library") courses=service.lessons()
        open()
    }
    function show(which) {
        if (which === "library") courses=service.lessons()
        if (which === "review") service.refresh()
        page=which
    }
    Connections {
        target: room.service
        function onChanged() {
            if (!room.service.enabled && room.visible) room.close()
        }
    }
    contentItem: ColumnLayout {
        spacing: room.small ? 10 : 16
        RowLayout {
            Layout.fillWidth: true; spacing: 9
            Glyph { name:"book-open-check"; illustrated:true; width:26; height:26 }
            Text { text:"AI 课堂"; color:Theme.textPrimary; font.pixelSize:20; font.weight:Font.DemiBold }
            Item { Layout.fillWidth:true }
            Repeater {
                model: [{key:"coach",title:"狐娘私教"}, {key:"study",title:"上课"}, {key:"review",title:"错题与复习"},
                        {key:"library",title:"我的课程"},{key:"new",title:"新建课堂"}]
                GlassButton {
                    required property var modelData
                    objectName: "tutorTab_" + modelData.key
                    material:room.material; embedded:true
                    text:modelData.title+(modelData.key==="review" && room.lesson.due ? " · "+room.lesson.due : "")
                    enabled:room.hasLesson || (modelData.key!=="study" && modelData.key!=="review")
                    selected:room.page===modelData.key; quiet:!selected
                    glyph:modelData.key==="new"?"plus":""
                    onClicked:room.show(modelData.key)
                }
            }
            GlassButton { objectName:"tutorClose"; material:room.material; quiet:true; glyph:"x"; tip:"关闭课堂"; onClicked:room.close() }
        }
        Rectangle { color:Theme.divider; Layout.fillWidth:true; Layout.preferredHeight:1 }
        Text {
            visible: !!room.service.error
            Layout.fillWidth: true; wrapMode:Text.Wrap; textFormat:Text.PlainText
            color:Theme.ember; font.pixelSize:13; text:room.service.error
        }
        Loader {
            id: coachView
            active: room.visible && room.page==="coach" && room.service.enabled
            visible: active
            Layout.fillWidth:true; Layout.fillHeight:true
            sourceComponent: FoxClassroom { host:room }
        }
        TutorSetup {
            visible:room.page==="new"
            host:room; Layout.fillWidth:true; Layout.fillHeight:true
        }
        TutorStudy {
            visible:room.page==="study" && room.hasLesson
            host:room; Layout.fillWidth:true; Layout.fillHeight:true
        }
        ColumnLayout {
            visible: room.page==="library" || room.page==="review"
            Layout.fillWidth:true; Layout.fillHeight:true; spacing:12
            readonly property bool reviewing: room.page==="review"
            Text {
                Layout.fillWidth:true; font.pixelSize:22; font.weight:Font.DemiBold
                color:Theme.textPrimary; textFormat:Text.PlainText; elide:Text.ElideRight
                text:parent.reviewing ? room.lesson.title || "" : "从上次的进度继续"
            }
            Text {
                Layout.fillWidth:true; color:Theme.textSecondary; font.pixelSize:13; wrapMode:Text.Wrap
                text:parent.reviewing ?
                      "已答对 " + (room.lesson.done||0) + " / " + (room.lesson.total||0) + "    ·    待订正 " + (room.lesson.wrong||0) +
                      "    ·    今日待复习 " + (room.lesson.due||0) + "    ·    答对后隔天复习，再次答对后间隔 6 天。" :
                      "课程和笔记保存在本机。打开课程后，可在当前对话中继续提问。"
            }
            AppListView {
                id: shelf
                objectName: "tutorShelf"
                Layout.fillWidth:true; Layout.fillHeight:true; clip:true; spacing:8
                readonly property bool review: room.page==="review"
                model: review ? (room.lesson.outline || []).slice().sort((a,b)=>Number(b.due)-Number(a.due)) : room.courses
                delegate: Rectangle {
                    required property var modelData
                    width:shelf.rowWidth;height:76;radius:14;color:"#12badaff"
                    border.color:modelData.wrong ? "#79684939" : "#21abd9ff"
                    RowLayout {
                        anchors.fill:parent;anchors.margins:14;spacing:14
                        Glyph { name:shelf.review && modelData.done?"circle-check":"book-open"; illustrated:true; width:22; height:22; ink:Theme.auroraTeal }
                        ColumnLayout {
                            Layout.fillWidth:true; spacing:5
                            Text {
                                Layout.fillWidth:true; text:modelData.title; textFormat:Text.PlainText
                                color:Theme.textPrimary; elide:Text.ElideRight; font.pixelSize:15; font.weight:Font.DemiBold
                            }
                            Text {
                                Layout.fillWidth:true; color:modelData.wrong?Theme.ember:Theme.textMuted; font.pixelSize:12
                                text:shelf.review ?
                                    (modelData.wrong ? "答错过 · 现在重练" : modelData.due ? "已到复习时间" :
                                     modelData.done ? "已掌握 · " + modelData.date + " 复习" : "待学习") :
                                    ("已答对 " + modelData.done + " / " + modelData.total + "   ·   待订正 " + modelData.wrong)
                            }
                        }
                        GlassButton {
                            objectName:"tutorResume_"+(shelf.review ? modelData.index : modelData.id)
                            material:room.material; selected:shelf.review && modelData.due
                            text:shelf.review ? (modelData.due ? "重新作答" : "查看") : "进入课堂"
                            glyph:"chevron-right"
                            onClicked:{
                                if (shelf.review) {
                                    room.service.go(modelData.index)
                                    if (modelData.due) room.service.action("retry")
                                } else if (!room.service.choose(modelData.id)) return
                                room.show("study")
                            }
                        }
                    }
                }
                Text {
                    anchors.centerIn:parent; visible:shelf.count===0; text:"还没有课程，先新建一堂课或试试示例课。"
                    color:Theme.textMuted;font.pixelSize:14
                }
            }
        }
    }
}
