import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic
import QtQuick.Layouts
import QtQuick.Dialogs

Popup {
    id: lib
    objectName: "writerLore"
    required property var service
    required property string draft
    required property string draftTitle
    required property string scratchNotes
    required property int selectionStart
    required property int selectionEnd
    signal taskStarted()
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(1260,parent.width-48)
    height: Math.min(855,parent.height-48)
    padding: 18
    modal:true;focus:true
    closePolicy: Popup.NoAutoClose
    background:Rectangle {radius:18;color:"#101b2b";border.color:"#536981"}
    Overlay.modal:Rectangle{color:"#ba040a14"}
    property var db: ({})
    property int tab:0
    property string record:""
    property string source:""
    property string review:""
    property string mode:"auto"
    property bool dirty:false
    property bool filling:false
    property string notice:""
    property string confirm:""
    property var proceed:null
    property string filterText:""
    readonly property bool narrow:width<955
    readonly property bool canEdit:!!db.rev && !controller.busy
    readonly property bool hasSelection:selectionEnd>selectionStart
    readonly property bool suggested:!!db.pending?.id
    readonly property var same:record?null:(db.docs||[]).find(r=>r.kind===category.currentText&&r.name.trim().toLowerCase()===nameField.text.trim().toLowerCase())
    readonly property var shown:{
        const rows=db.docs||[]
        const kind=filterKind.currentIndex>0?filterKind.currentText:""
        if(!filterText && !kind)return rows
        const ids=new Set(service.filterDocs(filterText,kind))
        return rows.filter(x=>ids.has(x.id))
    }

    function touch(){
        if(visible && !filling){dirty=true;notice="";confirm="";proceed=null}
    }
    function unsaved(){notice="有未保存的修改。请先保存，或点「放弃修改」。"}
    function navigate(fn){
        if(dirty){unsaved();return}
        confirm="";proceed=null;notice=""
        fn()
    }
    function ask(text,fn){confirm=text;proceed=fn}
    function leave(){navigate(()=>lib.close())}
    function fillProfile(s){
        overview.text=s.logline||""
        perspective.text=s.perspective||""
        platform.text=s.platformTarget||""
        target.text=s.targetWordsWan||""
        rules.text=s.goldenFinger||""
        enabledToggle.checked=lib.db.auto!==false
        semanticToggle.checked=!!lib.db.semantic
        overview.rewind();rules.rewind()
    }
    function edit(row,pending){
        filling=true
        tab=0;review=pending?row.id:""
        record=pending?"":row.id||""
        nameField.text=row.name||""
        source=row.source||"手动创建"
        category.currentIndex=Math.max(0,service.categories.indexOf(row.kind||"人物"))
        tags.text=row.keywords||""
        content.text=row.text||""
        content.rewind()
        mode=row.mode||"auto"
        filling=false;dirty=false
    }
    function go(index){
        navigate(()=>{
            if(index===0)edit((record && service.get(record)) || (db.docs?.length?service.get(db.docs[0].id):{}),false)
            else if(index===1){filling=true;fillProfile(db.profile||{});tab=1;filling=false}
            else if(index===2){tab=2;query.forceActiveFocus()}
            else if(index===3)tab=3
            else if(index===4&&suggested)edit(db.pending,true)
        })
    }
    function showLibrary(preferPending){
        filling=true
        db=service.load()
        filterInput.text="";filterKind.currentIndex=0;filterText=""
        confirm="";notice="";proceed=null;record="";query.text=""
        if(preferPending&&suggested)edit(db.pending,true)
        else edit(db.docs?.length?service.get(db.docs[0].id):{},false)
        filling=false
        open()
    }
    function fromText(what){
        navigate(()=>{
            const body=what==="notes"?scratchNotes:hasSelection?draft.slice(selectionStart,selectionEnd):draft
            if(!body.trim()){notice="暂无可用内容。";return}
            if(body.length>120000){notice="内容过长，请在写作台选中一段再加入。";return}
            const title=what==="notes"?"资料与设定":hasSelection?"正文选段":"前文"
            edit({name:(title+(draftTitle?" · "+draftTitle:"")).slice(0,100),kind:what==="notes"?"资料":"前文",text:body,source:title},false)
            dirty=true;notice="已复制到编辑区，保存后入库。原文不会改变。"
        })
    }
    function distill(src){
        if(dirty){unsaved();return}
        if(service.distill(src,selectionStart,selectionEnd)){
            close()
            taskStarted()
        }
    }
    function apply(action,raw){
        confirm="";proceed=null
        const d=service.change(db.session,db.rev,action,raw)
        if(!d.rev)return false
        db=d;dirty=false
        if(action==="settings"){
            notice="已保存作品设定和引用偏好。"
        }else{
            filterInput.text="";filterKind.currentIndex=0;filterText=""
            edit(d.docs.length?service.get(d.docs[0].id):{},false)
            notice=action==="discard"?"已放弃待入库建议。":action==="delete"?"已移除条目。":action==="merge"?"已合并设定库。":"已保存到当前作品。"
        }
        return true
    }
    function save(){
        if(tab===1)return apply("settings",{auto:enabledToggle.checked,semantic:semanticToggle.checked,
            profile:{perspective:perspective.text,platformTarget:platform.text,targetWordsWan:target.text,logline:overview.text,goldenFinger:rules.text}})
        const payload={name:nameField.text,kind:category.currentText,text:content.text,keywords:tags.text,
                       source:source,id:record,pending:review,mode:mode}
        if(same){
            payload.appendTo=same.id
            ask("将这段文字追加到同名条目，保留原内容、别名及原引用方式。任何一方为仅本地时，合并后仅本地保留。",()=>apply("append",payload))
            return false
        }
        return apply("save",payload)
    }
    function revert(){
        dirty=false;confirm=""
        if(tab===1)go(1)
        else if(review&&suggested)go(4)
        else go(0)
    }
    function importPicked(url){
        const d=service.importFile(url)
        if(d.type==="profile"){
            filling=true;tab=1;fillProfile(Object.assign({},db.profile,d.profile));filling=false
            dirty=true;notice="已读取作品设置，请核对后保存。"
        }else if(d.type==="bundle"){
            ask("合并 "+d.count+" 条设定？将保留原条目，作品设置仅补空白字段。",()=>apply("merge",{}))
        }else if(d.type==="doc"){
            edit(d,false);dirty=true;notice="请核对内容并选择分类，保存后入库。"
        }
    }
    onClosed:{dirty=false;confirm="";proceed=null;db=({});record="";review="";notice="";filterText="";content.text=""}
    Connections {
        target:lib.service
        function onChanged(){
            if(lib.visible && !lib.dirty && lib.service.pendingId && !lib.suggested)syncPending.restart()
        }
    }
    Timer {id:syncPending;interval:120;onTriggered:if(lib.visible&&!lib.dirty)lib.showLibrary(true)}
    Timer {id:filterDelay;interval:140;onTriggered:lib.filterText=filterInput.text.trim()}
    FileDialog {
        id:pick
        title:"导入设定 · 先核对再入库"
        nameFilters:["设定文档 (*.md *.txt *.markdown *.json)"]
        onAccepted:lib.importPicked(selectedFile)
    }
    FileDialog {
        id:saveCopy;fileMode:FileDialog.SaveFile;defaultSuffix:"json"
        title:"导出当前作品的全部已保存设定（含仅本地条目）"
        nameFilters:["Revon 设定库 (*.json)"]
        onAccepted:if(lib.service.exportFile(selectedFile))lib.notice="已导出设定库副本。"
    }
    component Caption:Text {
        Layout.fillWidth:true;Layout.minimumWidth:0;textFormat:Text.PlainText
        wrapMode:Text.Wrap;color:Theme.textSecondary;font.pixelSize:13
    }
    component Combo:Basic.ComboBox {
        id:selector
        implicitHeight:36
        contentItem:Text {
            leftPadding:9;rightPadding:25;text:selector.currentText;textFormat:Text.PlainText
            verticalAlignment:Text.AlignVCenter;elide:Text.ElideRight;color:Theme.textPrimary;font.pixelSize:14
        }
        background:Rectangle{color:"#0d1929";radius:9;border.color:selector.activeFocus?Theme.auroraTeal:"#405572"}
        indicator:Glyph{name:"chevron-down";height:14;width:14;x:selector.width-22;y:(selector.height-height)/2}
        delegate:Basic.ItemDelegate{
            required property string modelData
            required property int index
            width:selector.width;highlighted:index===selector.highlightedIndex
            background:Rectangle{color:parent.highlighted?"#325577":"#192a40"}
            contentItem:Text {text:modelData;color:Theme.textBody;elide:Text.ElideRight;textFormat:Text.PlainText}
        }
    }
    component Memo:ScrollView {
        id:memo
        property alias text:value.text
        property alias hint:value.placeholderText
        property alias fieldName:value.objectName
        function rewind(){value.cursorPosition=0;contentItem.contentY=0}
        Layout.fillWidth:true;Layout.minimumWidth:0;contentWidth:availableWidth;clip:true
        background:Rectangle{radius:11;color:"#0e1928";border.color:value.activeFocus?Theme.auroraTeal:"#384b61"}
        TextArea {
            id:value;readOnly:!lib.canEdit;wrapMode:TextEdit.Wrap;selectByMouse:true
            color:Theme.textBody;placeholderTextColor:Theme.textMuted;font.pixelSize:15;textFormat:TextEdit.PlainText
            background:null;padding:13;Accessible.name:placeholderText
            onTextChanged:lib.touch()
        }
    }
    component Pane:Rectangle {
        radius:14;color:"#142236";border.color:"#34485e"
        Layout.fillWidth:true;Layout.fillHeight:true;Layout.minimumWidth:0;Layout.minimumHeight:0
    }
    contentItem:ColumnLayout {
        spacing:lib.narrow?9:13
        Keys.onEscapePressed:lib.leave()
        RowLayout {
            Layout.fillWidth:true;spacing:10
            Glyph{name:"book-open";width:24;height:24;ink:Theme.auroraTeal}
            Text{text:"设定库";font.pixelSize:21;color:Theme.textPrimary;font.weight:Font.DemiBold}
            Caption {
                text:(lib.draftTitle||"当前作品")+"    ·    "+(lib.db.docs?.length||0)+" 条"
                maximumLineCount:1;elide:Text.ElideRight
            }
            CardAction {objectName:"loreImport";text:"导入";enabled:lib.canEdit;tip:"导入 TXT、Markdown、设定库或墨匠作品设置文件";onClicked:lib.navigate(()=>pick.open())}
            CardAction {objectName:"loreExport";text:"导出";enabled:!!lib.db.rev;tip:"导出全部已保存条目和作品设定，含仅本地条目";onClicked:lib.navigate(()=>saveCopy.open())}
            CardAction {objectName:"loreClose";text:"返回写作台";onClicked:lib.leave()}
        }
        RowLayout {
            Layout.fillWidth:true;spacing:6
            Repeater {
                model:["我的设定","作品设定","检索测试","提炼与收录"]
                CardAction {
                    required property int index
                    required property string modelData
                    objectName:"loreTab_"+index;small:true
                    text:modelData;primary:lib.tab===index&&!lib.review
                    onClicked:lib.go(index)
                }
            }
            CardAction {objectName:"lorePending";visible:lib.suggested;text:"待入库";primary:!!lib.review;small:true;onClicked:lib.go(4)}
            Item{Layout.fillWidth:true}
            Text {visible:!lib.narrow;color:lib.db.auto?Theme.auroraTeal:Theme.textMuted;text:lib.db.auto?"自动参考已开启":"自动参考已关闭";font.pixelSize:13}
        }
        RowLayout {
            Layout.fillWidth:true;Layout.fillHeight:true;spacing:14
            ColumnLayout {
                id:rail
                Layout.preferredWidth:lib.narrow?212:286;Layout.maximumWidth:lib.narrow?212:286
                Layout.fillHeight:true;spacing:9
                RowLayout {
                    Layout.fillWidth:true
                    Combo {
                        id:filterKind;objectName:"loreCategoryFilter";Layout.fillWidth:true;Layout.minimumWidth:0
                        model:["全部分类"].concat(Array.from(lib.service.categories));currentIndex:0
                        Accessible.name:"筛选分类"
                    }
                    CardAction {
                        objectName:"loreNew";text:"新建";primary:true;enabled:lib.canEdit
                        onClicked:lib.navigate(()=>{lib.edit({kind:filterKind.currentIndex>0?filterKind.currentText:"人物"},false);nameField.forceActiveFocus()})
                    }
                }
                WriterField {
                    id:filterInput;objectName:"loreFilter";Layout.fillWidth:true;Layout.minimumWidth:0
                    placeholderText:"搜索名称、别名、内容";onTextChanged:filterDelay.restart()
                }
                ListView {
                    id:entries;objectName:"loreList";Layout.fillHeight:true;Layout.fillWidth:true;clip:true
                    model:lib.shown;spacing:7;boundsBehavior:Flickable.StopAtBounds
                    ScrollBar.vertical:AppScrollBar{}
                    delegate:AbstractButton{
                        id:item
                        required property var modelData
                        required property int index
                        objectName:"loreItem_"+index
                        width:entries.width-9;height:85
                        readonly property bool chosen:lib.tab===0&&lib.record===modelData.id
                        hoverEnabled:true;Accessible.name:modelData.kind+" "+modelData.name
                        background:Rectangle{
                            radius:12;color:item.chosen?"#193b42":item.hovered?"#233852":"#17263a"
                            border.color:item.visualFocus?Theme.focusRing:item.chosen?Theme.auroraTeal:"#30445c"
                        }
                        contentItem:ColumnLayout {
                            spacing:3
                            RowLayout {
                                Layout.topMargin:9;Layout.leftMargin:12;Layout.rightMargin:10;Layout.fillWidth:true
                                Text{text:item.modelData.kind;color:Theme.auroraTeal;font.pixelSize:12}
                                Item{Layout.fillWidth:true}
                                Text{text:item.modelData.mode==="pin"?"常驻":item.modelData.mode==="private"?"仅本地":"按需";color:Theme.textMuted;font.pixelSize:12}
                            }
                            Text{text:item.modelData.name;font.pixelSize:15;font.weight:Font.DemiBold;color:Theme.textPrimary;elide:Text.ElideRight;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.leftMargin:12;Layout.rightMargin:9;textFormat:Text.PlainText}
                            Text{text:item.modelData.sample;font.pixelSize:12;color:Theme.textSecondary;elide:Text.ElideRight;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.leftMargin:12;Layout.rightMargin:9;Layout.bottomMargin:10;textFormat:Text.PlainText}
                        }
                        onClicked:lib.navigate(()=>lib.edit(lib.service.get(modelData.id),false))
                    }
                    Text {
                        visible:!entries.count;width:parent.width-20;x:8;y:30;wrapMode:Text.Wrap
                        text:lib.db.docs?.length?"没有匹配的条目。":"还没有条目。可新建人物、地点或规则，也可以从正文、笔记和对话中收录。"
                        color:Theme.textMuted;font.pixelSize:14;lineHeight:1.35
                    }
                }
                Caption{text:(lib.db.total||0)+" 字符  ·  本会话独立保存";font.pixelSize:12;color:Theme.textMuted}
            }
            Pane {
                visible:lib.tab===0
                ColumnLayout {
                    anchors.fill:parent;anchors.margins:lib.narrow?13:19;spacing:10
                    RowLayout {
                        Layout.fillWidth:true
                        Text{text:lib.review?"确认设定":lib.record?"编辑设定":"新建设定";color:Theme.textPrimary;font.pixelSize:17;font.weight:Font.DemiBold}
                        Item{Layout.fillWidth:true}
                        Text {Layout.maximumWidth:lib.width*.3;elide:Text.ElideMiddle;textFormat:Text.PlainText;text:lib.source;color:lib.review?Theme.ember:Theme.textMuted;font.pixelSize:12}
                    }
                    RowLayout{
                        Layout.fillWidth:true;spacing:8
                        Combo {
                            id:category;objectName:"loreKind";Layout.preferredWidth:lib.narrow?100:128
                            model:lib.service.categories;enabled:lib.canEdit;Accessible.name:"设定分类";onActivated:lib.touch()
                        }
                        WriterField {
                            id:nameField;objectName:"loreName";Layout.fillWidth:true;Layout.minimumWidth:0
                            placeholderText:"条目名称，例如 林澜";maximumLength:100;readOnly:!lib.canEdit;onTextEdited:lib.touch()
                        }
                    }
                    WriterField {
                        id:tags;objectName:"loreKeys";Layout.fillWidth:true;Layout.minimumWidth:0;maximumLength:360
                        placeholderText:"别名、关键词，用逗号分隔";readOnly:!lib.canEdit;onTextEdited:lib.touch()
                    }
                    Memo {
                        id:content;fieldName:"loreText";Layout.fillHeight:true;Layout.minimumHeight:70
                        hint:"写下身份、动机、关系或重要规则。\n\n可直接粘贴长文，检索时会按章节和段落查找相关片段。"
                    }
                    RowLayout {
                        Layout.fillWidth:true;spacing:5
                        Repeater {
                            model:[["auto","按需参考"],["pin","常驻参考"],["private","仅本地"]]
                            CardAction {
                                required property var modelData
                                objectName:"loreMode_"+modelData[0];text:modelData[1];small:true;enabled:lib.canEdit
                                primary:lib.mode===modelData[0]
                                onClicked:{lib.mode=modelData[0];lib.touch()}
                            }
                        }
                        Item{Layout.fillWidth:true}
                        Text {text:content.text.length+" 字符";font.pixelSize:12;color:Theme.textMuted}
                    }
                    Caption {
                        text:lib.same?"已有同名条目。可更名另存，或追加到原条目。":lib.mode==="private"?"仅在库中查看，此条目不参与模型检索。":
                             lib.mode==="pin"?"自动参考开启时优先带入最相关的一段。":"写作时根据名称、别名和内容匹配，相关片段会发给当前模型。"
                        font.pixelSize:12;color:Theme.textMuted
                    }
                    RowLayout {
                        Layout.fillWidth:true
                        CardAction {
                            objectName:"loreRemove";visible:!!lib.record||!!lib.review;enabled:lib.canEdit
                            text:lib.review?"放弃建议":"删除条目"
                            onClicked:lib.ask(lib.review?"确认放弃这份待入库建议？":"确认移除此条设定？正文和笔记不受影响。",()=>lib.apply(lib.review?"discard":"delete",{id:lib.record,pending:lib.review}))
                        }
                        Item{Layout.fillWidth:true}
                        CardAction {visible:lib.dirty;objectName:"loreRevert";text:"放弃修改";onClicked:lib.revert()}
                        CardAction {objectName:"loreSave";text:lib.same?"合并到原条目":lib.review?"确认入库":"保存条目";primary:true
                            enabled:lib.canEdit&&!!nameField.text.trim()&&!!content.text.trim();onClicked:lib.save()}
                    }
                }
            }
            Pane {
                visible:lib.tab===1
                ColumnLayout {
                    anchors.fill:parent;anchors.margins:lib.narrow?13:18;spacing:10
                    ScrollView {
                        id:scroll;Layout.fillWidth:true;Layout.fillHeight:true;contentWidth:availableWidth;clip:true
                        ColumnLayout {
                            width:scroll.availableWidth-12;spacing:9
                            Caption {text:"一句话梗概";color:Theme.textPrimary;font.pixelSize:15;font.weight:Font.DemiBold}
                            Memo {id:overview;fieldName:"loreLogline";Layout.preferredHeight:76;hint:"主角想达成什么，谁或什么阻止了他？"}
                            GridLayout {
                                Layout.fillWidth:true;columns:lib.narrow?2:3;columnSpacing:8
                                WriterField {id:perspective;objectName:"lorePerspective";Layout.fillWidth:true;Layout.minimumWidth:0;placeholderText:"叙事视角";maximumLength:100;readOnly:!lib.canEdit;onTextEdited:lib.touch()}
                                WriterField {id:platform;objectName:"lorePlatform";Layout.fillWidth:true;Layout.minimumWidth:0;placeholderText:"目标平台";maximumLength:80;readOnly:!lib.canEdit;onTextEdited:lib.touch()}
                                WriterField {id:target;objectName:"loreTarget";Layout.fillWidth:true;Layout.minimumWidth:0;placeholderText:"目标总字数（万字）";maximumLength:10;readOnly:!lib.canEdit;onTextEdited:lib.touch()}
                            }
                            Caption{text:"核心规则与能力边界";font.pixelSize:15;color:Theme.textPrimary;font.weight:Font.DemiBold}
                            Memo {id:rules;fieldName:"loreRules";Layout.preferredHeight:112;hint:"世界观约束、能力的触发条件、限制与代价。非虚构作品可写事实边界。"}
                            RowLayout{
                                Layout.fillWidth:true
                                Caption{text:"自动参考作品设定与匹配条目";color:Theme.textBody}
                                Switch{id:enabledToggle;objectName:"loreAuto";onToggled:lib.touch();enabled:lib.canEdit;Accessible.name:"自动参考"}
                            }
                            Caption{text:"关闭后停止自动引用。仍可手动检索或要求模型查询已开放的条目。";font.pixelSize:12}
                            RowLayout {
                                Layout.fillWidth:true
                                Caption{text:"本机 BGE-M3 语义重排";color:Theme.textBody}
                                Switch{id:semanticToggle;objectName:"loreSemantic";onToggled:lib.touch();enabled:lib.canEdit;Accessible.name:"本机语义重排"}
                            }
                            Caption{text:"可选。仅访问 127.0.0.1:8101 已运行的 BGE-M3，不下载或启动模型。服务不可用时继续本地检索。";font.pixelSize:12}
                        }
                    }
                    RowLayout {
                        Item{Layout.fillWidth:true}
                        CardAction {text:"放弃修改";visible:lib.dirty;onClicked:lib.revert()}
                        CardAction {text:"保存作品设定";objectName:"loreSaveSettings";primary:true;enabled:lib.canEdit;onClicked:lib.save()}
                    }
                }
            }
            Pane {
                visible:lib.tab===2
                ColumnLayout {
                    anchors.fill:parent;anchors.margins:16;spacing:12
                    RowLayout {
                        WriterField{id:query;objectName:"loreQuery";Layout.fillWidth:true;Layout.minimumWidth:0;placeholderText:"输入问题、人名或物品，测试能找到哪些设定";maximumLength:600;onAccepted:if(text.trim())lib.service.test(text)}
                        CardAction{objectName:"loreSearch";text:lib.service.searching?"查找中…":"检索";enabled:!!query.text.trim()&&!lib.service.searching;primary:true;onClicked:lib.service.test(query.text)}
                    }
                    Caption {text:lib.service.method?lib.service.method+"  ·  "+lib.service.hits.length+" 个相关片段":"只在本机查找，最多显示五段。仅本地条目不参与检索。"}
                    ListView {
                        id:results;objectName:"loreResults";clip:true;Layout.fillWidth:true;Layout.fillHeight:true
                        model:lib.service.hits;spacing:10;ScrollBar.vertical:AppScrollBar{}
                        delegate:Rectangle {
                            id:hit
                            required property var modelData
                            required property int index
                            width:results.width-12;height:lines.implicitHeight+22;color:"#0e1b2c";radius:12;border.color:"#344c65"
                            Column {
                                id:lines;x:13;y:11;width:parent.width-26;spacing:8
                                Text {textFormat:Text.PlainText;wrapMode:Text.Wrap;width:parent.width;color:Theme.auroraTeal;font.pixelSize:14;font.weight:Font.DemiBold
                                    text:hit.modelData.name+"  ·  "+(hit.modelData.heading||hit.modelData.kind)+"  ·  第 "+hit.modelData.index+" 段"}
                                TextEdit {textFormat:TextEdit.PlainText;text:hit.modelData.text;readOnly:true;selectByMouse:true;wrapMode:TextEdit.Wrap;width:parent.width;color:Theme.textBody;font.pixelSize:14}
                                Row {
                                    spacing:10
                                    Text {text:"相关度 "+Number(hit.modelData.score).toFixed(2);font.pixelSize:13;color:Theme.textSecondary;anchors.verticalCenter:parent.verticalCenter}
                                    CardAction {text:"打开条目";small:true;objectName:"loreOpenHit_"+hit.index;onClicked:lib.edit(lib.service.get(hit.modelData.id),false)}
                                }
                            }
                        }
                        Text {visible:!!lib.service.method && !results.count;text:"没有找到相关设定，请试试别名或其他关键词。";width:parent.width;wrapMode:Text.Wrap;color:Theme.textMuted;font.pixelSize:14}
                    }
                }
            }
            Pane {
                visible:lib.tab===3
                ScrollView {
                    id:addSources;anchors.fill:parent;anchors.margins:18;contentWidth:availableWidth;clip:true
                    ColumnLayout {
                        width:addSources.availableWidth-10;spacing:14
                        Caption{text:"从已有材料收录";font.pixelSize:17;font.weight:Font.DemiBold;color:Theme.textPrimary}
                        Caption{text:"复制到编辑区，确认名称和分类后保存。不会修改原稿或旧笔记。"}
                        Flow {
                            Layout.fillWidth:true;spacing:8
                            CardAction{text:lib.hasSelection?"复制选段":"复制正文";objectName:"loreFromBody";enabled:lib.canEdit&&!!lib.draft.trim();onClicked:lib.fromText("body")}
                            CardAction{text:"复制原有笔记";objectName:"loreFromNotes";enabled:lib.canEdit&&!!lib.scratchNotes.trim();onClicked:lib.fromText("notes")}
                        }
                        Rectangle{Layout.fillWidth:true;implicitHeight:1;color:Theme.divider}
                        Caption{text:"AI 提炼设定";font.pixelSize:17;font.weight:Font.DemiBold;color:Theme.textPrimary}
                        Caption{text:"把最近对话或正文交给当前模型整理成待入库建议。请检查人物、时间和伏笔是否已经确定。确认前不会参与检索。"}
                        Flow {
                            Layout.fillWidth:true;spacing:8
                            CardAction{text:"提炼最近对话";objectName:"loreChatAI";primary:true;enabled:lib.canEdit&&!lib.suggested;onClicked:lib.distill("chat")}
                            CardAction{text:lib.hasSelection?"提炼正文选段":"提炼当前正文";objectName:"loreBodyAI";enabled:lib.canEdit&&!lib.suggested&&!!lib.draft.trim();onClicked:lib.distill("body")}
                        }
                        Caption{text:lib.suggested?"已有待入库建议，请先处理。":"对话最多取最近 20 条、合计 1 万字符。正文最多取 1.2 万字符。";font.pixelSize:12;color:Theme.textMuted}
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth:true
            Caption {
                objectName:"loreNotice"
                text:lib.confirm||lib.service.error||lib.notice||(lib.dirty?"有未保存的修改。":"当前作品独立保存。切换作品可用导出和导入迁移设定。")
                color:lib.confirm||lib.service.error||lib.dirty?Theme.ember:Theme.textMuted
                font.pixelSize:12;maximumLineCount:2;elide:Text.ElideRight
            }
            CardAction{visible:!!lib.confirm;objectName:"loreCancel";text:"取消";small:true;onClicked:{lib.confirm="";lib.proceed=null}}
            CardAction{visible:!!lib.confirm;objectName:"loreConfirm";text:"确认";primary:true;small:true;onClicked:{const fn=lib.proceed;if(fn)fn()}}
        }
    }
}
