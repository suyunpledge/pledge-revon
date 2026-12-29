import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: desk
    objectName:"foxClassroom"
    required property var host
    readonly property var service:host.service
    readonly property var coach:service.coach
    readonly property var voice:coach.voice
    readonly property var course:host.lesson
    readonly property var card:course.card || ({})
    readonly property var step:coach.steps[coach.position] || ({})
    readonly property bool compact:width<830 || host.small
    readonly property var glass:host.material
    readonly property int last:coach.steps.length-1
    property string page:host.hasLesson?"board":"plan"
    property string selected:""
    property bool speaking:false
    property bool playing:false
    property int speed:1
    property int selectedReview:0
    property string previousKey:""
    readonly property string lessonKey:(course.id||"")+":"+(course.position||0)
    property bool keepOpen:false
    readonly property string guidance: {
        if(coach.waiting)return "我在看你写的内容，稍等一下。"
        if(page==="plan")return "告诉我哪里卡住了，我们从那里讲起。"
        if(page==="retell")return "板书收起来了。把我当作第一次学这节课的人吧。"
        if(page==="ask")return "尽管问，我会从你停下的那一步接着讲。"
        if(page==="response")return "看看哪一步还可以换个说法，再讲一次也行。"
        if(page==="sketch")return "先凭直觉画一笔，画完再对照。不计分。"
        if(course.state?.correct)return "这节已经答对了。试试不用板书讲清楚原因？"
        if(course.state?.wrong)return "慢一点，我们把容易混淆的地方拆开看。"
        if(coach.position===last)return "轮到你了。先自己试试，或者讲给我听。"
        return "哪里没跟上，圈出那句话就可以问我。"
    }
    function pause() {
        playing=false
        advance.stop()
        if(voice)voice.stop()
    }
    function runStep() {
        if(!playing || page!=="board")return
        advance.stop()
        if(speaking)voice.speak(step.say||step.board||"",[-2,0,3][speed])
        if(!voice.talking) {
            const chars=(step.say||step.board||"").length
            advance.interval=Math.ceil(Math.max(2800,Math.min(18000,chars*205))/[.75,1,1.4][speed])
            advance.restart()
        }
    }
    function move(index,autoPlay) {
        pause()
        selected=""
        coach.go(index)
        if(autoPlay){playing=true; Qt.callLater(runStep)}
    }
    function openMode(name,quote) {
        pause()
        selected=quote||""
        selectedReview=0
        page=name
    }
    function toLesson(index) {
        pause()
        service.go(index)
        openMode("board")
    }
    function startSample(){
        pause()
        if(service.sample())openMode("board")
    }
    function study() {
        pause()
        host.show("study")
    }
    function practice(notes){
        openMode("plan")
        form.practice(notes)
    }
    Timer {
        id:advance
        onTriggered:{
            if(!desk.playing)return
            if(desk.coach.position>=desk.last)desk.pause()
            else desk.move(desk.coach.position+1,true)
        }
    }
    Connections {
        target:desk.voice
        function onEnded(){
            if(!desk.playing)return
            if(desk.voice.error){desk.speaking=false;desk.runStep();return}
            advance.interval=1100
            advance.restart()
        }
    }
    Connections {
        target:desk.coach
        function onChanged(){
            if(desk.keepOpen && !desk.coach.waiting) {
                desk.keepOpen=false
                if(!desk.coach.error && desk.coach.history.length)desk.openMode("response")
            }
        }
    }
    onLessonKeyChanged: {
        if(previousKey && previousKey!==lessonKey) {
            pause()
            keepOpen=false
            selected=""
            selectedReview=0
            page=host.hasLesson?"board":"plan"
        }
        previousKey=lessonKey
    }
    onVisibleChanged:if(!visible)pause()
    Component.onDestruction: if(voice) voice.stop()
    spacing:compact?12:20
    Rectangle {
        Layout.preferredWidth:desk.compact?190:246
        Layout.fillHeight:true;radius:18
        border.color:"#48518194"
        gradient:Gradient {
            GradientStop {position:0;color:"#26395b"}
            GradientStop {position:.53;color:"#173347"}
            GradientStop {position:1;color:"#142539"}
        }
        ColumnLayout {
            anchors.fill:parent; anchors.margins:desk.compact?12:16; spacing:desk.compact?8:12
            RowLayout {
                Layout.fillWidth:true
                Rectangle {width:7;height:7;radius:4;color:Theme.auroraTeal}
                Text {text:"极光雪狐 · Aurora";color:"#d6f5ff";font.pixelSize:desk.compact?13:15;font.weight:Font.DemiBold}
                Item {Layout.fillWidth:true}
            }
            Item {
                Layout.fillWidth:true
                Layout.preferredHeight:desk.compact?115:178
                Layout.minimumHeight:80
                Rectangle {
                    width:Math.min(parent.width-12,parent.height*.95);height:width;radius:width/2
                    anchors.centerIn:parent; color:"#182b93a5";border.color:"#2d86eadc"
                }
                FoxMentor {
                    objectName:"auroraPrivateTutor"
                    anchors.fill:parent;animated:!desk.glass.reduced
                    frame:desk.coach.waiting?4:desk.page==="retell"?0:
                          desk.page==="response" || desk.course.state?.correct?3:
                          desk.page==="ask" || desk.course.state?.wrong?1:
                          desk.playing? (desk.coach.position%2?0:2):2
                }
            }
            Rectangle {
                Layout.fillWidth:true; implicitHeight:tips.implicitHeight+20
                color:"#182db0b8";radius:12
                Text {
                    id:tips; x:11; y:9; width:parent.width-22
                    text:desk.guidance; font.pixelSize:13;color:"#ceeeef"; wrapMode:Text.Wrap;lineHeight:1.18
                }
            }
            Text {
                visible:!!desk.course.id; Layout.fillWidth:true; text:desk.course.title||""
                font.pixelSize:14;font.weight:Font.DemiBold; color:Theme.textPrimary
                elide:Text.ElideRight; textFormat:Text.PlainText
            }
            AppListView {
                id:routes
                Layout.fillWidth:true; Layout.fillHeight:true;Layout.minimumHeight:38
                model:desk.course.outline||[]; clip:true;spacing:4;currentIndex:desk.course.position??-1
                delegate:GlassButton {
                    required property var modelData
                    objectName:"foxRoute_"+modelData.index
                    width:routes.rowWidth;height:36; leftAligned:true; embedded:true
                    material:desk.glass; selected:modelData.index===desk.course.position;quiet:!selected
                    text:(modelData.done?"✓  ":modelData.wrong?"!   ":String(modelData.index+1).padStart(2,"0")+"  ")+modelData.title
                    maximumTextWidth:width-20
                    onClicked:desk.toLesson(modelData.index)
                }
            }
            GlassButton {
                visible:desk.page!=="plan"; objectName:"foxPlanButton"
                text:"定制私教课"; glyph:"plus"; material:desk.glass; Layout.fillWidth:true
                onClicked:desk.openMode("plan")
            }
            GlassButton {
                visible:desk.page==="plan" && !!desk.course.id
                text:"继续原课"; glyph:"play"; material:desk.glass; Layout.fillWidth:true
                onClicked:desk.openMode("board")
            }
            GlassButton {
                visible:desk.page!=="plan"; objectName:"foxGoQuiz"
                text:desk.course.state?.correct?"回看习题":"做随堂题"; glyph:"book-open-check"; illustrated:true
                material:desk.glass;Layout.fillWidth:true;selected:true
                onClicked:desk.study()
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth:true;Layout.fillHeight:true;Layout.minimumWidth:0;spacing:8
        Text {
            visible:!!desk.coach.error || !!desk.voice.error
            Layout.fillWidth:true;wrapMode:Text.Wrap;textFormat:Text.PlainText
            text:desk.coach.error||desk.voice.error;color:Theme.ember;font.pixelSize:13
        }
        FoxPlan {
            id:form
            visible:desk.page==="plan";host:desk.host
            Layout.fillWidth:true;Layout.fillHeight:true
            onStudySample:desk.startSample()
        }
        FoxWhiteboard { visible:desk.page==="board"; room:desk;Layout.fillWidth:true;Layout.fillHeight:true }
        FoxDialog {
            visible:desk.page==="ask"||desk.page==="retell"||desk.page==="response"
            room:desk;Layout.fillWidth:true;Layout.fillHeight:true
        }
        Loader {
            Layout.fillWidth:true;Layout.fillHeight:true
            active:desk.page==="sketch"; visible:active
            sourceComponent:FoxSketch { room:desk }
        }
    }
}
