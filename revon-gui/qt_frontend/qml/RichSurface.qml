import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import QtWebEngine

Item {
    id: surface
    required property var material
    property string sourceText: ""
    property string identity: ""
    property bool gallery: false
    property string cardKind: ""
    function expandView(){if(ready && !stage)zoom.open()}
    function resetChart(){
        if(ready && cardKind==="chart")web.runJavaScript("window.RevonView?.resetChart()")
    }
    property bool stage: false
    property var localFile: ({})
    property int docHeight: 55
    property bool ready: false
    property bool loaded: false
    property string problem: ""
    property int generation: 0
    property int recoveryCount: 0
    property bool flushing: false
    property bool flushAgain: false
    property bool closing: false
    readonly property bool enlarged: zoom.visible
    readonly property string homeUrl:"revonview://ui/index.html"
    property var pendingSave: null
    property string activeKey:""
    signal scrollRequest(real delta)
    signal fileRequest()
    signal dismissed()

    function address(){
        return localFile?.key || messageRenderer.stateKey(identity,sourceText)
    }
    function invalidate(){
        ++generation
        flushing=false
        flushAgain=false
        ready=false
        drain.stop()
    }
    function failed(message){
        if(closing || recovery.running || problem)return
        invalidate()
        startup.stop()
        loaded=false
        if(recoveryCount===0){
            ++recoveryCount
            recovery.restart()
        }else{
            problem=message
            docHeight=104
        }
    }
    function restartView(){
        if(closing)return
        invalidate()
        problem=""
        loaded=false
        startup.restart()
        web.reload()
    }
    function schedule(){
        if(closing)return
        if(problem){
            recoveryCount=0
            restartView()
        }else if(loaded){
            invalidate()
            reloadTimer.restart()
        }
    }
    function render(){
        if(closing || !loaded || web.url.toString()!==homeUrl)return
        reloadTimer.stop()
        invalidate()
        startup.restart()
        const seq=generation
        const k=address()
        activeKey=k
        const opts={text:sourceText,gallery:gallery,stage:stage||enlarged,card:cardKind,sequence:seq,
                    file:localFile,cache:gallery?"{}":messageRenderer.recall(k),reduced:!!material.reduced}
        problem=""
        web.runJavaScript("if(window.RevonView && window.DOMPurify){window.RevonView.show("+JSON.stringify(opts)+");} window.DOMPurify && typeof window.RevonView",result=>{
            if(!surface || surface.closing || seq!==surface.generation)return
            if(result!=="object"){surface.failed("本地预览组件未加载。");return}
            if(!drain.running)drain.start()
        })
    }
    function update(){
        if(closing || !loaded || reloadTimer.running || web.url.toString()!==homeUrl)return
        if(flushing){flushAgain=true;return}
        flushing=true
        const seq=generation
        web.runJavaScript("window.RevonView && window.RevonView.flush()",result=>{
            if(!surface || surface.closing || seq!==surface.generation)return
            surface.flushing=false
            if(surface.flushAgain){surface.flushAgain=false;if(!drain.running)drain.start()}
            if(!result)return
            let packet
            try{packet=JSON.parse(result)}catch(e){return}
            if(!packet||packet.sequence!==seq||!packet.ready)return
            if(!surface.enlarged)surface.docHeight=Math.max(24, Math.min(950, Number(packet.height)||40))
            if(packet.cache && !surface.gallery && surface.activeKey)
                messageRenderer.remember(surface.activeKey,packet.cache,!!packet.durable)
            startup.stop()
            surface.ready=true
            for(const evt of packet.events||[]){
                if(evt.action==="reloadView"){surface.recoveryCount=0;surface.restartView();return}
                if(evt.action==="link" && /^https?:\/\//i.test(evt.value))controller.openLink(evt.value)
                if(evt.action==="wheel" && !surface.enlarged && !surface.stage)surface.scrollRequest(Number(evt.value)||0)
                if(evt.action==="copy" && typeof evt.value==="string")controller.copyText(evt.value)
                if(evt.action==="composeCard" && typeof evt.value==="string" && !controller.busy) {
                    controller.cards.appendDraft(evt.value)
                    if (surface.enlarged) zoom.close()
                    if (surface.stage) {surface.dismissed();return}
                }
                if(evt.action==="expand" && !surface.stage && !surface.enlarged)zoom.open()
                if(evt.action==="file")surface.fileRequest()
                if(evt.action==="save" && typeof evt.value?.content==="string" && !saveAs.visible) {
                    surface.pendingSave=evt.value
                    saveAs.defaultSuffix=evt.value.type==="image/png"?"png":"txt"
                    saveAs.title="另存为 · "+String(evt.value.name||"副本").slice(0,80)
                    saveAs.open()
                }
            }
        })
    }
    function syncZoom(){
        if(loaded)web.runJavaScript("window.RevonView?.resizeStage("+String(stage||enlarged)+")")
    }
    onEnlargedChanged:Qt.callLater(syncZoom)
    onSourceTextChanged: schedule()
    onIdentityChanged: schedule()
    onLocalFileChanged: schedule()
    onGalleryChanged: schedule()
    Component.onCompleted: if(!ready)startup.restart()
    Component.onDestruction: {closing=true;++generation}
    Timer { id:reloadTimer;interval:12;onTriggered:surface.render() }
    Timer { id:drain;interval:16;onTriggered:surface.update() }
    // Poll only while the first layout is pending. A missed title notification can't stall startup.
    Timer { interval:180;repeat:true;running:surface.loaded && !surface.ready && !surface.closing;onTriggered:surface.update() }
    Timer { id:startup;interval:surface.localFile?.token?45000:14000;onTriggered:surface.failed("预览加载超时。") }
    Timer { id:recovery;interval:300;onTriggered:surface.restartView() }
    FileDialog {
        id:saveAs;fileMode:FileDialog.SaveFile
        nameFilters:surface.pendingSave?.type==="image/png"?["PNG 图片 (*.png)"]:["源码与文本 (*.txt *.md *.js *.html *.css *.ts *.json *.py *.svg *.cpp)"]
        onAccepted:{
            const ok=messageRenderer.saveCopy(selectedFile,surface.pendingSave.content,surface.pendingSave.type)
            web.runJavaScript("window.dispatchEvent(new CustomEvent('saved',{detail:"+String(ok)+"}))")
            surface.pendingSave=null
        }
        onRejected:surface.pendingSave=null
    }
    Popup {
        id:zoom;objectName:"richExpanded"
        parent:Overlay.overlay; anchors.centerIn:parent
        width:Math.min(parent.width-32,1540);height:parent.height-32
        modal:true;focus:true;padding:12;closePolicy:Popup.CloseOnEscape
        background: Rectangle {radius:18;color:"#101925";border.color:"#425977"}
        contentItem: ColumnLayout {
            spacing:6
            RowLayout {
                Layout.fillWidth:true
                Text {text:"展开查看";color:Theme.textPrimary;font.pixelSize:16;font.weight:Font.DemiBold;leftPadding:10}
                Item { Layout.fillWidth:true }
                GlassButton { objectName:"richRestore";material:surface.material; text:"返回对话";glyph:"x";onClicked:zoom.close() }
            }
            Item { id:big;Layout.fillWidth:true;Layout.fillHeight:true;clip:true }
        }
    }
    WebEngineView {
        id:web
        objectName:surface.stage?"richStageWeb":"richInlineWeb"
        parent:surface.enlarged?big:surface
        anchors.fill:parent
        profile:messageRenderer.profile
        url:surface.homeUrl
        backgroundColor:"transparent"
        settings.localContentCanAccessRemoteUrls:false
        settings.localContentCanAccessFileUrls:false
        settings.javascriptCanAccessClipboard:false
        settings.javascriptCanOpenWindows:false
        settings.focusOnNavigationEnabled:false
        settings.localStorageEnabled:false
        settings.pluginsEnabled:false
        settings.fullScreenSupportEnabled:false
        settings.webGLEnabled:true
        settings.playbackRequiresUserGesture:true
        onLoadingChanged:info=>{
            if(info.status===WebEngineView.LoadSucceededStatus && web.url.toString()===surface.homeUrl){
                surface.loaded=true
                surface.render()
            }else if(info.status===WebEngineView.LoadFailedStatus)surface.failed("无法打开本地预览。")
        }
        onTitleChanged: if(surface.loaded && title.startsWith("rv") && !drain.running)drain.start()
        onNavigationRequested:request=>{
            const u=request.url.toString()
            if(u!==surface.homeUrl && u!=="about:blank" && !(u==="revonview://play/frame.html" && !request.isMainFrame))
                request.reject()
        }
        onPermissionRequested:permission=>permission.deny()
        onFileDialogRequested:request=>{request.accepted=true;request.dialogReject()}
        onJavaScriptDialogRequested:request=>{request.accepted=true;request.dialogReject()}
        onContextMenuRequested:request=>request.accepted=true
        onRenderProcessTerminated:(status,code)=>surface.failed("预览进程意外停止，原文仍然保留。")
    }
    Text {
        anchors.centerIn:parent;visible:(surface.stage || !!surface.cardKind) && !surface.ready && !surface.problem
        font.pixelSize:14;color:Theme.textMuted;textFormat:Text.PlainText
        text:surface.recoveryCount?"正在重新加载预览…":"正在准备预览…"
    }
    Rectangle {
        parent:surface.enlarged?big:surface
        anchors.fill:parent
        radius:12;visible:!!surface.problem
        color:"#152335";border.color:"#475d78"
        RowLayout {
            anchors.fill:parent;anchors.margins:14;spacing:10
            Text {
                text:surface.problem;wrapMode:Text.Wrap;textFormat:Text.PlainText
                color:Theme.textSecondary;Layout.fillWidth:true;Layout.minimumWidth:0;font.pixelSize:13
            }
            CardAction {
                visible:!!surface.sourceText;objectName:"copyFailedPreview"
                text:"复制原文";small:true;onClicked:controller.copyText(surface.sourceText)
            }
            CardAction {
                objectName:"retryRenderer";text:"重新加载";primary:true
                onClicked:{surface.recoveryCount=0;surface.restartView()}
            }
        }
    }
}
