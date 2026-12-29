import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

Popup {
    id: desk
    objectName:"writerDesk"
    required property var service
    property string sid:""
    property string rev:""
    property bool hydrating:false
    property bool dirty:false
    property bool good:false
    property int section:0
    property var review:({})
    property var history:[]
    property var report:({})
    property string notice:""
    readonly property bool pending:!!review.id
    readonly property bool editable:good && !pending && !controller.busy
    readonly property bool narrow:width<995
    readonly property int goal:Number(targetCount.text||0)
    readonly property int score:report.words||0
    readonly property bool selected:body.selectionEnd>body.selectionStart
    parent:Overlay.overlay;anchors.centerIn:parent
    width:Math.min(1320,parent.width-32)
    height:Math.min(930,parent.height-32)
    modal:true;focus:true;padding:18
    closePolicy:Popup.NoAutoClose
    background:Rectangle {color:"#101a29";radius:20;border.color:"#43546d"}
    Overlay.modal:Rectangle {color:"#99050b14"}

    function openDesk(showError){
        const error=showError?service.error:""
        section=0
        refresh()
        if(error)notice=error
        open()
    }
    function refresh(){
        hydrating=true
        autosave.stop();analyze.stop()
        const s=service.load()
        sid=s.session||"";rev=s.rev||"";good=!!rev
        titleInput.text=s.title||""
        genre.text=s.genre||"";reader.text=s.reader||"";tone.text=s.style||"";locked.text=s.locked||""
        outline.text=s.outline||"";notes.text=s.notes||""
        targetCount.text=s.goal?String(s.goal):""
        if(body.text!==(s.body||"")){body.text=s.body||"";body.cursorPosition=0}
        outline.rewind();notes.rewind();tone.rewind();locked.rewind()
        review=s.pending||({});history=s.history||[]
        dirty=false;notice="";hydrating=false
        recalc()
    }
    function openLibrary(pending){
        if(!visible)openDesk()
        if(!commit())return
        library.showLibrary(!!pending)
    }
    function recalc(){
        report=service.analyze(body.text,goal,notes.text)
    }
    function touch(){
        if(hydrating||!good||!visible)return
        dirty=true;notice=""
        analyze.restart()
        autosave.restart()
    }
    function commit(manual){
        if(library.visible && library.dirty){library.unsaved();return false}
        if(!dirty&&!manual)return true
        if(!good || sid!==controller.sessionId)return false
        autosave.stop()
        const next=service.save(sid,rev,{title:titleInput.text,body:body.text,style:tone.text,reader:reader.text,
                   genre:genre.text,goal:goal,locked:locked.text,notes:notes.text,outline:outline.text},!!manual)
        if(!next)return false
        rev=next;dirty=false
        if(manual){history=service.load().history||[];notice="已保存当前版本"}
        return true
    }
    function leave(){if(library.visible){library.leave();return}if(commit())close()}
    WriterLore {
        id:library
        service:desk.service.library
        draft:body.text
        draftTitle:titleInput.text
        scratchNotes:notes.text
        selectionStart:body.selectionStart
        selectionEnd:body.selectionEnd
        onTaskStarted:desk.close()
    }
    function launch(action){
        if(!commit())return
        if(service.launch(rev,action,body.selectionStart,body.selectionEnd,instruction.text)){
            instruction.text=""
            close()
        }
    }
    function decide(yes){
        const plan=review.kind==="plan"
        if(service.decide(review.id,yes)){refresh();if(yes&&plan)section=1;notice=yes?"已采用，原稿可在「版本」中找回。":"已放弃建议，原稿保持不变。"}
    }
    function jump(item,fix){
        if(!editable)return
        body.forceActiveFocus()
        body.select(item.start,item.end)
        if(fix && item.fix && body.selectedText===item.quote){
            body.remove(item.start,item.end)
            body.insert(item.start,item.fix)
            body.select(item.start,item.start+item.fix.length)
            recalc()
            notice="已修正一处，可在正文中撤销。"
        }
        const y=body.positionToRectangle(item.start).y
        const view=mainScroll.contentItem
        view.contentY=Math.max(0,Math.min(view.contentHeight-view.height,y-35))
    }
    Timer {id:autosave;interval:620;onTriggered:desk.commit()}
    Timer {id:analyze;interval:230;onTriggered:desk.recalc()}
    onClosed:{library.close();instruction.text="";autosave.stop();analyze.stop()}
    Connections {
        target:desk.service
        function onChanged(){
            if(!desk.visible||desk.hydrating)return
            if(!desk.service.enabled||desk.sid!==controller.sessionId)desk.close()
            else if(desk.service.pendingId && !desk.pending && !desk.dirty)syncPending.restart()
        }
    }
    Timer {id:syncPending;interval:90;onTriggered:if(desk.visible&&!desk.dirty)desk.refresh()}
    FileDialog {
        id:importFile
        title:"导入到当前会话 · 确认后加入正文"
        nameFilters:["UTF-8 文稿 (*.md *.markdown *.txt)"]
        onAccepted:if(desk.service.importText(selectedFile))desk.refresh()
    }
    FileDialog {
        id:exportFile;fileMode:FileDialog.SaveFile
        title:"另存正文副本";defaultSuffix:selectedNameFilter.index===1?"txt":"md";nameFilters:["Markdown 文稿 (*.md)","纯文本 (*.txt)"]
        onAccepted:if(desk.service.exportText(selectedFile,body.text))desk.notice="已另存正文副本。"
    }
    component LabelLine:Text {
        color:Theme.textSecondary;font.pixelSize:13;wrapMode:Text.Wrap
        textFormat:Text.PlainText;Layout.fillWidth:true;Layout.minimumWidth:0
    }
    component Area:ScrollView {
        id:area
        property alias text:edit.text
        property alias placeholder:edit.placeholderText
        property alias editorName:edit.objectName
        function rewind(){edit.cursorPosition=0;contentItem.contentY=0}
        Layout.fillWidth:true;Layout.minimumWidth:0
        contentWidth:availableWidth;clip:true
        background:Rectangle{radius:10;color:"#0e1928";border.color:edit.activeFocus?Theme.auroraTeal:"#354961"}
        TextArea {
            id:edit;readOnly:!desk.editable;wrapMode:TextEdit.Wrap;textFormat:TextEdit.PlainText
            font.pixelSize:14;color:Theme.textBody;placeholderTextColor:Theme.textMuted
            Accessible.name:placeholderText;background:null;selectByMouse:true;padding:11
            onTextChanged:desk.touch()
        }
    }
    component IndexLine:AbstractButton {
        id:link
        Layout.fillWidth:true;Layout.minimumWidth:0
        property string subtitle:""
        hoverEnabled:true
        implicitHeight:linkText.implicitHeight+16
        background:Rectangle{radius:9;color:link.hovered?"#284053":"#1a2a3f";border.color:link.visualFocus?Theme.focusRing:"transparent"}
        contentItem:Column {
            id:linkText;spacing:3
            Text{width:parent.width;leftPadding:9;rightPadding:9;wrapMode:Text.Wrap;font.pixelSize:14;color:Theme.textBody;text:link.text;textFormat:Text.PlainText}
            Text{width:parent.width;leftPadding:9;rightPadding:9;visible:!!link.subtitle;wrapMode:Text.Wrap;font.pixelSize:12;color:Theme.textSecondary;text:link.subtitle;textFormat:Text.PlainText}
        }
    }
    component ReadPane:Rectangle {
        id:page
        property string caption:""
        property string value:""
        property string rich:""
        property color ink:Theme.textBody
        Layout.fillWidth:true;Layout.fillHeight:true;Layout.preferredWidth:1;Layout.minimumWidth:0
        color:"#111f30";border.color:"#32455a";radius:14
        ColumnLayout {
            anchors.fill:parent;anchors.margins:16;spacing:9
            Text{text:page.caption;color:page.ink;font.pixelSize:15;font.weight:Font.DemiBold}
            Rectangle{Layout.fillWidth:true;height:1;color:Theme.divider}
            ScrollView{
                Layout.fillWidth:true;Layout.fillHeight:true;clip:true;contentWidth:availableWidth
                TextArea{
                    selectByMouse:true;readOnly:true;color:Theme.textPrimary
                    font.pixelSize:16;wrapMode:TextEdit.Wrap
                    textFormat:page.rich?TextEdit.RichText:TextEdit.PlainText
                    text:page.rich||page.value||"（空）";background:null;padding:6
                }
            }
        }
    }

    contentItem:ColumnLayout {
        spacing:12
        Keys.onEscapePressed:desk.leave()
        RowLayout {
            Layout.fillWidth:true;spacing:10
            Glyph {name:"pencil";width:24;height:24;ink:Theme.auroraTeal}
            Text {text:"写作台";font.pixelSize:21;font.weight:Font.DemiBold;color:Theme.textPrimary}
            WriterField {
                id:titleInput;objectName:"writerTitle";Layout.fillWidth:true;Layout.minimumWidth:0;maximumLength:120
                placeholderText:"未命名稿件";font.pixelSize:15;readOnly:!desk.editable
                onTextEdited:desk.touch()
            }
            CardAction {objectName:"writerLibrary";primary:true;text:desk.service.library.pendingId?"设定库 · 待审":"设定库";onClicked:desk.openLibrary(!!desk.service.library.pendingId)}
            CardAction {visible:!desk.pending;enabled:desk.editable;objectName:"writerImport";text:"导入";onClicked:if(desk.commit())importFile.open()}
            CardAction {visible:!desk.pending;enabled:!!body.text.trim();objectName:"writerExport";text:"另存为";onClicked:exportFile.open()}
            CardAction {objectName:"writerClose";text:"返回对话";onClicked:desk.leave()}
        }

        RowLayout {
            visible:!desk.pending
            Layout.fillWidth:true;Layout.fillHeight:true;spacing:14
            Rectangle {
                Layout.fillWidth:true;Layout.minimumWidth:0;Layout.fillHeight:true
                radius:14;color:"#122033";border.color:"#334a63"
                ColumnLayout {
                    anchors.fill:parent;anchors.margins:desk.narrow?12:18;spacing:10
                    Flow {
                        Layout.fillWidth:true;spacing:6
                        Repeater {
                            model:[["plan","列大纲"],["draft","起草"],["polish","润色"],["shorten","精简"],["expand","扩写"],["append","续写"]]
                            CardAction {
                                required property var modelData
                                objectName:"writerAction_"+modelData[0]
                                visible:modelData[0]!=="draft" || !body.text.trim()
                                small:true;text:modelData[1]
                                enabled:desk.editable && (["draft","plan"].includes(modelData[0]) || !!body.text.trim())
                                onClicked:desk.launch(modelData[0])
                            }
                        }
                    }
                    Rectangle{height:1;color:Theme.divider;Layout.fillWidth:true}
                    ScrollView {
                        id:mainScroll;Layout.fillHeight:true;Layout.fillWidth:true;Layout.minimumWidth:0
                        contentWidth:availableWidth;clip:true
                        TextArea {
                            id:body;objectName:"writerBody"
                            wrapMode:TextEdit.Wrap;selectByMouse:true;textFormat:TextEdit.PlainText
                            persistentSelection:true;readOnly:!desk.editable
                            font.pixelSize:17;color:Theme.textPrimary;selectedTextColor:"white";selectionColor:"#365e82"
                            placeholderText:"在这里写下正文，或导入 Markdown 和 TXT 文稿。\n\n选中一段文字后，可只修改这一段。"
                            placeholderTextColor:Theme.textMuted;Accessible.name:"稿件正文"
                            background:null;padding:6;leftPadding:10;rightPadding:15
                            onTextChanged:desk.touch()
                            Keys.onPressed:event=>{
                                if(event.key===Qt.Key_S && event.modifiers&Qt.ControlModifier){
                                    event.accepted=true
                                    if(desk.editable)desk.commit(true)
                                }
                            }
                        }
                    }
                    Rectangle{height:1;color:Theme.divider;Layout.fillWidth:true}
                    RowLayout {
                        Layout.fillWidth:true;spacing:8
                        LabelLine {objectName:"writerStats"; text:desk.score+" 字"+(desk.goal?" / "+desk.goal:"")+"   ·   "+(desk.report.paragraphs||0)+" 段"+(desk.selected?"   ·   已选中局部":"");color:desk.goal&&desk.score>desk.goal?Theme.ember:Theme.textSecondary}
                        CardAction {text:"存版本";small:true;enabled:desk.editable && !!body.text;objectName:"writerSnapshot";onClicked:desk.commit(true)}
                    }
                    Rectangle{
                        visible:desk.goal>0;Layout.fillWidth:true;height:4;radius:2;color:"#31445a"
                        Rectangle{radius:2;height:4;width:parent.width*Math.min(1,desk.score/Math.max(1,desk.goal));color:desk.score>desk.goal?Theme.ember:Theme.auroraTeal}
                    }
                }
            }
            ColumnLayout {
                Layout.preferredWidth:desk.narrow?262:316;Layout.maximumWidth:desk.narrow?262:316
                Layout.fillHeight:true;spacing:8
                RowLayout {
                    Layout.fillWidth:true;spacing:4
                    Repeater {
                        model:["要求","结构","校对","版本"]
                        CardAction {
                            required property string modelData
                            required property int index
                            objectName:"writerTab_"+index
                            Layout.fillWidth:true;small:true
                            text:modelData+(index===2&&desk.report.issues?.length?" "+desk.report.issues.length:"")
                            primary:desk.section===index;onClicked:{desk.recalc();desk.section=index}
                        }
                    }
                }
                StackLayout {
                    currentIndex:desk.section
                    Layout.fillWidth:true;Layout.fillHeight:true;Layout.minimumWidth:0;Layout.minimumHeight:0
                    ScrollView {
                        id:prefs;clip:true;contentWidth:availableWidth
                        ColumnLayout {
                            width:prefs.availableWidth-10;spacing:8
                            LabelLine{text:"文体与读者";font.weight:Font.DemiBold}
                            WriterField {id:genre;objectName:"writerGenre";Layout.fillWidth:true;Layout.minimumWidth:0;maximumLength:48;readOnly:!desk.editable;placeholderText:"例如  科普文章、小说、报告";onTextEdited:desk.touch()}
                            WriterField {id:reader;objectName:"writerReader";Layout.fillWidth:true;Layout.minimumWidth:0;maximumLength:200;readOnly:!desk.editable;placeholderText:"这篇文章写给谁？";onTextEdited:desk.touch()}
                            LabelLine{text:"目标字数";font.weight:Font.DemiBold}
                            WriterField {id:targetCount;objectName:"writerGoal";Layout.fillWidth:true;Layout.minimumWidth:0
                                validator:IntValidator{bottom:0;top:500000}
                                readOnly:!desk.editable;placeholderText:"留空表示不限字数";onTextEdited:desk.touch()}
                            LabelLine{text:"文风与写作目的";font.weight:Font.DemiBold}
                            Area {id:tone;editorName:"writerStyle";Layout.preferredHeight:100;placeholder:"说明表达方式、文章目的或叙述视角"}
                            LabelLine{text:"必须保留的词语";font.weight:Font.DemiBold}
                            Area {id:locked;editorName:"writerLocked";Layout.preferredHeight:74;placeholder:"用逗号分隔人名、术语或特殊用词"}
                            LabelLine{text:"中文逐字计算，英文与数字按词计算。忽略标点、空白和围栏代码块。";color:Theme.textMuted}
                        }
                    }
                    ScrollView {
                        id:structure;contentWidth:availableWidth;clip:true
                        ColumnLayout {
                            width:structure.availableWidth-10;spacing:8
                            LabelLine{text:"分节大纲";font.weight:Font.DemiBold}
                            Area {id:outline;editorName:"writerOutline";Layout.preferredHeight:142;placeholder:"每节要讲什么？也可以让模型列大纲。"}
                            LabelLine{text:"资料与设定";font.weight:Font.DemiBold}
                            CardAction {small:true;text:"打开设定库";objectName:"writerStructureLibrary";onClicked:desk.openLibrary(false)}
                            Area {id:notes;editorName:"writerNotes";Layout.preferredHeight:132;placeholder:"人物｜姓名｜动机\n[ ] 待回收伏笔\n[x] 已解决线索\n资料来源与重要事实"}
                            LabelLine{text:"待跟进 "+(desk.report.openThreads||0)+" 项　已解决 "+(desk.report.closedThreads||0)+" 项";color:Theme.auroraTeal}
                            LabelLine{text:"正文目录";font.weight:Font.DemiBold}
                            LabelLine{visible:!desk.report.headings?.length;text:"使用 Markdown 标题或「第一章」等章名即可生成目录。";color:Theme.textMuted}
                            Repeater {
                                model:desk.report.headings||[]
                                IndexLine{required property var modelData;required property int index;objectName:"writerHeading_"+index;text:modelData.label;subtitle:"第 "+modelData.line+" 行";onClicked:desk.jump(modelData,false)}
                            }
                        }
                    }
                    ScrollView {
                        id:issues;contentWidth:availableWidth;clip:true
                        ColumnLayout {
                            width:issues.availableWidth-10;spacing:8
                            LabelLine{text:"选一条定位原文。表达和出处提示请结合上下文判断。";color:Theme.textMuted}
                            LabelLine{visible:!desk.report.issues?.length;text:body.text?"未发现当前规则覆盖的问题。":"写入正文后在这里查看建议。";color:Theme.auroraTeal}
                            Repeater {
                                model:desk.report.issues||[]
                                ColumnLayout {
                                    required property var modelData
                                    required property int index
                                    id:issue
                                    Layout.fillWidth:true;spacing:4
                                    IndexLine {objectName:"writerIssue_"+issue.index;text:issue.modelData.rule+"  ·  第 "+issue.modelData.line+" 行";subtitle:"「"+issue.modelData.quote+"」\n"+issue.modelData.reason;onClicked:desk.jump(issue.modelData,false)}
                                    CardAction {objectName:"writerFix_"+issue.index;small:true;visible:!!issue.modelData.fix;enabled:desk.editable;text:"改为「"+(issue.modelData.fix||"")+"」";onClicked:desk.jump(issue.modelData,true)}
                                }
                            }
                        }
                    }
                    ScrollView {
                        id:versions;contentWidth:availableWidth;clip:true
                        ColumnLayout {
                            width:versions.availableWidth-10;spacing:8
                            LabelLine {text:"保留最近 12 份本机快照。点击可先比较，再决定是否恢复。";color:Theme.textMuted}
                            LabelLine {visible:!desk.history.length;text:"还没有版本。点击「存版本」记录当前稿件。"}
                            Repeater {
                                model:desk.history
                                IndexLine {
                                    required property var modelData;required property int index
                                    objectName:"writerVersion_"+index
                                    text:modelData.label+"  ·  "+modelData.chars+" 字符";subtitle:modelData.stamp
                                    onClicked:{const id=modelData.id;if(desk.commit()&&desk.service.restore(desk.rev,id))desk.refresh()}
                                }
                            }
                        }
                    }
                }
            }
        }

        ColumnLayout {
            visible:desk.pending;Layout.fillWidth:true;Layout.fillHeight:true;spacing:10
            RowLayout {
                Layout.fillWidth:true
                Text{text:desk.review.label||"";font.pixelSize:18;font.weight:Font.DemiBold;color:Theme.textPrimary}
                LabelLine{text:desk.review.reason||"请核对后决定是否采用。";maximumLineCount:2;elide:Text.ElideRight}
                Text {text:"待确认";color:Theme.ember;font.pixelSize:13}
            }
            RowLayout {
                Layout.fillWidth:true;Layout.fillHeight:true;spacing:12
                ReadPane {visible:!!desk.review.before;caption:"原文  ·  "+(desk.review.original||0)+" 字";ink:"#ffbaba";value:desk.review.before||"";rich:desk.review.left||""}
                ReadPane {caption:"建议稿  ·  "+(desk.review.revised||0)+" 字";ink:Theme.auroraTeal;value:desk.review.after||"";rich:desk.review.right||""}
            }
            LabelLine {objectName:"writerRisks";visible:!!desk.review.warnings?.length;color:Theme.ember;text:(desk.review.warnings||[]).join("\n");maximumLineCount:5;elide:Text.ElideRight}
            RowLayout {
                Layout.fillWidth:true
                LabelLine{text:"采用后仅更新本会话的写作台，原稿会保留为版本。"}
                CardAction {objectName:"writerReject";text:"放弃建议";enabled:!controller.busy;onClicked:desk.decide(false)}
                CardAction {objectName:"writerAccept";text:desk.review.kind==="restore"?"恢复此版":"采用修订";primary:true;enabled:!controller.busy;onClicked:desk.decide(true)}
            }
        }
        RowLayout {
            visible:!desk.pending;Layout.fillWidth:true;spacing:10
            WriterField {id:instruction;objectName:"writerInstruction";Layout.fillWidth:true;Layout.minimumWidth:0;placeholderText:"补充要求，例如保留对话，把选段压缩到 150 字";maximumLength:600;readOnly:!desk.editable}
            CardAction {objectName:"writerCustom";text:desk.selected?"按要求改选段":"按要求改稿";primary:true;enabled:desk.editable && !!instruction.text.trim();onClicked:desk.launch("custom")}
        }
        RowLayout{
            Layout.fillWidth:true
            LabelLine {
                objectName:"writerStatus";font.pixelSize:12
                text:desk.service.error||desk.notice||"每个会话一份本地稿件。使用写作工具时，当前模型可按需读取稿件与设定。"
                color:desk.service.error?Theme.ember:Theme.textMuted
                maximumLineCount:2;elide:Text.ElideRight
            }
            Text {text:controller.busy?"生成中":desk.dirty?"待保存":desk.rev==="new"?"本地草稿":"已保存";color:desk.dirty?Theme.ember:Theme.auroraTeal;font.pixelSize:12}
        }
    }
}
