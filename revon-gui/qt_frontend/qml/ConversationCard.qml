import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: panel
    required property var card
    required property var material
    property var feed:null
    property bool demo:false
    property bool inView:true
    readonly property string kind:card.type||""
    readonly property bool pending:card.phase==="pending" && !!feed
    readonly property bool interactive:["selection","form","diff"].includes(kind)
    readonly property bool writable:pending || card.phase==="draft"
    readonly property bool reviewed:interactive && !writable && kind!=="diff"
    readonly property bool rich:kind==="chart"||kind==="artifact"
    readonly property bool hasMore:kind==="todo" && (card.items||[]).length>5
    readonly property int selectedCount:(input.options||[]).length + (input.custom?1:0)
    readonly property string caption:demo?"体验":card.phase==="expired"?"已结束":card.phase==="submitted"?(card.answer==="已跳过"?"已跳过":"已回复"):
        kind==="selection"?(card.multiple?(selectedCount?"已选 "+selectedCount+" 项":"可多选"):"单选"):
        kind==="todo"?ticks.length+" / "+(card.items||[]).length:kind==="diff"?"修改提案":
        kind==="progress"?"模型汇报":kind==="form"?"填写参数":""
    readonly property var symbols:({selection:"list-checks",form:"sliders-horizontal",diff:"file-code",progress:"clock-3",todo:"list-checks",
                                     file:"file-text",model:"box",agent:"network",approval:"shield",chart:"grid-2x2",artifact:"panels-top-left"})
    property var initial:pending?feed.draft(card.token):({})
    property var input:Object.assign({},initial)
    property string warning:""
    property string result:""
    property bool showAll:kind==="todo" && !!feed?.viewState(card.token).expanded
    property bool dataView:false
    property bool showAnswer:false
    readonly property string briefAnswer:(card.answer||"").split("\n").join("   ·   ")
    readonly property string checkId:(feed?.turnId||"")+":"+card.token
    property var ticks:kind==="todo"&&card.phase==="draft"?controller.cards.checklist(controller.sessionId,checkId):(card.checked||[])
    signal previewRequested(url file)
    signal leavePreview()
    signal scrollRequested(real delta)
    signal revealRequested(var row)
    onWarningChanged: if(warning && kind==="form" && writable)focusError.restart()
    Timer {id:focusError;interval:45;onTriggered:fieldBlock.item?.focusInvalid()}
    objectName:"conversationCard_"+kind
    implicitHeight:body.implicitHeight+(reviewed?24:34)
    radius:18;color:reviewed?"#e1142131":"#fa131f30";border.color:pending?"#506884":"#3d5066"
    function remember(){
        warning="";result=""
        if(pending)feed.cacheDraft(card.token,input)
    }
    function send(skip){
        warning=""
        if(pending) {
            const error=feed.respond(card.token,input,skip)
            if(error)warning=error
        } else if(card.phase==="draft"&&!skip) {
            const error=controller.cards.compose(card,input)
            if(error)warning=error
            else if(demo)leavePreview()
            else result="已放入输入框，检查后可发送。"
        }
    }
    function chooseDiff(yes){input={accepted:yes};send(false)}
    function focusSubmit(){submitAction.forceActiveFocus(Qt.TabFocusReason)}
    function toggle(i){
        if(card.phase==="display"&&feed){feed.toggle(card.token,i);return}
        ticks=ticks.includes(i)?ticks.filter(x=>x!==i):ticks.concat([i])
        controller.cards.check(controller.sessionId,checkId,ticks)
    }
    ColumnLayout {
        id:body;x:18;y:panel.reviewed?12:17;width:parent.width-36;spacing:panel.reviewed?5:12
        RowLayout {
            Layout.fillWidth:true;spacing:9
            Glyph {
                visible:panel.reviewed||["approval","progress","file","agent","model","diff"].includes(panel.kind)
                name:panel.reviewed?"check":panel.symbols[panel.kind]||"blocks"
                ink:panel.reviewed?Theme.auroraTeal:Theme.activeIcon;width:18;height:18
            }
            Text {
                Layout.fillWidth:true;Layout.minimumWidth:0;text:panel.card.title||"";textFormat:Text.PlainText
                color:panel.reviewed?Theme.textSecondary:Theme.textPrimary
                font.pixelSize:panel.reviewed?14:17;font.weight:Font.DemiBold;wrapMode:Text.Wrap
            }
            Rectangle {
                visible:panel.kind==="todo";width:panel.width<450?52:82;height:5;radius:3;color:"#344558"
                Rectangle {
                    height:parent.height;radius:3;color:Theme.auroraTeal
                    width:parent.width*panel.ticks.length/Math.max(1,(panel.card.items||[]).length)
                    Behavior on width {enabled:!controller.reduceMotion; NumberAnimation{duration:160;easing.type:Easing.OutCubic}}
                }
            }
            Text {
                visible:!!panel.caption;text:panel.caption;textFormat:Text.PlainText
                color:panel.reviewed||panel.kind==="todo"?Theme.auroraTeal:Theme.textSecondary;font.pixelSize:13
            }
            CardAction {
                objectName:"resetCalculator";visible:panel.kind==="calculator";text:"重置";small:true
                onClicked:calcBlock.item?.reset()
            }
            CardAction {
                objectName:"chartTable";visible:panel.kind==="chart";text:panel.dataView?"图表":"数据";small:true
                tip:panel.dataView?"返回交互图表":"查看未经筛选的原始数据"
                onClicked:panel.dataView=!panel.dataView
            }
            CardAction {
                objectName:"resetChart";visible:panel.kind==="chart" && !panel.dataView;text:"还原";small:true
                enabled:!!richView.item?.ready
                onClicked:richView.item?.resetChart()
            }
            CardAction {
                objectName:"cardExpandView";visible:panel.rich && !panel.dataView;text:"放大";small:true;tip:"展开查看、编辑或复制源码"
                enabled:!!richView.item?.ready
                onClicked:richView.item?.expandView()
            }
        }
        Text {visible:!panel.reviewed && !!panel.card.description && panel.card.description!==panel.card.title; Layout.fillWidth:true; Layout.minimumWidth:0; text:panel.card.description||""
              textFormat:Text.PlainText;color:Theme.textSecondary;font.pixelSize:13;wrapMode:Text.Wrap}
        RowLayout {
            Layout.fillWidth:true;visible:panel.reviewed && !!panel.card.answer && panel.card.answer!=="已跳过"
            Text {
                id:answerPreview
                Layout.fillWidth:true;Layout.minimumWidth:0
                text:panel.showAnswer?panel.card.answer||"":panel.briefAnswer;textFormat:Text.PlainText
                font.pixelSize:14;color:Theme.textBody
                wrapMode:panel.showAnswer?Text.Wrap:Text.NoWrap;elide:panel.showAnswer?Text.ElideNone:Text.ElideRight
            }
            CardAction {
                visible:panel.showAnswer || answerPreview.truncated
                text:panel.showAnswer?"收起":"详情";small:true;onClicked:panel.showAnswer=!panel.showAnswer
            }
        }
        Loader {
            active:panel.kind==="selection" && panel.writable
            Layout.fillWidth:true;visible:active
            sourceComponent: CardChoice {panel:body.parent}
        }
        Loader {
            id:fieldBlock
            active:panel.kind==="form" && panel.writable
            Layout.fillWidth:true;visible:active
            sourceComponent: CardFields {panel:body.parent}
        }
        ColumnLayout {
            visible:panel.kind==="diff"
            Layout.fillWidth:true;spacing:7
            Text {text:panel.card.name||"";textFormat:Text.PlainText;Layout.fillWidth:true;elide:Text.ElideMiddle;color:Theme.textSecondary;font.pixelSize:13}
            Loader {active:panel.kind==="diff";Layout.fillWidth:true;sourceComponent:CardDiff {patch:body.parent.card.patch||""}}
            Text {Layout.fillWidth:true; text:"这里只确认方案，尚未修改文件。实际写入仍按当前权限处理。"
                  color:Theme.ember;font.pixelSize:12;wrapMode:Text.Wrap}
            RowLayout {
                visible:panel.writable
                Item {Layout.fillWidth:true}
                CardAction { objectName:"cardDiffReject";text:"拒绝提案";onClicked:panel.chooseDiff(false) }
                CardAction { objectName:"cardDiffAccept";text:"接受提案";primary:true;onClicked:panel.chooseDiff(true) }
            }
        }
        RowLayout {
            visible:panel.kind==="progress";Layout.fillWidth:true
            Rectangle {
                Layout.fillWidth:true;Layout.preferredHeight:6;radius:3;color:"#38516b"
                Rectangle {height:6;radius:3;color:Theme.auroraTeal;width:parent.width*(panel.card.percent||0)/100}
            }
            Text {text:(panel.card.percent||0)+"%";color:Theme.auroraTeal;font.pixelSize:14}
        }
        ColumnLayout {
          visible:panel.kind==="todo";Layout.fillWidth:true;spacing:2
          Repeater {
            model:panel.kind==="todo"?(panel.showAll||!panel.hasMore?panel.card.items:panel.card.items.slice(0,4)):[]
            AbstractButton {
                id:task
                required property string modelData
                required property int index
                readonly property bool done:panel.ticks.includes(index)
                objectName:"cardTodo_"+index
                Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredHeight:Math.max(36,checkText.implicitHeight+12)
                Accessible.name:modelData; Accessible.role:Accessible.CheckBox;Accessible.checked:done
                hoverEnabled:true
                background:Rectangle {radius:8;color:task.hovered?"#1b8dc3ff":"transparent";border.color:task.visualFocus?Theme.focusRing:"transparent"}
                contentItem:RowLayout {
                    spacing:10
                    Rectangle {
                        width:18;height:18;radius:5;color:task.done?"#229f89":"#0d1929";border.color:task.done?Theme.auroraTeal:"#778ca8"
                        Text {anchors.centerIn:parent;text:task.done?"✓":"";color:"white";font.pixelSize:13}
                    }
                    Text {id:checkText;Layout.fillWidth:true;Layout.minimumWidth:0;text:task.modelData;textFormat:Text.PlainText
                          font.pixelSize:14;color:task.done?Theme.textMuted:Theme.textBody;font.strikeout:task.done;wrapMode:Text.Wrap}
                }
                HoverHandler {cursorShape:Qt.PointingHandCursor}
                onClicked:panel.toggle(index)
            }
          }
          CardAction {
              objectName:"todoExpand";visible:panel.hasMore;small:true
              Layout.topMargin:5
              text:panel.showAll?"收起清单":"展开其余 "+Math.max(0,(panel.card.items||[]).length-4)+" 项"
              onClicked:{panel.showAll=!panel.showAll;panel.feed?.saveView(panel.card.token,{expanded:panel.showAll})}
          }
        }
        Loader {
            id:calcBlock;active:panel.kind==="calculator";visible:active;Layout.fillWidth:true
            sourceComponent:CardCalculator {panel:body.parent}
        }
        Loader {
            active:panel.kind==="model";visible:active;Layout.fillWidth:true
            sourceComponent:CardModel {material:body.parent.material}
        }
        Loader {
            active:panel.kind==="agent";visible:active;Layout.fillWidth:true
            sourceComponent:CardTeam {
                material:body.parent.material;feed:body.parent.feed;showEmpty:true
                onSettingsRequested:body.parent.leavePreview()
            }
        }
        Loader {
            active:panel.kind==="chart" && panel.dataView;visible:active;Layout.fillWidth:true
            sourceComponent:CardChartTable {source:body.parent.card.content||""}
        }
        Loader {
            id:richView
            property bool entered:false
            property bool zoomed:false
            property int measuredHeight:0
            readonly property bool near:panel.rich && panel.inView
            active:panel.rich && (entered || zoomed)
            visible:panel.rich && !panel.dataView;Layout.fillWidth:true
            Layout.preferredHeight:item?.ready?item.docHeight:measuredHeight|| (panel.kind==="chart"?246:108)
            // Defer off-screen browsers. Never unmount a running app or an expanded view.
            function schedule(){
                if (near || entered) loadDelay.restart()
            }
            onNearChanged:schedule()
            onZoomedChanged:schedule()
            Component.onCompleted: schedule()
            Timer {
                id:loadDelay
                interval:richView.near?55:1600
                onTriggered:{
                    if(richView.near)richView.entered=true
                    else if(panel.kind==="chart" && !richView.zoomed){
                        if(richView.item?.ready)richView.measuredHeight=richView.item.docHeight
                        richView.entered=false
                    }
                }
            }
            sourceComponent: RichSurface {
                material:body.parent.material
                cardKind:body.parent.kind
                onEnlargedChanged:richView.zoomed=enlarged
                sourceText:body.parent.card.markdown||""
                identity:controller.sessionId+"-card-"+body.parent.card.token
                onScrollRequest:delta=>body.parent.scrollRequested(delta)
                onFileRequest:body.parent.previewRequested("")
            }
        }
        ColumnLayout {
            visible:panel.kind==="file";Layout.fillWidth:true;spacing:8
            RowLayout {
                Layout.fillWidth:true
                Text {text:panel.card.name||"";textFormat:Text.PlainText;Layout.fillWidth:true;Layout.minimumWidth:0
                      font.pixelSize:14;color:Theme.textPrimary;elide:Text.ElideMiddle}
                CardAction {
                    objectName:"cardFileOpen";text:"预览"
                    onClicked:panel.previewRequested(controller.cards.preview(panel.card.name,panel.card.content))
                }
                CardAction {
                    objectName:"cardFileDownload";text:"另存为";primary:true
                    onClicked:saveCard.choose("file",panel.card.name,panel.card.content)
                }
            }
            Text {
                Layout.fillWidth:true;Layout.minimumWidth:0
                text:panel.kind==="file"?(panel.card.content||"").trim().slice(0,600):""
                visible:!!text;maximumLineCount:3;elide:Text.ElideRight;wrapMode:Text.Wrap
                textFormat:Text.PlainText;color:Theme.textSecondary;font.pixelSize:13
            }
        }
        Text {
            visible:(!panel.reviewed && !!panel.card.answer) || !!panel.result || !!panel.warning
            text:panel.warning||panel.result||panel.card.answer||""
            textFormat:Text.PlainText;Layout.fillWidth:true;Layout.minimumWidth:0;wrapMode:Text.Wrap
            color:panel.warning?Theme.ember:Theme.auroraTeal;font.pixelSize:13
        }
        RowLayout {
            visible:panel.interactive && panel.writable && panel.kind!=="diff";Layout.fillWidth:true
            Text {Layout.fillWidth:true;Layout.minimumWidth:0;wrapMode:Text.Wrap;color:Theme.textMuted;font.pixelSize:12
                  text:panel.kind==="selection"&&!panel.card.allowCustom?"":panel.pending?"仅将回答提交给模型，请勿填写凭据。":"加入输入框后可编辑，请勿填写凭据。"}
            CardAction {objectName:"cardSkip";visible:panel.pending;text:"跳过";onClicked:panel.send(true)}
            CardAction {id:submitAction;objectName:"cardSubmit";text:panel.pending?"提交并继续":"加入回复";primary:true;onClicked:panel.send(false)}
        }
    }
    CardFileSave {
        id:saveCard
        onFinished:ok=>{
            panel.warning=ok?"":"未能保存，请保留原扩展名并检查目标位置。"
            panel.result=ok?"文件已保存。":""
        }
    }
}
