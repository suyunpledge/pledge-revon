import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: panel
    required property var room
    readonly property var coach:room.coach
    readonly property var step:room.step
    property bool circling:false
    property point fromPoint: Qt.point(0,0)
    property point toPoint: Qt.point(0,0)
    property string clipText:""
    readonly property string fullText:step.board||""
    property int typed:0
    readonly property bool progressive:visible && room.playing && !room.glass.reduced
    Timer {
        interval:42;repeat:true
        running:panel.progressive && panel.typed<panel.fullText.length
        onTriggered:panel.typed+=Math.max(1,Math.ceil(panel.fullText.length/46))
    }
    onProgressiveChanged:if(progressive)typed=0
    readonly property bool hasQuote: !!clipText || !!ink.selectedText
    function clearMark(){
        circling=false
        clipText=""
        if(ink)ink.deselect()
        if(ring)ring.requestPaint()
        if(sheet)sheet.contentY=0
    }
    onStepChanged:clearMark()
    onVisibleChanged:if(!visible)clearMark()
    spacing:room.compact?9:13
    RowLayout {
        Layout.fillWidth:true;spacing:9
        Text { text:"第 "+((panel.room.course.position??0)+1)+" 节"; color:Theme.auroraTeal; font.pixelSize:14 }
        Text {
            text:panel.room.card.title||"";font.pixelSize:panel.room.compact?17:20;font.weight:Font.DemiBold
            color:Theme.textPrimary;Layout.fillWidth:true;elide:Text.ElideRight;textFormat:Text.PlainText
        }
        GlassButton {
            objectName:"foxHistory"; visible:panel.coach.history.length>0
            text:"答疑记录";material:panel.room.glass;quiet:true;embedded:true
            onClicked:panel.room.openMode("response")
        }
        GlassButton {
            objectName:"foxVoice"
            text:panel.room.speaking?"朗读开":"朗读关";selected:panel.room.speaking
            material:panel.room.glass;embedded:true;tip:"用 Windows 自带语音朗读，只在本机处理"
            onClicked:{
                const active=panel.room.playing
                panel.room.pause()
                panel.room.speaking=!panel.room.speaking
                if(active){panel.room.playing=true;panel.room.runStep()}
            }
        }
    }
    RowLayout {
        Layout.fillWidth:true;spacing:5
        Repeater {
            model:panel.coach.steps.length
            Rectangle {
                required property int index
                Layout.fillWidth:true;Layout.preferredHeight:4;radius:2
                color:index===panel.coach.position?Theme.auroraTeal:index<panel.coach.position?"#4a8f9f":"#344860"
            }
        }
    }
    Rectangle {
        Layout.fillWidth:true;Layout.fillHeight:true;Layout.minimumHeight:165
        radius:18;clip:true;border.color:"#3d6773"
        gradient:Gradient {
            GradientStop {position:0;color:"#102d39"}
            GradientStop {position:1;color:"#0c222e"}
        }
        ColumnLayout {
            anchors.fill:parent;anchors.margins:panel.room.compact?14:20;spacing:12
            RowLayout {
                Layout.fillWidth:true
                Text { text:panel.step.heading||"板书"; color:Theme.auroraTeal;font.pixelSize:14;font.weight:Font.DemiBold }
                Item {Layout.fillWidth:true}
                Text {text:(panel.coach.position+1)+" / "+panel.coach.steps.length;color:"#9abac8";font.pixelSize:13}
            }
            Flickable {
                id:sheet
                Layout.fillWidth:true;Layout.fillHeight:true;clip:true
                contentWidth:width;contentHeight:Math.max(height,ink.contentHeight+4)
                boundsBehavior:Flickable.StopAtBounds
                ScrollBar.vertical:AppScrollBar{}
                TextEdit {
                    id:ink
                    objectName:"foxBoardText"
                    width:sheet.width-14;height:Math.max(sheet.height,contentHeight+3)
                    verticalAlignment:TextEdit.AlignVCenter
                    text:panel.progressive ? panel.fullText.slice(0,panel.typed) : panel.fullText
                    textFormat:TextEdit.PlainText;wrapMode:TextEdit.Wrap
                    readOnly:true;selectByMouse:true; persistentSelection:true
                    font.pixelSize:text.length>170?16:panel.room.compact?20:24
                    font.weight:Font.Medium; color:"#e4fff9"
                    selectionColor:"#965b754a";selectedTextColor:"#ffedb9"
                    onSelectedTextChanged:if(selectedText)panel.room.pause()
                    Canvas {
                        id:ring; anchors.fill:parent
                        onPaint:{
                            const ctx=getContext("2d")
                            ctx.reset()
                            if(!panel.clipText && !draw.pressed)return
                            const p=panel.fromPoint,q=panel.toPoint
                            const x=Math.min(p.x,q.x),y=Math.min(p.y,q.y)
                            const w=Math.max(16,Math.abs(p.x-q.x)),h=Math.max(16,Math.abs(p.y-q.y))
                            ctx.strokeStyle="#ffd08c";ctx.lineWidth=2.5
                            ctx.beginPath();ctx.ellipse(x,y,w,h);ctx.stroke()
                        }
                    }
                    MouseArea {
                        id:draw;objectName:"foxCircleSurface"
                        anchors.fill:parent; enabled:panel.circling;preventStealing:true;cursorShape:Qt.CrossCursor
                        onPressed:mouse=>{
                            ink.deselect();panel.clipText=""
                            panel.fromPoint=Qt.point(mouse.x,mouse.y)
                            panel.toPoint=panel.fromPoint;ring.requestPaint()
                        }
                        onPositionChanged:mouse=>{
                            if(pressed){panel.toPoint=Qt.point(mouse.x,mouse.y);ring.requestPaint()}
                        }
                        onReleased:mouse=>{
                            panel.toPoint=Qt.point(mouse.x,mouse.y)
                            const p=panel.fromPoint,q=panel.toPoint
                            const x1=Math.min(p.x,q.x),x2=Math.max(p.x,q.x)
                            const y1=Math.min(p.y,q.y),y2=Math.max(p.y,q.y)
                            let first=-1,last=-1
                            // Intersect the drawn ellipse with actual glyph centres, including wrapped lines.
                            const rx=Math.max(10,(x2-x1)/2), ry=Math.max(10,(y2-y1)/2)
                            for(let i=0;i<ink.length;i++) {
                                const a=ink.positionToRectangle(i),b=ink.positionToRectangle(i+1)
                                const x=(a.y===b.y?(a.x+b.x)*.5:a.x+4), y=a.y+a.height*.5
                                if(Math.pow((x-(x1+x2)*.5)/rx,2)+Math.pow((y-(y1+y2)*.5)/ry,2)<=1) {
                                    if(first<0)first=i
                                    last=i+1
                                }
                            }
                            if(first>=0) {
                                ink.select(first,last)
                                panel.clipText=ink.selectedText.trim()
                            }
                            panel.circling=false
                            ring.requestPaint()
                        }
                    }
                }
            }
            Rectangle {Layout.fillWidth:true; Layout.preferredHeight:1; color:"#364e626e"}
            Flickable {
                id:spoken
                Layout.fillWidth:true; Layout.preferredHeight:Math.min(words.implicitHeight,panel.room.compact?68:94)
                contentWidth:width;contentHeight:words.implicitHeight;clip:true
                boundsBehavior:Flickable.StopAtBounds
                ScrollBar.vertical:AppScrollBar{}
                Text {
                    id:words; width:parent.width-12; font.pixelSize:14;lineHeight:1.18;wrapMode:Text.Wrap
                    textFormat:Text.PlainText
                    text:panel.circling?"按住鼠标拖出一个圈，选中没听懂的地方。":
                         panel.hasQuote?"选中「"+(panel.clipText||ink.selectedText)+"」":
                         panel.step.say!==panel.step.board?(panel.step.say||""):"可以选中文字，也可以圈出一段板书再问我。"
                    onTextChanged:spoken.contentY=0
                    color:panel.hasQuote||panel.circling?"#f7d399":"#badae5"
                }
            }
        }
    }
    RowLayout {
        Layout.fillWidth:true; spacing:7
        GlassButton {
            objectName:"foxPrevious";material:panel.room.glass;glyph:"chevron-left"
            tip:"上一步";enabled:panel.coach.position>0
            onClicked:panel.room.move(panel.coach.position-1,false)
        }
        GlassButton {
            objectName:"foxPlay";material:panel.room.glass
            text:panel.room.playing?"暂停":panel.coach.position===panel.room.last?"重播":"自动讲"
            glyph:panel.room.playing?"":"play"
            selected:panel.room.playing
            onClicked:{
                if(panel.room.playing)panel.room.pause()
                else {panel.clearMark();panel.room.move(panel.coach.position===panel.room.last?0:panel.coach.position,true)}
            }
        }
        GlassButton {
            objectName:"foxNext";material:panel.room.glass;glyph:"chevron-right";tip:"下一步"
            text:"下一步";enabled:panel.coach.position<panel.room.last
            onClicked:panel.room.move(panel.coach.position+1,false)
        }
        GlassButton {
            objectName:"foxSpeed";material:panel.room.glass;quiet:true;embedded:true
            text:["慢速","标准","快速"][panel.room.speed]
            tip:"调整讲解速度";onClicked:{panel.room.speed=(panel.room.speed+1)%3;if(panel.room.playing)panel.room.runStep()}
        }
        Item {Layout.fillWidth:true}
        GlassButton {
            objectName:"foxDraw";visible:!!panel.room.card.curve
            material:panel.room.glass;glyph:"pencil";text:"猜图";tip:"先画出预测曲线，再与函数对照"
            onClicked:panel.room.openMode("sketch")
        }
    }
    RowLayout {
        Layout.fillWidth:true;spacing:8
        GlassButton {
            objectName:"foxCircle";material:panel.room.glass; glyph:"mouse-pointer-2"
            text:panel.circling||panel.hasQuote?"取消选取":"圈一下";selected:panel.circling
            onClicked:{
                panel.room.pause()
                if(panel.circling||panel.hasQuote)panel.clearMark()
                else panel.circling=true
            }
        }
        GlassButton {
            objectName:"foxQuestion";material:panel.room.glass;glyph:"message-circle-question"
            text:panel.hasQuote?"就这句问":"举手提问";selected:panel.hasQuote
            Layout.fillWidth:true
            onClicked:panel.room.openMode("ask",panel.clipText||ink.selectedText)
        }
        GlassButton {
            objectName:"foxRetell";material:panel.room.glass;primary:true
            Layout.fillWidth:true;text:"我来讲一遍"
            onClicked:panel.room.openMode("retell")
        }
    }
}
