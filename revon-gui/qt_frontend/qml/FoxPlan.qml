import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

Flickable {
    id: plan
    required property var host
    property int level: 0
    property int target: 0
    property int style: 0
    property int duration: 1
    readonly property bool small: host.small
    signal studySample()
    function practice(notes) {
        target=2
        style=2
        duration=0
        level=1
        topic.text=((host.lesson.title||"")+" · "+(host.lesson.card?.title||"")).slice(0,240)
        prior.text=notes.slice(0,400)
        contentY=0
    }
    clip:true; contentWidth:width; contentHeight:form.implicitHeight+8
    boundsBehavior:Flickable.StopAtBounds
    ScrollBar.vertical:AppScrollBar{}
    ColumnLayout {
        id: form
        width:plan.width-14;spacing:plan.small ? 9 : 13
        Text { text:"一起定制你的课"; font.pixelSize:22; font.weight:Font.DemiBold; color:Theme.textPrimary }
        TextField {
            id:topic; objectName:"foxTopic"; Layout.fillWidth:true;Layout.preferredHeight:46
            maximumLength:240; selectByMouse:true; leftPadding:14; rightPadding:14
            placeholderText:"今天想学会什么？例如，为什么会有季节变化"
            color:Theme.textPrimary; placeholderTextColor:Theme.textMuted; font.pixelSize:14
            background: Rectangle {radius:12; color:"#0e192b";border.color:topic.activeFocus?Theme.accent:"#435671"}
        }
        Repeater {
            model:[{name:"学习目标",options:["快速搞懂","系统自学","复习备考","读懂论文"]},
                   {name:"目前基础",options:["从未学过","有些印象","想要进阶"]},
                   {name:"喜欢的讲法",options:["举例子","推导原理","先让我试"]},
                   {name:"本次课量",options:["1 节","3 节","5 节"]}]
            ColumnLayout {
                id: row
                required property var modelData
                required property int index
                Layout.fillWidth:true; spacing:6
                Text {text:row.modelData.name; color:Theme.textSecondary; font.pixelSize:13; font.weight:Font.Medium}
                RowLayout {
                    Layout.fillWidth:true; spacing:7
                    Repeater {
                        model:row.modelData.options
                        GlassButton {
                            required property int index
                            required property string modelData
                            objectName:"foxChoice_"+row.index+"_"+index
                            material:plan.host.material; Layout.fillWidth:true; Layout.preferredWidth:100
                            Layout.preferredHeight:34; text:modelData;glyph:selected?"check":""
                            selected:[plan.target,plan.level,plan.style,plan.duration][row.index]===index
                            onClicked:{
                                if (row.index===0)plan.target=index
                                if (row.index===1)plan.level=index
                                if (row.index===2)plan.style=index
                                if (row.index===3)plan.duration=index
                            }
                        }
                    }
                }
            }
        }
        TextField {
            id:prior;objectName:"foxPrior";Layout.fillWidth:true; Layout.preferredHeight:42
            maximumLength:400; selectByMouse:true; leftPadding:14; rightPadding:14
            placeholderText:"可选 · 我已经会了什么，或最想解决哪一步"
            color:Theme.textPrimary; placeholderTextColor:Theme.textMuted; font.pixelSize:13
            background: Rectangle {radius:12; color:"#0e192b";border.color:prior.activeFocus?Theme.accent:"#435671"}
        }
        Text {
            Layout.fillWidth:true; wrapMode:Text.Wrap; font.pixelSize:12; color:Theme.textMuted
            text:plan.target===3?"先在对话中发送论文，再请当前模型精读。这里不会转发未发送的附件。":
                 "由当前对话的模型备课。课中可随时停下来追问，课后换你讲给我听。"
        }
        RowLayout {
            Layout.fillWidth:true;spacing:10
            GlassButton {
                objectName:"foxTry";material:plan.host.material; text:"体验示例课"; glyph:"play"
                Layout.preferredHeight:41
                onClicked:plan.studySample()
            }
            GlassButton {
                objectName:"foxCreate";material:plan.host.material;text:"请 Aurora 备课";glyph:"sparkles"
                primary:true; Layout.fillWidth:true; Layout.preferredHeight:41
                enabled:!!topic.text.trim() && !controller.busy
                onClicked:if(plan.host.service.createCoaching(topic.text.trim(),plan.level,plan.target,plan.style,
                    [1,3,5][plan.duration],prior.text.trim()))plan.host.close()
            }
        }
    }
}
