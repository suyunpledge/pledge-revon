import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

ApplicationWindow {
    id: window
    objectName: "revonQuickWindow"
    width: 1280; height: 860
    minimumWidth: workbench.browserVisible ? 1080 : 820; minimumHeight: 620
    visible: typeof smokeMode === "undefined" || !smokeMode
    title: controller.isDemo ? "revon · Integrated Workbench Preview" : Qt.application.displayName
    color: Theme.bgBase
    font: uiFont
    readonly property real sideWidth: width < 1000 ? 220 : 252
    readonly property real browserPanelWidth: workbench.browserVisible ? Math.min(workbench.browserWidth, Math.max(300, width - sideWidth - 450)) : 0
    readonly property real mainRight: width - browserPanelWidth
    // Office in the side panel reuses the one OfficePage (one editor per workspace).
    readonly property bool officeInPanel: workbench.browserVisible && workbench.sideTool === "office" && workbench.page !== "office"
    readonly property var setup: workbench.onboarding
    readonly property bool english: setup.language === "en"
    function label(zh, en) { return english ? en : zh }
    function modelTitle(key) {
        const title = controller.routeTitles[key]
        return typeof title === "string" ? title : key
    }
    function modelIcon(key) {
        const managed = controller.routeIcons[key]
        return typeof managed === "string" ? managed : controller.modelIcon(modelTitle(key), "")
    }
    readonly property bool chatVisible: workbench.page === "chat"
    readonly property bool officeReady: officeLoader.item ? officeLoader.item.ready : false
    readonly property bool officeShowing: officeLoader.item ? officeLoader.item.projecting : false
    readonly property bool officeProjecting: officeShowing && !officeLoader.item.inPlace
    onOfficeProjectingChanged: if (!officeProjecting) Qt.callLater(refreshBackdrop)
    readonly property bool conversationOnly: controller.conversationMode === "chat"
    readonly property real columnWidth: Math.min(800, mainRight - sideWidth - 48)
    readonly property real columnX: sideWidth + (mainRight - sideWidth - columnWidth) / 2
    readonly property var editor: editorScroll.editor
    readonly property bool codingVisible: workbench.page === "development"
    property bool agentPaneOpen: true
    property string requestedStack: ""
    function openStack(which) {
        if (controller.busy || workbench.busy || controller.attachmentStatus) return
        requestedStack = which || "single"
        workbench.prepareCode()
        Qt.callLater(showStackSettings)
    }
    function showStackSettings() {
        if (!requestedStack || !workbench.coding.ready || (!chatVisible && !codingVisible)) return
        const mode = requestedStack
        requestedStack = ""
        stackPanel.showFor(mode, false)
    }
    onCodingVisibleChanged: requestedStack=""
    Connections {
        target: workbench
        function onCodingChanged() { if (window.requestedStack) Qt.callLater(window.showStackSettings) }
        function onChanged() { if (window.requestedStack && workbench.error) window.requestedStack="" }
    }
    FullstackSetup {
        id: stackPanel
        material: window.material
        onClosed: {
            if (codingPanel.item && codingPanel.visible) Qt.callLater(codingPanel.item.focusComposer)
            else if (window.chatVisible) Qt.callLater(window.focusWorkComposer)
        }
    }
    readonly property real codingWidth: agentPaneOpen ? Math.min(430, Math.max(300, mainRight * 0.30)) : 0
    signal quickFileRequested()
    onChatVisibleChanged: {
        if (chatVisible) Qt.callLater(focusWorkComposer)
    }
    function focusWorkComposer() {
        if (chatVisible && !aurora.visible && !onboarding.opened && !localToolSetup.opened && !mediaModels.opened && !toolCatalog.opened && !modelEditor.opened && !decisionDialogs.opened) {
            if (!active || !visible || visibility === Window.Minimized) {
                composerFocusPending = true
                return
            }
            composerFocusPending = false
            editor.forceActiveFocus()
            editorScroll.refreshInputMethod()
        }
    }
    property alias followTail: messages.followTail
    property bool composerFocusPending: false
    onActiveChanged: {
        if (active && approvalCard && approvalCard.visible)
            Qt.callLater(focusApproval)
        else if (active && composerFocusPending)
            Qt.callLater(focusWorkComposer)
    }
    function focusApproval() {
        if (active && visible && visibility !== Window.Minimized && approvalCard.visible)
            approvalCard.forceActiveFocus()
    }
    property bool exitConfirmed: false
    onClosing: event => {
        if (writerDesk.visible && !writerDesk.commit()) {event.accepted=false;return}
        if (setup.busy) {
            event.accepted = false
            return
        }
        if (!exitConfirmed && (workbench.hasUnsaved || workbench.busy || workbench.terminalRunning || controller.anyBusy || workbench.mcp.saving || workbench.mediaModels.saving)) {
            event.accepted = false
            exitPopup.open()
            return
        }
        // 桌面宠物是独立的顶层窗口，主窗口关闭时一并退出，免得程序只剩宠物在后台运行。
        if (petLoader.item) Qt.callLater(Qt.quit)
    }
    property string sessionQuery: ""
    property var material: QtObject {
        property var scene: window.contentItem
        property var raw: sceneTexture
        property var blurred: blurTexture
        property bool hardware: gpuEnabled
        property bool solid: controller.solid
        property real strength: controller.material
        property bool reduced: controller.reduceMotion
        property real epoch: window.width + window.height + history.contentY + composer.y + composer.height + options.height + modelMenu.height + modelList.contentY + modelButton.width + effortButton.width
    }

    readonly property var wallpaper: workbench.wallpaper
    readonly property bool hasWallpaper: window.wallpaper.kind !== ""
    readonly property string ambientMode: window.codingVisible ? "code" : (window.conversationOnly ? "chat" : "work")
    onAmbientModeChanged: Qt.callLater(refreshBackdrop)
    // Keep the ambient capture separate from changing page content while including
    // both static and animated wallpapers so GlassSurface refracts actual wallpaper colours.
    Item {
        id: ambient
        visible: !window.officeProjecting
        anchors.fill: parent
        readonly property bool customOpaque: (stillWallpaperLayer.opacity >= 0.99 && stillWallpaper.loaded)
            || (motionWallpaper.active && !!motionWallpaper.item && motionWallpaper.item.ready && motionWallpaper.item.opacity >= 0.99)
        Rectangle { anchors.fill: parent; color: Theme.bgBase }
        ShaderEffect {
            id: auroraShader
            anchors.fill: parent
            visible: gpuEnabled && !ambient.customOpaque
            property vector2d canvasSize: Qt.vector2d(width, height)
            property real modeAccent: window.codingVisible ? 1.0 : 0.0
            fragmentShader: "../shaders/ambient.frag.qsb"
        }
        Rectangle { anchors.fill: parent; visible: !gpuEnabled && !ambient.customOpaque; color: Theme.bgFallback }
        DreamyBackdrop {
            id: dreamyBackdrop
            anchors.fill: parent
            visible: !ambient.customOpaque
            sideInset: window.sideWidth
            mode: window.ambientMode
            onPainted: Qt.callLater(window.refreshBackdrop)
        }
        Item {
            id: stillWallpaperLayer
            anchors.fill: parent
            opacity: stillWallpaper.loaded ? 1.0 : 0.0
            visible: opacity > 0.001
            Behavior on opacity {
                NumberAnimation {
                    duration: controller.reduceMotion ? 0 : 260
                    easing.type: Easing.OutCubic
                    onRunningChanged: if (!running) Qt.callLater(window.refreshBackdrop)
                }
            }
            Image {
                id: stillWallpaper; objectName: "stillWallpaper"
                readonly property bool loaded: status === Image.Ready
                anchors.fill: parent
                source: window.wallpaper.kind === "image" ? window.wallpaper.source : ""
                asynchronous: true; cache: false; autoTransform: true; smooth: true
                fillMode: Image.PreserveAspectCrop; clip: true
                onStatusChanged: {
                    if (status === Image.Error) window.wallpaper.reportFailure(window.wallpaper.currentId)
                    Qt.callLater(window.refreshBackdrop)
                }
            }
            Rectangle {
                anchors.fill: parent; color: "#080c12"
                visible: stillWallpaper.loaded
                opacity: window.wallpaper.dim
                onOpacityChanged: Qt.callLater(window.refreshBackdrop)
            }
            Rectangle {
                anchors { left: parent.left; right: parent.right; top: parent.top }
                height: Math.min(110, parent.height * 0.16)
                visible: stillWallpaper.loaded
                opacity: Math.min(0.68, 0.14 + window.wallpaper.dim * 0.40)
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "#b8060a10" }
                    GradientStop { position: 1.0; color: "#00060a10" }
                }
            }
            Rectangle {
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                height: Math.min(168, parent.height * 0.24)
                visible: stillWallpaper.loaded
                opacity: Math.min(0.75, 0.18 + window.wallpaper.dim * 0.45)
                gradient: Gradient {
                    GradientStop { position: 0.0; color: "#00060a10" }
                    GradientStop { position: 1.0; color: "#cc060a10" }
                }
            }
        }
        Loader {
            id: motionWallpaper
            anchors.fill: parent
            active: window.wallpaper.kind === "gif" || window.wallpaper.kind === "video"
            sourceComponent: MotionWallpaper {
                wallpaper: window.wallpaper
                reducedMotion: controller.reduceMotion
                // Keep playing beside other apps; stop decoding once nobody can see it.
                running: !window.officeProjecting && window.visible && window.visibility !== Window.Minimized
                         && window.visibility !== Window.Hidden && !controller.reduceMotion
                onBackdropReady: Qt.callLater(window.refreshBackdrop)
                onOpacityChanged: if (opacity >= 0.99) Qt.callLater(window.refreshBackdrop)
            }
        }
    }
    // Low-rate refraction sync (~4.5 fps) while animated wallpaper is actively playing so
    // GlassSurface catches shifting motion colors with negligible GPU blur overhead.
    Timer {
        id: motionGlassSync
        interval: 220; repeat: true
        running: !window.officeProjecting && gpuEnabled && !controller.solid && motionWallpaper.active
                 && !!motionWallpaper.item && motionWallpaper.item.running && motionWallpaper.item.ready
        onTriggered: window.refreshBackdrop()
    }
    Rectangle {
        width: window.sideWidth; height: parent.height
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#800a101b" }
            GradientStop { position: 0.48; color: "#620e1828" }
            GradientStop { position: 1.0; color: "#800a101b" }
        }
    }
    Rectangle {
        x: window.sideWidth; width: 1; height: parent.height
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#14ffffff" }
            GradientStop { position: 0.35; color: "#34d6eeff" }
            GradientStop { position: 0.72; color: "#22ffffff" }
            GradientStop { position: 1.0; color: "#0effffff" }
        }
    }
    Connections {
        target: window.wallpaper
        function onChanged() { Qt.callLater(window.refreshBackdrop) }
    }
    Item {
        id: workBackdrop
        anchors.fill: parent
        visible: window.chatVisible
        TranscriptList {
            id: messages
            visible: window.chatVisible
            objectName: "conversationList"
            x: window.columnX; y: 90
            width: window.columnWidth + 17; height: Math.max(0, (errorBanner.visible ? errorBanner.y : composer.y) - y - 12)
            clip: true
            spacing: 26
            topMargin: 18
            footer: Item { width: 1; height: 8 }
            model: controller.messages
            delegate: Item {
                id: message
                required property int index
                required property string roleName
                required property string textContent
                required property string state
                required property string changeKey
                required property var changeInfo
                required property int historyIndex
                required property var toolReceipts
                required property var steps
                required property var todos
                required property bool continuable
                required property var contemplation
                required property var messageAttachments
                required property var reviewInfo
                required property var codeReceipt
                required property string cardTurn
                required property var writerRefs
                required property var roleTransfer
                readonly property var turnFeed: roleName==="assistant" && cardTurn ? controller.cards.feed(controller.sessionId,cardTurn) : null
                readonly property var sections: roleName==="assistant" && state==="complete" && textContent.indexOf("```")!==-1 ?
                    controller.cards.decode(textContent) : ({body:textContent,items:[]})
                readonly property var visualCards: (turnFeed?.rows||[]).concat(sections.items||[])
                readonly property bool cardWaiting: roleTransfer?.state==="pending" || visualCards.some(row=>row.phase==="pending")
                // Qt can render short lists, quotes and emphasis alongside a native role receipt.
                // Keep the original text intact and avoid opening a disposable browser for these.
                readonly property bool receiptText: !!roleTransfer?.state && sections.body.length<=4000
                readonly property bool formatted: roleName === "assistant" && state === "complete" &&
                    typeof messageRenderer !== "undefined" && messageRenderer.browserRequired(
                        receiptText ? sections.body.replace(/^ {0,3}>[ \t]?/gm,"") : sections.body,
                        visualCards.length>0 || receiptText, receiptText)
                width: window.columnWidth
                height: messageBody.height + (roleName === "user" ? 24 : 0)
                    + (messageActions.visible ? messageActions.height + 4 : 0)
                GlassSurface {
                    visible: message.roleName === "user"
                    anchors.right: parent.right
                    width: Math.min(parent.width, Math.max(messageText.contentWidth, message.messageAttachments.length ? 250 : 0) + 32)
                    height: messageBody.height + 24
                    material: window.material
                    radius: 18
                    tint: "#2c2a466a"
                    emphasis: 0.35
                }
                Column {
                    id: messageBody
                    width: parent.width - (message.roleName === "user" ? 32 : 0)
                    x: message.roleName === "user" ? 16 : 0
                    y: message.roleName === "user" ? 12 : 0
                    spacing: 12
                    Row {
                        visible: message.roleName !== "user"
                        spacing: 9
                        Image { width: 22; height: 22; source: brandUrl; smooth: true }
                        Text { text: "revon"; color: "#dfe4eb"; font.weight: Font.DemiBold; font.pixelSize: 13; anchors.verticalCenter: parent.verticalCenter }
                    }
                    Loader {
                        active:message.roleName==="assistant" && !!message.roleTransfer?.state
                        visible:active;width:Math.min(632,parent.width)
                        sourceComponent:RoleTransfer {request:message.roleTransfer||({})}
                    }
                    CardProgress {
                        objectName:"liveExecutionProgress"
                        width:parent.width; steps:message.steps||[]; todos:message.todos||[]
                        visible:message.state==="streaming" && message.roleName==="assistant" && !message.cardWaiting
                    }
                    CardTeam {
                        objectName:"liveAgentCards"
                        width:parent.width; material:window.material; feed:message.turnFeed
                    }
                    TodoList { width: parent.width; items: message.todos || []; running: message.state === "streaming";turn:message.cardTurn }
                    ToolTimeline {
                        width: parent.width
                        steps: message.steps || []
                        running: message.state === "streaming" && !message.cardWaiting
                        visible: workbench.desktopPrefs.showToolCalls && steps.length > 0
                    }
                    // 沉思：回答前的几轮笔记，默认折叠，只占一行。
                    Column {
                        objectName: "contemplationCard"
                        property bool open: false
                        visible: message.roleName !== "user" && !!message.contemplation && !!message.contemplation.label
                        width: parent.width; spacing: 6
                        Row {
                            spacing: 6
                            Glyph { name: parent.parent.open ? "chevron-up" : "chevron-down"; ink: Theme.ember; width: 13; height: 13; anchors.verticalCenter: parent.verticalCenter }
                            Text { text: message.contemplation ? (message.contemplation.label || "") : ""; color: Theme.ember; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
                            HoverHandler { cursorShape: Qt.PointingHandCursor }
                            TapHandler { onTapped: parent.parent.open = !parent.parent.open }
                        }
                        Rectangle {
                            visible: parent.open
                            width: parent.width; height: notesText.implicitHeight + 20; radius: 10
                            color: "#1a2a1f14"; border.color: "#33e89d5a"; border.width: 1
                            TextEdit {
                                id: notesText
                                x: 12; y: 10; width: parent.width - 24
                                text: message.contemplation ? (message.contemplation.notes || "") : ""
                                textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap
                                readOnly: true; selectByMouse: true
                                color: Theme.textSecondary; font.pixelSize: 12
                            }
                        }
                    }
                    TextEdit {
                        id: messageText
                        objectName: "messageBodyText"
                        visible: text.length > 0 && (!richBlock.showing || !!richBlock.item?.problem)
                        width: parent.width
                        height: Math.max(20, contentHeight)
                        // Keep hidden drafts out of the text layout. Render on return or
                        // completion so switching back to a finished reply is immediate.
                        Binding on text {
                            when: messages.presented || message.state !== "streaming"
                            value: message.sections.body
                            restoreMode: Binding.RestoreNone
                        }
                        color: Theme.textBody
                        font.pixelSize: 15
                        textFormat: message.roleName === "user" || message.formatted || message.textContent.indexOf("![")!==-1 ? TextEdit.PlainText : TextEdit.MarkdownText
                        horizontalAlignment: message.roleName === "user" ? TextEdit.AlignRight : TextEdit.AlignLeft
                        wrapMode: TextEdit.Wrap
                        readOnly: true
                        selectByMouse: true
                        selectionColor: "#526477"
                        selectedTextColor: "white"
                        onLinkActivated: link => controller.openLink(link)
                        readonly property bool polishable: message.roleName !== "user" && message.state !== "streaming" && !message.formatted
                        function polishTypography() {
                            if (polishable && typeof controller !== "undefined") controller.formatMessage(textDocument)
                        }
                        onTextChanged: if (polishable) Qt.callLater(polishTypography)
                        onPolishableChanged: if (polishable) Qt.callLater(polishTypography)
                        Component.onCompleted: if (polishable) Qt.callLater(polishTypography)
                    }
                    Loader {
                        id: richBlock
                        objectName: "richMessageLoader"
                        property bool detached: false
                        readonly property bool nearView: message.formatted && messages.presented &&
                            message.y + message.height >= messages.contentY - 90 &&
                            message.y <= messages.contentY + messages.height + 90
                        readonly property bool showing: active && !!item && (!!item.ready || !!item.problem)
                        // Debounce viewport churn. Loader creation itself must not drive its active binding.
                        active: false
                        function schedule(){
                            settle.interval = nearView ? 65 : 320
                            settle.restart()
                        }
                        onNearViewChanged: schedule()
                        onDetachedChanged: schedule()
                        Component.onCompleted: schedule()
                        Timer {
                            id: settle
                            onTriggered: {
                                if(richBlock.nearView && messages.moving){richBlock.schedule();return}
                                richBlock.active=richBlock.nearView || richBlock.detached
                            }
                        }
                        width:parent.width
                        height:showing ? item.docHeight : 1
                        opacity: showing ? 1 : 0
                        visible:active
                        clip:true
                        sourceComponent:RichSurface {
                            material:window.material
                            onEnlargedChanged:richBlock.detached=enlarged
                            sourceText:message.sections.body
                            identity:controller.sessionId + ":" + message.index
                            onScrollRequest:delta=>{
                                if (!messages.presented || messages.moving) return
                                const minY=messages.originY-messages.topMargin
                                const maxY=Math.max(minY,messages.originY+messages.contentHeight-messages.height+messages.bottomMargin)
                                messages.followTail=false
                                messages.contentY=Math.min(maxY,Math.max(minY,messages.contentY+delta))
                                messages.followTail=messages.contentY>=maxY-1
                            }
                            onFileRequest:{ richPanel.open(); richPanel.browse() }
                        }
                    }
                    Flow {
                        width: parent.width
                        layoutDirection: Qt.RightToLeft
                        spacing: 6
                        visible: message.roleName === "user" && message.messageAttachments.length > 0
                        Repeater {
                            model: message.messageAttachments
                            ConversationAttachment {
                                required property var modelData
                                attachment: modelData
                                onActivate: {
                                    if (attachment.previewUrl) richPanel.loadFile(attachment.previewUrl)
                                    else controller.openImageAttachment(attachment.ref)
                                }
                            }
                        }
                    }
                    Repeater {
                        // Updating one checkbox must not recreate sibling charts and applications.
                        model:message.visualCards.length
                        ConversationCard {
                            required property int index
                            card:message.visualCards[index]||({})
                            inView: messages.presented && message.y+messageBody.y+y+height>=messages.contentY-120 &&
                                message.y+messageBody.y+y<=messages.contentY+messages.height+120
                            width:Math.min(messageBody.width, kind==="chart" || kind==="artifact" || kind==="diff"?800:kind==="calculator"?620:674)
                            material:window.material;feed:message.turnFeed
                            visible:!!kind && !(kind==="agent" && (message.turnFeed?.team||[]).length>0)
                            onRevealRequested:row=>{
                                if(!row || !messages.presented || messages.moving)return
                                const top=row.mapToItem(messages,0,0).y
                                const bottom=top+row.height
                                if(top<12)scrollRequested(top-16)
                                else if(bottom>messages.height-12)scrollRequested(bottom-messages.height+16)
                            }
                            onPreviewRequested:url=>{
                                if(url.toString())richPanel.loadFile(url)
                                else {richPanel.open();richPanel.browse()}
                            }
                            onScrollRequested:delta=>{
                                if (!messages.presented || messages.moving) return
                                const low=messages.originY-messages.topMargin
                                const high=Math.max(low,messages.originY+messages.contentHeight-messages.height+messages.bottomMargin)
                                messages.followTail=false
                                messages.contentY=Math.min(high,Math.max(low,messages.contentY+delta))
                                messages.followTail=messages.contentY>=high-1
                            }
                        }
                    }
                    Text {
                        visible:!!message.turnFeed?.error
                        text:message.turnFeed?.error||"";textFormat:Text.PlainText
                        width:parent.width;wrapMode:Text.Wrap;color:Theme.warning;font.pixelSize:12
                    }
                    Loader {
                        id:writerSourcesLoader
                        width:messageBody.width
                        property var sources: {
                            if(!controller.writer.enabled || message.roleName!=="assistant")return []
                            const rows=(message.writerRefs||[]).slice()
                            for(const receipt of message.toolReceipts||[]){
                                for(const hit of receipt.loreSources||[]){
                                    if(!rows.some(x=>x.name===hit.name&&x.index===hit.index&&x.text===hit.text))rows.push(hit)
                                }
                            }
                            return rows
                        }
                        visible:active
                        active:sources.length>0
                        sourceComponent:WriterSources {refs:writerSourcesLoader.sources}
                    }
                    WorkCodeReceipt {
                        id: delegatedCard
                        objectName:"workCodeReceipt"
                        onExpandedChanged: {
                            if (expanded) {
                                messages.followTail=false
                                Qt.callLater(function(){
                                    if (!delegatedCard.visible) return
                                    const top=delegatedCard.mapToItem(messages.contentItem,0,0).y
                                    messages.contentY=Math.max(messages.originY-12,Math.min(top-12,messages.originY+messages.contentHeight-messages.height))
                                })
                            } else if (message.index===messages.count-1) {
                                messages.followTail=true
                                Qt.callLater(messages.followLatest)
                            }
                        }
                        visible:!!message.codeReceipt?.objective
                        width:parent.width; material:window.material; entry:message.codeReceipt || ({})
                    }
                    Repeater {
                        model: controller.classroom.enabled && message.roleName === "assistant"
                            ? (message.toolReceipts || []).filter(r => !!r.lessonId) : []
                        GlassButton {
                            required property var modelData
                            objectName: "tutorLessonLink"
                            material: window.material; glyph: "book-open-check"; illustrated: true
                            text: "进入课堂 · " + modelData.lessonTitle
                            maximumTextWidth: Math.max(95, messageBody.width - 55)
                            selected: true
                            onClicked: tutorRoom.openClassroom(modelData.lessonId)
                        }
                    }
                    ToolReceipts {
                        width: parent.width
                        showDetails: workbench.desktopPrefs.showToolCalls
                        visible: receipts.length > 0 && (showDetails || hasAttachments)
                        material: window.material
                        receipts: message.toolReceipts || []
                    }
                    ChangeCard {
                        objectName: "replyChangeCard"
                        width: parent.width
                        visible: message.changeKey !== "" && message.changeInfo.count > 0 && message.state !== "streaming"
                        height: visible ? implicitHeight : 0
                        material: window.material
                        info: message.changeInfo || ({files: [], count: 0, added: 0, removed: 0})
                        onReviewRequested: controller.changeReview.open(message.changeKey)
                        onRevertRequested: { controller.changeReview.open(message.changeKey); changeReview.confirmUndo = true }
                    }
                    // Reply actions are real buttons: keyboard-reachable, 30px targets,
                    // the same quiet style as edit/withdraw on the user's own messages.
                    Row {
                        visible: message.roleName !== "user" && message.state !== "streaming"
                        spacing: 4
                        x: -10  // align button labels with the reply text edge
                        GlassButton {
                            objectName: "reviewToCode"
                            visible: !!message.reviewInfo?.turn && controller.templates.activeId === "reviewer" && !window.conversationOnly
                            enabled: !controller.busy && !workbench.busy && !message.reviewInfo?.sent && !controller.attachmentStatus
                            material:window.material; quiet:true; implicitHeight:30; glyph:"shield"
                            text: message.reviewInfo?.sent ? "已交给 Code" : "转交 Code · 需批准"
                            tip: "先核对这份报告和接收模型，批准后才会提交"
                            onClicked:controller.sendReviewToCode(message.historyIndex)
                        }
                        GlassButton {
                            objectName:"writerLoreReview"
                            visible:controller.writer.enabled && !!controller.writer.library.pendingId &&
                                    (message.toolReceipts||[]).some(t=>t.loreId===controller.writer.library.pendingId)
                            material:window.material;selected:true;implicitHeight:32;glyph:"book-open"
                            text:"核对设定";onClicked:writerDesk.openLibrary(true)
                        }
                        GlassButton {
                            objectName: "writerReviewLink"
                            visible: controller.writer.enabled && !!controller.writer.pendingId &&
                                     (message.toolReceipts||[]).some(t=>t.writerId===controller.writer.pendingId)
                            material:window.material; selected:true; implicitHeight:32; glyph:"book-open-check"
                            text:"核对修订";onClicked:writerDesk.openDesk()
                        }
                        GlassButton {
                            objectName:"writerCollect"
                            visible:controller.writer.enabled && !controller.writer.pendingId && !!message.textContent && message.state==="complete"
                            enabled:!controller.busy; material:window.material;quiet:true;implicitHeight:30
                            text:"收入写作台";glyph:"pencil";tip:"预览加入正文的效果，确认后才会写入"
                            onClicked:{if(controller.writer.collect(message.textContent))writerDesk.openDesk();else writerDesk.openDesk(true)}
                        }
                        GlassButton {
                            objectName: "copyReply"
                            material: window.material; quiet: true; implicitHeight: 30
                            glyph: "copy"; text: "复制"
                            onClicked: controller.copyText(message.textContent)
                        }
                        Row {
                            visible: message.state === "stopped" || message.state === "error"
                            spacing: 5; leftPadding: 6; rightPadding: 6
                            anchors.verticalCenter: parent.verticalCenter
                            Glyph { name: "triangle-alert"; ink: Theme.warning; width: 13; height: 13; anchors.verticalCenter: parent.verticalCenter }
                            Text { text: message.state === "stopped" ? "已停止" : "回复未完成"; color: Theme.warningText; font.pixelSize: Theme.captionSize; anchors.verticalCenter: parent.verticalCenter }
                        }
                        GlassButton {
                            objectName: "retryReply"
                            visible: message.state === "error" && message.index === messages.count - 1 && controller.canRetry
                            material: window.material; implicitHeight: 30
                            glyph: "refresh-cw"; text: "重试"; selected: true
                            onClicked: controller.retry()
                        }
                        GlassButton {
                            objectName: "continueWork"
                            visible: message.continuable && !controller.busy
                            material: window.material; quiet: true; implicitHeight: 30
                            glyph: "play"; text: "继续"
                            onClicked: controller.continueWork()
                        }
                    }
                }
                Row {
                    id: messageActions
                    visible: message.roleName === "user" && message.historyIndex >= 0
                    enabled: !controller.busy
                    anchors.right: parent.right
                    y: messageBody.height + 28
                    spacing: 3
                    GlassButton {
                        objectName: "editSentMessage"
                        material: window.material; quiet: true; text: "编辑"; glyph: "square-pen"
                        implicitHeight: 30
                        onClicked: reviseMessage.begin(message.historyIndex, message.textContent, false)
                    }
                    GlassButton {
                        objectName: "withdrawSentMessage"
                        material: window.material; quiet: true; text: "撤回"; glyph: "undo-2"
                        implicitHeight: 30
                        onClicked: reviseMessage.begin(message.historyIndex, message.textContent, true)
                    }
                }
            }
        }
        Rectangle {
            visible: !window.hasWallpaper
            x: window.sideWidth + 1; y: 0
            width: window.mainRight - window.sideWidth - 1; height: 74
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#48090d14" }
                GradientStop { position: 1.0; color: "#00090d14" }
            }
        }
        Flickable {
            id: welcome
            objectName: "welcome"
            readonly property bool compactRoles: !window.conversationOnly && window.height < 700
            visible: window.chatVisible && messages.count === 0
            readonly property real bottomEdge: (errorBanner.visible ? errorBanner.y : composer.y) - 18
            x: window.columnX + 16
            y: Math.max(96, Math.min(window.height * 0.24, bottomEdge - welcomeContent.height - 10))
            width: window.columnWidth - 32
            height: Math.max(0, Math.min(welcomeContent.height, bottomEdge - y))
            contentWidth: width
            contentHeight: welcomeContent.height
            clip: contentHeight > height
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: AppScrollBar {}
            Column {
                id: welcomeContent
                width: welcome.width - welcome.ScrollBar.vertical.implicitWidth
                spacing: welcome.compactRoles ? 8 : 14
                AuroraIntro {
                    objectName: "welcomeIllustration"
                    width: parent.width
                    compact: width < 425 || window.height < 760
                    showArt: width >= 315 && window.height >= 555
                    headline: Theme.displaySize
                    readonly property bool chatOffice: window.conversationOnly && controller.templates.activeId==="office"
                    title: controller.writer.enabled ? "今天想写什么？" : controller.classroom.enabled ? "今天想学什么？" : chatOffice ? "今天要做什么文档？" : window.conversationOnly ? "今天想聊些什么？" : "今天想完成什么？"
                    detail: controller.writer.enabled ? "在写作台的设定库整理人物、地点和伏笔。写作时会按需参考，引用片段可以展开核对。" : controller.classroom.enabled ? "可以在 AI 课堂练题，也可以跟狐娘私教一步步学。" : chatOffice ? "贴上数据、纪要或提纲，告诉我你想要的文件格式。" : window.conversationOnly ? "学习、写作和办公都可以在这里完成。需要其他能力时，我会先询问是否转到 Work。" : "描述目标，或添加文件开始。"
                    illustration: window.conversationOnly ? "aurora" : "explore"
                }
                RowLayout {
                    width: parent.width
                    Text { text: "选择角色"; color: Theme.textSecondary; font.pixelSize: Theme.labelSize; font.weight: Font.DemiBold }
                    Item { Layout.fillWidth: true }
                    GlassButton {
                        material: window.material; glyph: "sliders-horizontal"; illustrated: true; text: window.conversationOnly ? "角色详情" : "管理"; quiet: true
                        Layout.preferredHeight: 30
                        tip: window.conversationOnly ? "查看 Chat 角色和能力" : "复制并自定义角色"; onClicked: rolePicker.open()
                    }
                }
                GridLayout {
                    id: roles
                    objectName: "templatePicker"
                    width: parent.width; columnSpacing: 8; rowSpacing: welcome.compactRoles ? 6 : 8
                    readonly property int roleHeight: welcome.compactRoles ? 34 : 38
                    columns: window.conversationOnly ? (width >= 600 ? 4 : width >= 294 ? 2 : 1)
                                                     : Math.max(1, Math.min(4, Math.floor((width + columnSpacing) / 160)))
                    readonly property real cell: (width - (columns - 1) * columnSpacing) / columns
                    GlassButton {
                        objectName: "templateChip_general"
                        material: window.material; glyph: "bot"; illustrated: true; text: window.conversationOnly ? "通用助手" : "通用"
                        Layout.fillWidth: true; Layout.preferredWidth: Math.floor(roles.cell); Layout.preferredHeight: roles.roleHeight
                        embedded: true; leftAligned: true
                        selected: controller.templates.activeId === ""; enabled: !controller.busy
                        onClicked: controller.templates.select("")
                    }
                    Repeater {
                        model: controller.templates.rows
                        GlassButton {
                            required property var modelData
                            objectName: "templateChip_" + modelData.id
                            material: window.material; glyph: modelData.icon; illustrated: true; text: modelData.name
                            Layout.fillWidth: true; Layout.preferredWidth: Math.floor(roles.cell); Layout.preferredHeight: roles.roleHeight
                            embedded: true; leftAligned: true; maximumTextWidth: roles.cell - 50
                            selected: modelData.active; enabled: !controller.busy
                            tip: modelData.name + "  " + modelData.description
                            onClicked: controller.templates.select(modelData.id)
                        }
                    }
                }
                Text {
                    text: controller.templates.activeDescription; color: Theme.textSecondary; font.pixelSize: Theme.itemSize
                    visible: text.length > 0
                    wrapMode: Text.Wrap; width: parent.width
                }
                GridLayout {
                    id: starters
                    objectName: "templateStarters"
                    visible: controller.templates.activeStarters.length > 0
                    width: parent.width; columnSpacing: 8; rowSpacing: 5
                    columns: width >= 540 ? 2 : 1
                    readonly property real cell: (width - (columns - 1) * columnSpacing) / columns
                    Repeater {
                        model: controller.templates.activeStarters
                        GlassButton {
                            required property string modelData
                            material: window.material; glyph: "sparkles"; illustrated: true; text: modelData
                            Layout.fillWidth: true; Layout.preferredWidth: Math.floor(starters.cell); Layout.preferredHeight: 32
                            quiet: true; embedded: true; leftAligned: true
                            glyphInk: Theme.activeIcon; maximumTextWidth: starters.cell - 50
                            tip: modelData; onClicked: controller.templates.useStarter(modelData)
                        }
                    }
                }
            }
        }
    }
    ShaderEffectSource {
        id: sceneTexture
        sourceItem: ambient
        textureSize: Qt.size(Math.ceil(window.width / 2), Math.ceil(window.height / 2))
        live: false; hideSource: false; visible: false
        smooth: true
    }
    ShaderEffect {
        id: horizontalBlur
        width: Math.ceil(window.width / 2); height: Math.ceil(window.height / 2)
        visible: false
        property var sourceTexture: sceneTexture
        property vector2d direction: Qt.vector2d(4.2 / window.width, 0)
        fragmentShader: "../shaders/blur.frag.qsb"
    }
    ShaderEffectSource { id: horizontalTexture; sourceItem: horizontalBlur; live: false; visible: false; hideSource: true }
    ShaderEffect {
        id: verticalBlur
        width: horizontalBlur.width; height: horizontalBlur.height
        visible: false
        property var sourceTexture: horizontalTexture
        property vector2d direction: Qt.vector2d(0, 4.2 / window.height)
        fragmentShader: "../shaders/blur.frag.qsb"
    }
    ShaderEffectSource { id: blurTexture; sourceItem: verticalBlur; live: false; visible: false; hideSource: true }
    function refreshBackdrop() {
        if (!gpuEnabled || controller.solid || window.officeProjecting) return
        sceneTexture.scheduleUpdate()
        horizontalTexture.scheduleUpdate()
        blurTexture.scheduleUpdate()
    }
    onWidthChanged: Qt.callLater(refreshBackdrop)
    onHeightChanged: Qt.callLater(refreshBackdrop)
    Connections { target: controller; function onChanged() {
        if (window.material.solid !== window.lastSolid) {
            window.lastSolid = window.material.solid
            Qt.callLater(window.refreshBackdrop)
        }
    } }
    property bool lastSolid: false

    Row {
        visible: !window.codingVisible; x: 20; y: 24; spacing: 10
        Image { width: 28; height: 28; source: brandUrl; smooth: true; mipmap: true }
        Text { text: "revon"; color: Theme.textPrimary; font.pixelSize: 21; font.weight: Font.DemiBold; font.letterSpacing: -0.45; anchors.verticalCenter: parent.verticalCenter }
    }
    GlassButton {
        visible: !window.codingVisible && !workbench.navigationOpen
        material: window.material; x: 16; y: 184; width: window.sideWidth - 32; height: 42
        glyph: "square-pen"; illustrated: true; text: window.label("新建对话", "New chat"); brand: true; enabled: !controller.changeReview.busy
        onClicked: { workbench.navigate("chat"); controller.newSession() }
    }
    TextField {
        id: search
        visible: !window.codingVisible && !workbench.navigationOpen
        x: 16; y: 238; width: window.sideWidth - 32; height: 36
        placeholderText: window.label("搜索对话", "Search chats"); placeholderTextColor: Theme.textMuted
        color: Theme.textPrimary; font.pixelSize: Theme.labelSize; leftPadding: 36; rightPadding: 12
        onTextChanged: window.sessionQuery = text.toLowerCase()
        background: GlassSurface { material: window.material; radius: 12; emphasis: search.activeFocus ? 0.65 : 0; tint: "#1c223042" }
        Glyph { x: 12; anchors.verticalCenter: parent.verticalCenter; name: "search"; illustrated: true; emphasized: search.activeFocus; width: 16; height: 16 }
    }
    Text { id: recentHeading; visible: !window.codingVisible && !workbench.navigationOpen; x: 20; y: sidebarFooter.compact ? 284 : 296; text: window.label("最近对话", "Recent chats"); color: Theme.textMuted; font.pixelSize: Theme.captionSize; font.weight: Font.DemiBold }
    AppListView {
        id: history
        visible: !window.codingVisible && !workbench.navigationOpen
        objectName: "sessionList"
        x: 12; y: recentHeading.y + 28; width: window.sideWidth - 24
        height: Math.max(0, sidebarFooter.y - y - sidebarFooter.gap)
        clip: true; spacing: 8
        model: controller.sessions
        delegate: AbstractButton {
            id: session
            required property string sessionId
            required property string title
            required property string subtitle
            readonly property bool current: controller.sessionId === sessionId
            readonly property bool generating: subtitle === "生成中…" || subtitle === "等待作答" || subtitle === "等待确认角色"
            readonly property bool matches: window.sessionQuery.length === 0 || title.toLowerCase().includes(window.sessionQuery)
            width: history.rowWidth; height: matches ? 64 : 0; visible: matches
            enabled: !controller.changeReview.busy; hoverEnabled: true
            leftPadding: 14; rightPadding: 14; topPadding: 12; bottomPadding: 12
            focusPolicy: Qt.StrongFocus
            Accessible.name: title
            Accessible.role: Accessible.ListItem
            background: GlassSurface {
                material: window.material; radius: 16
                visible: session.current || session.hovered || session.visualFocus
                emphasis: session.current ? 1 : 0.25
                hoverAmount: session.hovered ? 1 : 0
                pointer: sessionHover.point.position
                Rectangle {
                    objectName: "sessionRail"
                    visible: session.current
                    x: 4; width: 3; height: 22; radius: 1.5
                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.indicator
                }
                Rectangle {
                    visible: session.visualFocus
                    anchors.fill: parent; anchors.margins: -2; radius: 18
                    color: "transparent"; border.color: Theme.focusRing; border.width: Theme.focusRingWidth
                }
            }
            HoverHandler { id: sessionHover; cursorShape: Qt.PointingHandCursor }
            contentItem: Column {
                spacing: 6
                Text { text: session.title; width: parent.width; elide: Text.ElideRight; color: session.current ? Theme.textPrimary : Theme.textSecondary; font.pixelSize: 13; font.weight: session.current ? Font.Medium : Font.Normal }
                Row {
                    spacing: 6
                    Rectangle {
                        objectName: "generatingDot"
                        visible: session.generating
                        width: 7; height: 7; radius: 3.5; anchors.verticalCenter: parent.verticalCenter
                        color: Theme.auroraTeal
                        SequentialAnimation on opacity {
                            running: session.generating && !controller.reduceMotion; loops: Animation.Infinite
                            NumberAnimation { from: 1; to: 0.35; duration: 700 }
                            NumberAnimation { from: 0.35; to: 1; duration: 700 }
                        }
                    }
                    Text { text: session.subtitle; color: session.generating ? Theme.auroraTeal : Theme.textMuted; font.pixelSize: Theme.captionSize }
                }
            }
            onClicked: { workbench.navigate("chat"); controller.selectSession(sessionId) }
            Keys.onReturnPressed: clicked()
        }
    }
    Column {
        id: sidebarFooter
        readonly property bool compact: window.height < 710
        readonly property int gap: compact ? 8 : 16
        visible: !window.codingVisible; x: 16; width: window.sideWidth - 32
        anchors.bottom: parent.bottom; anchors.bottomMargin: compact ? 12 : 20
        spacing: compact ? 4 : 8
        GlassButton {
            objectName: "auroraEntry"
            material: window.material; width: parent.width; leftAligned: true; quiet: true
            glyph: "aurora"; illustrated: true
            text: window.label("极光域", "Aurora")
            tip: window.label("探索参与 Revon 开发的模型", "Meet the models behind Revon")
            onClicked: aurora.open()
        }
        GlassButton {
            id: permissionButton
            objectName: "permissionButton"; material: window.material; width: parent.width
            illustrated: true; glyph: workbench.permission; text: workbench.permissionLabel
            leftAligned: true; tip: "切换执行权限"; selected: permissionPopup.opened
            enabled: !controller.busy && !workbench.busy && workbench.approvals.length === 0
            onClicked: permissionPopup.open()
            Glyph {
                anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter
                name: permissionPopup.opened ? "chevron-down" : "chevron-up"; width: 15; height: width
            }
        }
        GlassButton { material: window.material; width: parent.width; illustrated: true; glyph: "network"; text: "Agent 协作设置"; quiet: true; leftAligned: true; onClicked: workbench.navigate("agents") }
        GlassButton { material: window.material; objectName: "connectionSettingsEntry"; width: parent.width; illustrated: true; glyph: "settings-2"; text: window.label("桌面设置", "Desktop settings"); quiet: true; leftAligned: true; onClicked: settings.open() }
    }
    Text {
        objectName: "pageTitle"
        visible: !window.codingVisible
        x: window.sideWidth + 28; y: 38 - height / 2; width: Math.max(0, window.mainRight - x - (foxEntry.visible ? 552 : writerEntry.visible ? writerEntry.parent.width+35 : tutorEntry.visible ? 390 : 330))
        text: window.chatVisible ? controller.title : workbench.pageTitle; elide: Text.ElideRight
        color: Theme.textPrimary; font.pixelSize: 15; font.weight: Font.DemiBold
    }
    Rectangle { visible: window.chatVisible; x: window.sideWidth; y: 75; width: window.mainRight - x; height: 1; color: Theme.divider; opacity: messages.contentY > -messages.topMargin + 4 ? 1 : 0 }
    Row {
        visible: !window.codingVisible; x: window.mainRight - width - 20; y: 20; spacing: 8
        GlassButton { objectName: "quickSetupToolbar"; visible: workbench.page === "config"; material: window.material; glyph: "plug"; illustrated: true; text: window.label("一键配置", "Quick setup"); onClicked: onboarding.showSetup() }
        GlassButton { objectName: "manageModelsToolbar"; visible: workbench.page === "config"; material: window.material; glyph: "settings-2"; illustrated: true; text: "管理模型"; onClicked: window.openModelEditor("") }
        GlassButton { objectName: "mediaModelsToolbar"; visible: workbench.page === "config"; material: window.material; glyph: "image"; illustrated: true; text: window.label("图片与视频", "Image and video"); onClicked: mediaModels.showSettings() }
        GlassButton { visible: workbench.page === "config" && setup.developer; material: window.material; glyph: "box"; illustrated: true; text: "模型厂商"; onClicked: workbench.showProviderCatalog("") }
        GlassButton { visible: workbench.page === "connector_accounts"; material: window.material; glyph: "chevron-left"; text: "MCP 接口"; onClicked: workbench.navigate("connectors") }
        GlassButton { visible: workbench.page === "tools"; material: window.material; glyph: "book-open-check"; illustrated: true; text: window.label("技能", "Skills"); onClicked: skillsDialog.open() }
        GlassButton { visible: workbench.page === "tools"; material: window.material; glyph: "blocks"; illustrated: true; text: "Work 工具"; onClicked: toolCatalog.open() }
        GlassButton {
            objectName:"writerLibraryEntry"
            visible:window.chatVisible && controller.writer.enabled
            material:window.material;glyph:"book-open";illustrated:true
            text:controller.writer.library.pendingId?"设定库 · 待审":"设定库"
            tip:"管理当前作品的设定、检索相关片段或提炼剧情"
            onClicked:writerDesk.openLibrary(!!controller.writer.library.pendingId)
        }
        GlassButton {
            id:writerEntry
            objectName:"writerDeskEntry"
            visible:window.chatVisible && controller.writer.enabled
            material:window.material;glyph:"pencil";illustrated:true;selected:true
            text:controller.writer.pendingId?"写作台 · 待审":"写作台"
            tip:"当前会话的稿件、设定库、大纲、校对和版本"
            onClicked:writerDesk.openDesk()
        }
        GlassButton {
            id: foxEntry
            objectName: "auroraCoachEntry"
            visible: tutorEntry.visible && window.mainRight - window.sideWidth >= 575
            material: window.material; text: "狐娘私教"; leftPadding: 12; rightPadding: 10; topPadding: 3; bottomPadding: 3
            implicitWidth: 118
            tip: "请 Aurora 一对一讲解、追问或点评复述"
            contentItem: Row {
                spacing: 5
                FoxMentor { height: 30; width: 27; frame: 2; animated: false; anchors.verticalCenter: parent.verticalCenter }
                Text { text: foxEntry.text; color: Theme.textPrimary; font.pixelSize: 13; anchors.verticalCenter: parent.verticalCenter }
            }
            onClicked: tutorRoom.openCoach()
        }
        GlassButton {
            id: tutorEntry
            objectName: "tutorClassroomEntry"
            visible: window.chatVisible && controller.classroom.enabled
            material: window.material; glyph: "book-open-check"; illustrated: true
            text: "AI 课堂"; selected: true; tip: "新建互动课、继续学习或复习错题"
            onClicked: tutorRoom.openClassroom("")
        }
        GlassButton {
            objectName: "conversationPreview"
            visible:window.chatVisible && typeof messageRenderer !== "undefined"
            material:window.material;glyph:"panels-top-left";illustrated:true;quiet:true
            text:window.mainRight-window.sideWidth>(tutorEntry.visible||writerEntry.visible?830:720) ? "交互预览" : ""
            tip:"交互预览 · 组件示例与本地文件";Accessible.name:"交互预览"
            onClicked:richPanel.open()
        }
        GlassButton { visible: window.chatVisible; material: window.material; glyph: "pencil"; illustrated: true; quiet: true; tip: "重命名对话"; onClicked: { renameField.text = controller.title; renamePopup.open() } }
        GlassButton {
            objectName: "filesToggle"; material: window.material
            illustrated: workbench.page !== "files"
            glyph: workbench.page === "files" ? "chevron-left" : "folder-open"
            text: workbench.page === "files" ? "收起文件" : "展开文件"
            quiet: workbench.page !== "files"; onClicked: workbench.toggleFiles()
        }
    }
    GlassButton {
        material: window.material; text: "回到最新"; glyph: "arrow-down"
        anchors.horizontalCenter: composer.horizontalCenter; y: composer.y - 48
        visible: window.chatVisible && !window.followTail && messages.count > 0
        onClicked: { window.followTail = true; messages.positionViewAtEnd() }
    }
    Item {
        id: composer
        visible: window.chatVisible
        objectName: "composer"
        x: window.columnX; width: window.columnWidth
        y: window.height - height - 42 - chatUsage.height
        height: composerColumn.height + 32
        GlassSurface {
            id: composerGlass
            anchors.fill: parent; material: window.material; radius: 24
            emphasis: editor.activeFocus ? 0.55 : 0.12
            hoverAmount: composerHover.hovered ? 1 : 0
            pointer: composerHover.point.position
            tint: "#1e203044"
        }
        HoverHandler { id: composerHover }
        DropArea {
            id: pngDrop
            objectName: "workPngDrop"
            anchors.fill: parent
            z: 9
            enabled: !controller.busy && !controller.attachmentStatus
            function isFile(url) { return /^file:/i.test(String(url)) }
            onEntered: drag => { drag.accepted = drag.hasUrls && drag.urls.every(isFile) }
            onDropped: drop => {
                const files = drop.urls.filter(isFile)
                if (!files.length) return
                controller.addAttachmentUrls(files)
                drop.accept(Qt.CopyAction)
            }
            Rectangle {
                anchors.fill: parent
                visible: pngDrop.containsDrag
                radius: 16
                color: Theme.overlayCard
                border.color: Theme.accent
                Row {
                    anchors.centerIn: parent
                    spacing: 10
                    AuroraArt {
                        scene: "folder"
                        width: 62; height: 54
                        visible: pngDrop.containsDrag && pngDrop.height >= 78
                        ground: Theme.overlayCard
                    }
                    Text { anchors.verticalCenter: parent.verticalCenter; text: "松开以添加图片或文件"; color: Theme.textPrimary }
                }
            }
        }
        MouseArea { anchors.fill: parent; onClicked: editor.forceActiveFocus(); cursorShape: Qt.IBeamCursor }
        Column {
            id: composerColumn
            x: 16; y: 16; width: parent.width - 32; spacing: 12
            RowLayout {
                width:parent.width; spacing:6
                visible: !window.conversationOnly && (controller.templates.activeId === "fullstack" || controller.templates.activeId === "reviewer")
                onVisibleChanged: if (visible && window.chatVisible) workbench.prepareCode()
                readonly property bool reviewing: controller.templates.activeId === "reviewer"
                readonly property bool split: workbench.coding.fullstack?.mode === "split"
                Glyph { name:parent.reviewing?"shield":"code-xml"; ink:parent.reviewing?"#eab87d":"#8cc6ff"; Layout.preferredWidth:17; Layout.preferredHeight:17 }
                Text {
                    Layout.fillWidth:true; elide:Text.ElideRight; font.pixelSize:12; color:Theme.textSecondary
                    text: window.requestedStack?"正在读取 Code 配置…": parent.reviewing?
                        (parent.width>460?"只读审查   ·   批准后才交给 Code":"只读审查") :
                        (parent.width>515?"Work 对话   ·   按需拆解并交给后台 Code":"后台 Code")
                }
                GlassButton {
                    objectName:"workFullstackSingle"; material:window.material; embedded:true
                    enabled:!workbench.busy && !controller.busy && !controller.attachmentStatus && !window.requestedStack
                    glyph:"code-xml"; text:parent.reviewing?"接收模型":"全栈"; selected:!parent.reviewing && !parent.split
                    tip:"配置后台 Code 执行模型。保留当前对话和草稿。"
                    onClicked:window.openStack(parent.reviewing && parent.split ? "split" : "single")
                }
                GlassButton {
                    objectName:"workFullstackSplit"; material:window.material; embedded:true
                    visible: !parent.reviewing
                    enabled:!workbench.busy && !controller.busy && !controller.attachmentStatus && !window.requestedStack
                    glyph:"git-branch"; text:"前后端并行"; glyphInk:"#8cdacf"; selected:parent.split
                    tip:"分别选择后台 Code 使用的前端与后端模型"
                    onClicked:window.openStack("split")
                }
                GlassButton {
                    objectName:"workCodeSkills"; material:window.material; embedded:true; glyph:"book-open-check"
                    visible:parent.width>450; tip:"Work 与 Code 共用当前项目技能"; onClicked:skillsDialog.open()
                }
            }
            RowLayout {
                width: parent.width
                visible: !!controller.attachmentStatus
                spacing: 8
                BusyIndicator { Layout.preferredWidth: 20; Layout.preferredHeight: 20; running: parent.visible }
                Text {
                    Layout.fillWidth: true
                    textFormat: Text.PlainText
                    text: controller.attachmentStatus
                    elide: Text.ElideMiddle
                    color: Theme.textMuted
                    font.pixelSize: 12
                }
                ToolButton {
                    text: "取消"
                    Accessible.name: "取消文件解析"
                    onClicked: controller.cancelAttachmentLoad()
                }
            }
            ScrollView {
                id: attachmentScroll
                width: parent.width
                height: Math.min(116, attachmentFlow.implicitHeight)
                contentWidth: width
                visible: controller.attachments.length > 0
                clip: true
                Flow {
                    id: attachmentFlow
                    width: attachmentScroll.availableWidth; spacing: 6
                    Repeater {
                        model: controller.attachmentPreviews
                        ConversationAttachment {
                            required property var modelData
                            required property int index
                            attachment: modelData
                            removable: true
                            onActivate: if (attachment.previewUrl) richPanel.loadFile(attachment.previewUrl)
                            onRemove: controller.removeAttachment(index)
                        }
                    }
                }
            }
            ComposerText {
                id: editorScroll
                width: parent.width
                height: Math.min(Math.max(60, editor.contentHeight + 10), Math.max(60, window.height * 0.19))
                editorName: "messageEditor"
                suggestion: controller.promptHint.text
                onDismissSuggestion: controller.promptHint.dismiss()
                attachOnPaste: paths => controller.addPastedFiles(paths)
                pasteImage: () => controller.pasteImageAttachment()
                placeholder: "向 revon 描述你的想法…   输入 / 使用命令，Ctrl+K 打开命令面板"
                text: controller.draft
                onTextChanged: if (controller.draft !== text) controller.draft = text
                onSubmit: controller.send()
            }
            // 左侧是决定这条消息怎么跑的三项：模型、思考强度、角色；右侧是附加能力与发送。
            RowLayout {
                id: composerBar
                width: parent.width; spacing: 6
                Flickable {
                    id: toolsViewport; objectName: "composerToolsViewport"
                    Layout.fillWidth: true; Layout.minimumWidth: 0
                    Layout.preferredHeight: composerTools.implicitHeight + (contentWidth > width ? ScrollBar.horizontal.implicitHeight : 0)
                    contentWidth: composerTools.width; contentHeight: height
                    boundsBehavior: Flickable.StopAtBounds; flickableDirection: Flickable.HorizontalFlick
                    clip: true
                    ScrollBar.horizontal: AppScrollBar {}
                    Connections {
                        target: window
                        function onActiveFocusItemChanged() {
                            const button = window.activeFocusItem
                            if (!button || button.parent !== composerTools) return
                            if (button.x < toolsViewport.contentX) toolsViewport.contentX = button.x
                            else if (button.x + button.width > toolsViewport.contentX + toolsViewport.width)
                                toolsViewport.contentX = button.x + button.width - toolsViewport.width
                        }
                    }
                    RowLayout {
                        id: composerTools; spacing: 6
                        width: Math.max(implicitWidth, toolsViewport.width)
                        readonly property bool compact: toolsViewport.width < 580
                        readonly property bool roomy: toolsViewport.width > 680
                        GlassButton {
                            id: modelButton
                            embedded: true
                            objectName: "modelButton"
                            material: window.material; glyph: "box"; illustrated: true
                            readonly property string providerName: controller.routeProviders[controller.model] || ""
                            icon.source: window.modelIcon(controller.model)
                            text: window.modelTitle(controller.model)
                            wrapLabel: true
                            maximumTextWidth: Math.max(48, Math.min(toolsViewport.width - 52, 300))
                            selected: modelMenu.opened
                            enabled: controller.canSelectModel
                            tip: (enabled ? "切换模型：" : "请等待正在使用此连接的对话完成：") + text + (providerName ? " · " + providerName : "")
                            Accessible.name: text + (providerName ? "，" + providerName : "")
                            onClicked: modelMenu.open()
                        }
                        GlassButton {
                            id: effortButton
                            embedded: true
                            objectName: "effortButton"
                            material: window.material; glyph: contemplating ? "contemplate" : "gauge"
                            illustrated: contemplating || (controller.reasoningSupported && controller.effectiveReasoning !== "off")
                            text: (composerTools.compact ? "" : "思考 · ") + controller.effectiveReasoningLabel
                            Accessible.name: "思考强度 · " + controller.effectiveReasoningLabel
                            selected: effortPicker.opened
                            readonly property bool contemplating: controller.effectiveReasoning === "contemplate"
                            ink: controller.reasoningSupported || contemplating ? "#dce3ec" : Theme.textMuted
                            glyphInk: contemplating ? Theme.ember : controller.reasoningSupported ? (controller.effectiveReasoning === "off" ? "#dce3ec" : Theme.accent) : Theme.textDim
                            enabled: !controller.busy
                            tip: contemplating ? "沉思：先进行多轮任务推敲（点击调整）" : controller.reasoningSupported ? "思考强度（点击调整）" : "当前模型不支持强度分档，可选「默认」或「沉思」"
                            onClicked: effortPicker.open()
                        }
                        GlassButton {
                            id: roleButton
                            embedded: true
                            objectName: "templateButton"
                            material: window.material; glyph: controller.templates.activeIcon; illustrated: true
                            text: composerTools.compact ? "" : controller.templates.activeName
                            maximumTextWidth: 112
                            selected: controller.templates.activeId !== ""
                            enabled: !controller.busy; tip: "当前角色：" + controller.templates.activeName + "（点击切换）"
                            onClicked: rolePicker.open()
                        }
                        GlassButton {
                            id: optionsButton
                            embedded: true
                            material: window.material; glyph: "list-checks"; illustrated: true; text: composerTools.compact ? "" : "规划"
                            selected: options.opened; tip: "任务决策、事前规划与外观"; onClicked: options.open()
                        }
                        Item { Layout.fillWidth: true }
                        GlassButton { objectName: "attachButton"; embedded: true; material: window.material; glyph: "paperclip"; illustrated: true; quiet: true; tip: "添加图片或文件"; enabled: !controller.busy && !controller.attachmentStatus; onClicked: files.open() }
                        GlassButton {
                            objectName: "publicSearchButton"
                            embedded: true
                            visible: !window.conversationOnly
                            material: window.material; glyph: "search"; illustrated: true; quiet: true
                            text: composerTools.roomy ? "搜索" : ""
                            tip: "联网搜索"; onClicked: searchPanel.open()
                        }
                        GlassButton {
                            objectName: "workToolCatalogButton"
                            embedded: true
                            material: window.material; glyph: "wrench"; illustrated: true; quiet: true
                            text: composerTools.roomy ? "工具" : ""
                            tip: controller.toolSettings.enabled ? "管理当前模式的工具" : "工具调用已关闭"
                            onClicked: toolCatalog.open()
                        }
                        GlassButton {
                            objectName: "chatMcpButton"
                            embedded: true
                            visible: window.conversationOnly
                            material: window.material; glyph: "plug"; illustrated: true; text: "MCP"; quiet: true
                            tip: "管理 Chat 可用的远程 MCP"; onClicked: workbench.navigate("connectors")
                        }
                    }
                }
                // Send and stop share one 40px target in the same place (Fitts); both are
                // solid primary so "stop" is as easy to find mid-turn as "send" was.
                GlassButton {
                    id: sendButton
                    objectName: "sendButton"
                    material: window.material; glyph: controller.busy ? "square" : "arrow-up"
                    Layout.preferredWidth: 40; Layout.preferredHeight: 40; Layout.alignment: Qt.AlignTop; cornerRadius: 20; primary: true; brand: true
                    enabled: controller.busy || (!controller.attachmentStatus && !controller.modelSwitching && (editor.text.trim().length > 0 || controller.attachments.length > 0))
                    tip: controller.busy ? "停止生成（Esc）" : "发送消息（Enter）"
                    Accessible.name: controller.busy ? "停止生成" : "发送消息"
                    onClicked: controller.busy ? controller.stop() : controller.send()
                    Rectangle {
                        objectName: "busyRing"
                        anchors.fill: parent; anchors.margins: -5
                        radius: width / 2; color: "transparent"
                        border.color: Theme.auroraTeal; border.width: 2
                        visible: controller.busy
                        opacity: 0.85
                        SequentialAnimation on opacity {
                            running: controller.busy && !controller.reduceMotion
                            loops: Animation.Infinite
                            NumberAnimation { from: 0.85; to: 0.25; duration: 900; easing.type: Easing.InOutSine }
                            NumberAnimation { from: 0.25; to: 0.85; duration: 900; easing.type: Easing.InOutSine }
                        }
                    }
                }
            }
        }
    }
    // System status for long agent turns: what is happening and for how long.
    property bool turnBusy: controller.busy
    property real turnStartedAt: 0
    property int turnSeconds: 0
    onTurnBusyChanged: { turnStartedAt = turnBusy ? Date.now() : 0; turnSeconds = 0 }
    Timer {
        interval: 1000; repeat: true; running: window.turnBusy
        onTriggered: window.turnSeconds = Math.floor((Date.now() - window.turnStartedAt) / 1000)
    }
    function elapsedLabel(seconds) {
        return seconds < 60 ? seconds + " 秒" : Math.floor(seconds / 60) + " 分 " + (seconds % 60) + " 秒"
    }
    Row {
        objectName: "turnStatus"
        visible: window.chatVisible
        x: composer.x + 4; y: window.height - 30 - chatUsage.height; spacing: 7
        Rectangle {
            visible: controller.busy
            width: 7; height: 7; radius: 4; color: Theme.accent
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            objectName: "turnStatusText"
            text: controller.busy ? (controller.status || "正在处理") + "  ·  已用 " + window.elapsedLabel(window.turnSeconds) + "  ·  Esc 停止" : controller.status
            color: controller.busy ? Theme.textSecondary : Theme.textMuted; font.pixelSize: Theme.captionSize
            elide: Text.ElideRight; width: Math.min(implicitWidth, composer.width - (shortcutHint.visible ? shortcutHint.width + 24 : 0) - 20)
        }
    }
    Text { id: shortcutHint; visible: window.chatVisible && window.columnWidth > 520 && !controller.busy; anchors.right: composer.right; y: window.height - 30 - chatUsage.height; text: editorScroll.suggesting ? "Tab 采纳  ·  Esc 忽略  ·  Enter 发送" : "Enter 发送  ·  Shift + Enter 换行  ·  Tab 移到按钮"; color: Theme.textMuted; font.pixelSize: Theme.captionSize }
    UsageFooter {
        id: chatUsage; objectName: "chatUsageFooter"; visible: window.chatVisible
        x: composer.x + 4; width: composer.width - 8; y: window.height - height - 8
        usage: controller.turnUsage
    }

    Rectangle {
        id: errorBanner
        visible: window.chatVisible && controller.error.length > 0
        x: composer.x; y: composer.y - height - 12; width: composer.width
        readonly property bool offline: visible && !controller.connected && width >= 345
                && /网关|连接失败|断开连接|gateway|connection refused/i.test(controller.error)
        height: Math.max(errorText.implicitHeight + 24, offline ? 68 : 0); radius: 12
        color: Theme.dangerSurface; border.color: Theme.dangerBorder; border.width: 1
        Glyph { visible: !errorBanner.offline; x: 12; y: 12; name: "triangle-alert"; ink: Theme.danger; width: 16; height: 16 }
        AuroraArt {
            visible: errorBanner.offline
            x: 7; anchors.verticalCenter: parent.verticalCenter
            width: 64; height: 54; ground: Theme.dangerSurface; scene: "offline"
        }
        Text {
            id: errorText
            x: errorBanner.offline ? 80 : 34; anchors.verticalCenter: parent.verticalCenter
            width: parent.width - x - 12; text: controller.error
            textFormat: Text.PlainText
            color: Theme.dangerText; wrapMode: Text.Wrap; font.pixelSize: 12
        }
        TapHandler { onTapped: if (!controller.busy) settings.open() }
    }

    Popup {
        id: modelMenu
        focus: true
        parent: Overlay.overlay
        x: Math.min(composer.x + 18, window.width - width - 16)
        y: Math.max(16, composer.y - height - 10)
        width: Math.min(460, window.columnWidth); padding: 12
        height: Math.min(440, controller.models.length * 41 + 104)
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: GlassSurface { material: window.material; radius: 20; emphasis: 0.3 }
        onAboutToShow: controller.refreshModelChoices()
        onClosed: if (window.chatVisible && !modelEditor.opened && !onboarding.opened) window.focusWorkComposer()
        contentItem: Column {
            spacing: 5
            Text { text: "模型"; color: "#9aa7b5"; font.pixelSize: 12; padding: 6 }
            AppListView {
                id: modelList; objectName: "modelChoiceList"
                width: parent.width; height: modelMenu.availableHeight - 78
                model: controller.models; spacing: 5; clip: true
                delegate: GlassRow {
                    required property string modelData
                    material: window.material; width: modelList.rowWidth; height: 36; padding: 7
                    text: window.modelTitle(modelData); glyph: "box"; illustrated: true; checked: controller.model === modelData
                    iconUrl: window.modelIcon(modelData)
                    status: controller.routeProviders[modelData] || ""
                    ToolTip.visible: hovered; ToolTip.delay: 650
                    ToolTip.text: status ? text + " · " + status : text
                    actionGlyph: checked ? "check" : "chevron-right"; enabled: !controller.modelSwitching
                    onClicked: { controller.setModel(modelData); modelMenu.close() }
                }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.divider }
            Row {
                width: parent.width; spacing: 6
                GlassButton {
                    objectName: "manageModelsButton"
                    width: (parent.width - 6) / 2; material: window.material; glyph: "settings-2"; illustrated: true; text: "管理模型"; quiet: true
                    enabled: !controller.isDemo
                    onClicked: { modelMenu.close(); window.openModelEditor("") }
                }
                GlassButton {
                    width: (parent.width - 6) / 2; material: window.material; glyph: "plus"; text: "添加模型"; quiet: true
                    onClicked: { modelMenu.close(); onboarding.showSetup() }
                }
            }
        }
    }
    Popup {
        id: chartPreview
        objectName: "chartAttachmentPreview"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(960, window.width - 48)
        height: Math.min(680, window.height - 48)
        padding: 16; modal: true; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: GlassSurface { material: window.material; radius: 18; tint: "#ed1c2430" }
        onClosed: chartImage.source = ""
        contentItem: ColumnLayout {
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Text {
                    id: chartName; Layout.fillWidth: true
                    textFormat: Text.PlainText; elide: Text.ElideMiddle; color: Theme.textPrimary
                }
                GlassButton { objectName: "closeChartPreview"; material: window.material; glyph: "x"; tip: "关闭预览"; onClicked: chartPreview.close() }
            }
            Image {
                id: chartImage; objectName: "attachmentChartImage"
                Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumWidth: 0; Layout.minimumHeight: 0
                fillMode: Image.PreserveAspectFit; asynchronous: true; mipmap: true
                Accessible.name: chartName.text
            }
            Text { visible: chartImage.status === Image.Error; text: "无法读取图表文件。"; color: Theme.warning }
        }
        Connections {
            target: controller
            function onOfficeDocumentProduced(id) { workbench.showOfficeDocument(id) }
        function onChartPreviewRequested(url, filename) {
                chartName.text = filename
                chartImage.source = url
                chartPreview.open()
            }
        }
    }
    EffortPicker {
        id: effortPicker
        modelTitle: modelButton.text
        modelIcon: modelButton.icon.source
        parent: effortButton.visible ? effortButton : window.contentItem
        width: Math.min(408, window.width - 2 * margins)
        x: (parent.width - width) / 2
        y: parent === effortButton ? -height - 8 : (parent.height - height) / 2
        material: window.material
        service: controller
        onClosed: if (window.chatVisible) window.focusWorkComposer()
    }
    ModelEditor {
        id: modelEditor
        parent: Overlay.overlay
        x: Math.round((parent.width - width) / 2); y: Math.round((parent.height - height) / 2)
        width: Math.min(960, window.width - 32)
        height: Math.min(690, window.height - 32)
        material: window.material
        service: workbench.modelRows
        changesAllowed: !controller.busy
        onAddRequested: onboarding.showSetup()
        onCatalogRequested: workbench.showProviderCatalog("")
        onClosed: if (window.chatVisible) window.focusWorkComposer()
    }
    function openModelEditor(rowId) {
        modelEditor.openFor(rowId)
    }
    RichPanel {
        id:richPanel
        material:window.material
        onClosed:window.focusWorkComposer()
    }
    WriterDesk {
        id:writerDesk
        service:controller.writer
        onClosed:window.focusWorkComposer()
    }
    TutorRoom {
        id: tutorRoom
        parent: Overlay.overlay
        material: window.material
        service: controller.classroom
        onClosed: window.focusWorkComposer()
    }
    Connections {
        target: controller.classroom
        function onShowCoach() {
            if (window.chatVisible && controller.classroom.enabled) tutorRoom.openCoach()
        }
        function onShowLesson() {
            if (window.chatVisible && controller.classroom.enabled) tutorRoom.openClassroom("")
        }
    }
    RolePicker {
        id: rolePicker
        parent: Overlay.overlay
        x: Math.round((parent.width - width) / 2); y: Math.round((parent.height - height) / 2)
        width: Math.min(720, window.width - 48)
        height: Math.min(window.conversationOnly ? 466 : 660, window.height - 48)
        material: window.material
        service: controller.templates
        chatMode: window.conversationOnly
        changesAllowed: !controller.busy
        onClosed: window.focusWorkComposer()
    }
    WorkToolCatalog {
        id: toolCatalog
        parent: Overlay.overlay
        material: window.material
        service: controller.toolSettings
        codeMode:window.codingVisible
        chatMode: window.conversationOnly && !window.codingVisible
        changesAllowed: !controller.busy && !workbench.busy
        onClosed: if (window.chatVisible) window.focusWorkComposer()
    }

    Popup {
        id: options
        focus: true
        objectName: "glassOptions"
        onAboutToShow: controller.planning.refresh()
        parent: Overlay.overlay
        x: Math.min(composer.x + 170, window.width - width - 20)
        y: Math.max(8, Math.min(window.height - height - 8, composer.y - height - 12))
        width: 348; padding: 20
        height: Math.min(optionsFields.height + topPadding + bottomPadding, window.height - 24)
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: GlassSurface { objectName: "optionsGlass"; material: window.material; radius: 22; emphasis: 0.4 }
        onClosed: if (window.chatVisible) window.focusWorkComposer()
        contentItem: AppScrollView {
            id: optionsScroll
            clip: true; contentWidth: availableWidth
            Column {
                id: optionsFields
                width: optionsScroll.availableWidth
                spacing: 12
                Text { text: "对话选项"; color: "#eef1f4"; font.pixelSize: 16; font.weight: Font.DemiBold }
                GlassButton {
                    objectName: "chatDecisionMode"; width: parent.width; material: window.material
                    text: "任务决策 · " + workbench.decisions.modeLabel
                    leftAligned: true; enabled: !controller.busy && !workbench.busy
                    onClicked: { options.close(); decisionDialogs.showModes() }
                }
                Text { text: "事前规划"; color: Theme.textSecondary; font.pixelSize: 12 }
                Row {
                    spacing: 7
                    Repeater { model: [{key:"auto",label:"自动判断"},{key:"manual",label:"手动开启"}]
                        GlassButton { required property var modelData; material: window.material; width: 124; text: modelData.label
                            selected: controller.planning.policy === modelData.key; enabled: !controller.busy
                            onClicked: controller.planning.save("policy", modelData.key) }
                    }
                }
                Text { text: controller.planning.policy === "auto" ? "多步骤或复杂任务先规划，简单任务直接执行。" : "下一条消息的规划"; color: Theme.textSecondary; font.pixelSize: 12 }
                Row {
                    width: parent.width; visible: controller.planning.policy === "manual"; spacing: 7
                    Repeater { model: [{key:"none",label:"关闭"},{key:"low",label:"简要"},{key:"medium",label:"标准"},{key:"high",label:"深入"}]
                        GlassButton { required property var modelData; material: window.material; width: (parent.width - 21) / 4; text: modelData.label
                            selected: controller.planning.level === modelData.key; enabled: !controller.busy
                            onClicked: controller.planning.save("level", modelData.key) }
                    }
                }
                WorkbenchField {
                    width: parent.width; material: window.material; enabled: !controller.busy
                    definition: ({key: "planningModel", label: "规划模型", kind: "choice",
                                  value: controller.planning.model, options: controller.planning.options})
                    onDefinitionChanged: value = definition.value
                    onEdited: value => controller.planning.save("model", value)
                }
                GlassButton {
                    width: parent.width; material: window.material; glyph: "sliders-horizontal"
                    objectName: "managePlanningKey"
                    text: controller.planning.hasKey ? "管理独立规划密钥" : "设置独立规划密钥"
                    enabled: !!controller.planning.endpoint && !controller.busy && !controller.isDemo
                    onClicked: { options.close(); plannerKey.open() }
                }
                Text { text: "外观"; color: Theme.textSecondary; font.pixelSize: 12; topPadding: 4 }
                Text { text: "玻璃通透度"; color: "#a9b3bf"; font.pixelSize: 12 }
                Slider {
                    id: materialSlider
                    width: parent.width; from: 0; to: 1; value: controller.material
                    onMoved: controller.setMaterial(value)
                    background: GlassSurface { material: window.material; x: materialSlider.leftPadding; y: materialSlider.topPadding + materialSlider.availableHeight / 2 - 4; width: materialSlider.availableWidth; height: 8; radius: 4 }
                    handle: Rectangle { x: materialSlider.leftPadding + materialSlider.visualPosition * (materialSlider.availableWidth - width); y: materialSlider.topPadding + materialSlider.availableHeight / 2 - height / 2; width: 22; height: 22; radius: 11; color: "#e7eaed"; border.color: "#7f919ca9" }
                }
                GlassButton { material: window.material; width: parent.width; text: controller.solid ? "✓  降低透明度" : "降低透明度"; selected: controller.solid; onClicked: controller.setSolid(!controller.solid) }
                GlassButton { material: window.material; width: parent.width; text: controller.reduceMotion ? "✓  减少动态效果" : "减少动态效果"; selected: controller.reduceMotion; onClicked: controller.setReduceMotion(!controller.reduceMotion) }
            }
        }
    }
    Popup {
        id: plannerKey
        objectName: "plannerKeyPopup"
        parent: Overlay.overlay; anchors.centerIn: parent
        modal: true; focus: true; width: Math.min(window.width - 44, 416); padding: 20
        property string selection: ""
        property string address: ""
        property string feedback: ""
        function saveKey(value) {
            if (controller.planning.setCredential(selection, address, value)) close()
            else feedback = controller.error || "当前无法保存，请重新打开设置。"
        }
        onAboutToShow: {
            controller.planning.refresh()
            selection = controller.planning.model
            address = controller.planning.endpoint
            feedback = ""
        }
        onClosed: plannerPassword.clear()
        background: GlassSurface { material: window.material; radius: 20; tint: "#ed18212b" }
        contentItem: Column {
            spacing: 12
            Text { text: "独立规划密钥"; color: Theme.textPrimary; font.pixelSize: 17; font.weight: Font.DemiBold }
            Text { width: parent.width; color: Theme.textSecondary; wrapMode: Text.WrapAnywhere; textFormat: Text.PlainText
                   text: (plannerKey.selection ? JSON.parse(plannerKey.selection)[1] : "") + "\n" + plannerKey.address }
            TextField {
                id: plannerPassword; objectName: "plannerPassword"; width: parent.width
                echoMode: TextInput.Password; inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
                Accessible.name: "规划专用 API 密钥"; placeholderText: "填入此模型的规划专用 API 密钥"
                selectByMouse: true; color: Theme.textPrimary; placeholderTextColor: Theme.textMuted; leftPadding: 10
                background: GlassSurface { material: window.material; radius: 10; emphasis: parent.activeFocus ? 0.8 : 0 }
            }
            Text { visible: !!plannerKey.feedback; width: parent.width; wrapMode: Text.Wrap
                   text: plannerKey.feedback; color: Theme.dangerText; textFormat: Text.PlainText }
            Row {
                spacing: 8
                GlassButton { objectName: "savePlannerKey"; material: window.material; text: "保存密钥"; enabled: !!plannerPassword.text && !controller.busy
                    onClicked: plannerKey.saveKey(plannerPassword.text) }
                GlassButton { material: window.material; text: "恢复提供商密钥"; visible: controller.planning.hasKey; enabled: !controller.busy
                    onClicked: plannerKey.saveKey("") }
                GlassButton { material: window.material; text: "关闭"; onClicked: plannerKey.close() }
            }
        }
    }
    Popup {
        id: settings
        objectName: "connectionSettings"
        parent: Overlay.overlay
        width: Math.min(480, window.width - 48); padding: 24
        height: Math.min(settingsFields.height + topPadding + bottomPadding, window.height - 48)
        x: Math.round((parent.width - width) / 2); y: Math.round((parent.height - height) / 2)
        modal: true; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        Overlay.modal: Rectangle { color: "#6605080d" }
        background: GlassSurface { material: window.material; radius: 24; emphasis: 0.6 }
        onOpened: { workbench.desktopPrefs.reload(); endpoint.text = controller.gateway }
        onClosed: if (window.chatVisible) window.focusWorkComposer()
        contentItem: AppScrollView {
            id: settingsScroll
            clip: true; contentWidth: availableWidth
            Column {
                id: settingsFields
                width: settingsScroll.availableWidth
                spacing: 10
                RowLayout {
                    width: parent.width
                    Text { Layout.fillWidth: true; text: window.label("桌面设置", "Desktop settings"); color: Theme.textPrimary; font.pixelSize: 20; font.weight: Font.DemiBold }
                    GlassButton {
                        objectName: "settingsAuroraEntry"
                        material: window.material; glyph: "aurora"; illustrated: true; text: window.label("极光域", "Aurora")
                        onClicked: { settings.close(); aurora.open() }
                    }
                }
                Text { objectName: "settingsGroupConnection"; text: "连接"; color: Theme.textMuted; font.pixelSize: Theme.captionSize; font.weight: Font.DemiBold }
                Row {
                    width: parent.width; spacing: 8
                    TextField { id: endpoint; width: parent.width - applyGateway.width - 8; height: 40; color: "#e2e7ec"; selectByMouse: true; leftPadding: 12
                        placeholderText: "revon 网关地址"; placeholderTextColor: Theme.textMuted
                        Accessible.name: "revon 网关地址"
                        background: GlassSurface { material: window.material; radius: 12; emphasis: endpoint.activeFocus ? 0.8 : 0 } }
                    GlassButton { id: applyGateway; material: window.material; height: 40; text: "应用并连接"; glyph: "plug"; enabled: !controller.busy; onClicked: {controller.setGateway(endpoint.text); settings.close()} }
                }
                Text { width: parent.width; text: "沿用现有 revon 网关。Coding、工具和连接器均在当前工作台内打开。"; color: Theme.textMuted; wrapMode: Text.Wrap; font.pixelSize: Theme.captionSize; bottomPadding: 8 }
                DesktopPreferencesPane { width: parent.width; service: workbench.desktopPrefs; english: window.english }
                Text { objectName: "settingsGroupModels"; text: "模型"; color: Theme.textMuted; font.pixelSize: Theme.captionSize; font.weight: Font.DemiBold }
                Row {
                    width: parent.width; spacing: 8
                    GlassButton { objectName: "manageModelsEntry"; material: window.material; width: (parent.width - 8) / 2; text: "管理已添加的模型"; glyph: "settings-2"; enabled: !controller.isDemo; tip: controller.isDemo ? "预览模式下不可编辑模型" : ""; onClicked: { settings.close(); window.openModelEditor("") } }
                    GlassButton { objectName: "quickSetupEntry"; material: window.material; width: (parent.width - 8) / 2; text: window.label("一键配置模型", "Quick model setup"); glyph: "plug"; onClicked: { settings.close(); onboarding.showSetup() } }
                }
                GlassButton { objectName: "welcomeGuideEntry"; material: window.material; width: parent.width; quiet: true; text: window.label("重新运行首次引导", "Run setup guide"); glyph: "sparkles"; onClicked: { settings.close(); onboarding.showGuide() } }
                Item { width: 1; height: 4 }
                Text { objectName: "settingsGroupAppearance"; text: "外观"; color: Theme.textMuted; font.pixelSize: Theme.captionSize; font.weight: Font.DemiBold }
                Row {
                    width: parent.width; spacing: 8
                    GlassButton { material: window.material; width: (parent.width - 16) / 3; text: "壁纸"; glyph: "image"; onClicked: { settings.close(); wallpaperSettings.open() } }
                    GlassButton { objectName: "petSettingsEntry"; material: window.material; width: (parent.width - 16) / 3; text: "桌面宠物"; glyph: "sparkles"; onClicked: { settings.close(); petSettings.open() } }
                    GlassButton { material: window.material; width: (parent.width - 16) / 3; text: "玻璃外观"; glyph: "sliders-horizontal"; onClicked: {settings.close(); options.open()} }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.divider }
                Row {
                    width: parent.width
                    Text { width: parent.width - fullBench.width; anchors.verticalCenter: parent.verticalCenter; text: gpuEnabled ? "GPU 渲染 · 原生文本输入" : "兼容渲染 · 玻璃光学效果不可用"; color: Theme.textMuted; font.pixelSize: Theme.captionSize; elide: Text.ElideRight }
                    GlassButton { id: fullBench; material: window.material; text: "打开完整工作台"; glyph: "panels-top-left"; quiet: true; onClicked: controller.openWorkbench("config") }
                }
            }
        }
    }
    Popup {
        id: aurora
        objectName: "auroraPopup"
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(1160, window.width - 44); height: Math.min(790, window.height - 48)
        modal: true; focus: true; padding: 0
        onClosed: if (window.chatVisible && !approvalCard.visible) window.focusWorkComposer()
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        Overlay.modal: Rectangle { color: "#b8040911" }
        background: Rectangle { color: "#080f1e"; radius: 22 }
        contentItem: Loader {
            active: aurora.visible
            focus: true
            sourceComponent: AuroraGallery {
                english: window.english; reduced: controller.reduceMotion
                onDismiss: aurora.close()
            }
        }
    }
    SkillsDialog {
        id: skillsDialog
        parent: Overlay.overlay; material: window.material; service: controller.skills
        onManagePlugins: { close(); workbench.navigate("tools") }
    }
    PublicSearch {
        id: searchPanel
        parent: Overlay.overlay; material: window.material
        onRestoreComposer: window.focusWorkComposer()
        width: Math.min(710, window.width - 36); height: Math.min(610, window.height - 36)
    }
    WallpaperSettings {
        id: wallpaperSettings
        parent: Overlay.overlay
        x: Math.round((parent.width - width) / 2); y: Math.round((parent.height - height) / 2)
        width: Math.min(520, window.width - 48)
        height: Math.min(implicitHeight, window.height - 48)
        material: window.material; wallpaper: window.wallpaper
        reduced: controller.reduceMotion
        onClosed: if (window.chatVisible) window.focusWorkComposer()
    }
    PetSettings {
        id: petSettings
        parent: Overlay.overlay
        x: Math.round((parent.width - width) / 2); y: Math.round((parent.height - height) / 2)
        width: Math.min(480, window.width - 48)
        height: Math.min(implicitHeight, window.height - 48)
        material: window.material; pets: workbench.pets
        onClosed: if (window.chatVisible) window.focusWorkComposer()
    }
    Loader {
        id: petLoader
        objectName: "petLoader"
        active: workbench.pets.enabled
        sourceComponent: PetWindow {
            pets: workbench.pets; host: window; reduced: controller.reduceMotion
            petChat: typeof petChatService !== 'undefined' ? petChatService : null
            visible: true
            onSettingsRequested: petSettings.open()
        }
    }
    ChangeReview {
        id: changeReview
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(1040, window.width - 64); height: Math.min(760, window.height - 64)
        material: window.material; service: controller.changeReview
        onClosed: editor.forceActiveFocus()
    }
    Rectangle {
        visible: workbench.localTools.message !== "" || workbench.mediaModels.status !== ""
        x: window.mainRight - width - 24; y: 66; width: Math.min(410, window.mainRight - window.sideWidth - 48)
        height: 64; radius: 12; color: "#ed202c39"; z: 3
        Column {
            anchors.fill: parent; anchors.margins: 12; spacing: 8
            Text { width: parent.width; text: workbench.mediaModels.status || workbench.localTools.message; color: "#dce9f5"; elide: Text.ElideRight; font.pixelSize: 12 }
            ProgressBar {
                width: parent.width; from: 0; to: 100
                value: Math.max(0, workbench.localTools.percent)
                indeterminate: workbench.mediaModels.status !== "" || workbench.localTools.percent < 0
            }
        }
    }
    MediaModels {
        id: mediaModels
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(620, window.width - 48)
        material: window.material; service: workbench.mediaModels; english: window.english
        onClosed: window.focusWorkComposer()
    }
    LocalToolSetup {
        id: localToolSetup
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(560, window.width - 48)
        material: window.material; service: workbench.localTools
        onClosed: window.focusWorkComposer()
    }
    Onboarding {
        id: onboarding
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(610, window.width - 48)
        material: window.material; service: window.setup
        onMediaModelsRequested: mediaModels.showSettings()
        onClosed: window.focusWorkComposer()
    }
    ProviderCatalog {
        id: providerCatalog
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(860, window.width - 48); height: Math.min(660, window.height - 48)
        material: window.material; setup: window.setup
        onSetupRequested: (provider, url) => onboarding.showSetup(provider, url)
        onClosed: if (window.chatVisible) window.focusWorkComposer()
    }
    Popup {
        id: reviseMessage; objectName: "reviseMessagePopup"
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(600, window.width - 48); padding: 22; modal: true; focus: true
        property string sessionId: ""
        property int historyIndex: -1
        property bool withdrawing: false
        property string failure: ""
        function begin(index, text, withdraw) {
            sessionId = controller.sessionId
            historyIndex = index
            withdrawing = withdraw
            revisionText.text = withdraw ? "" : text
            failure = ""
            open()
        }
        onOpened: {
            if (withdrawing) cancelRevision.forceActiveFocus()
            else revisionText.forceActiveFocus()
        }
        onClosed: editor.forceActiveFocus()
        background: GlassSurface { material: window.material; radius: 20; tint: "#ed18212b" }
        contentItem: ColumnLayout {
            spacing: 14
            Text {
                text: reviseMessage.withdrawing ? "撤回消息" : "编辑消息"
                color: "#edf0f3"; font.pixelSize: 19; font.weight: Font.DemiBold
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap
                text: reviseMessage.withdrawing
                    ? "这条消息及之后的对话将从会话中移除。"
                    : "重新发送会替换这条消息，并从这里重新生成回复。之后的对话将被移除。"
                color: "#a7b3c0"; font.pixelSize: 13
            }
            AppScrollView {
                visible: !reviseMessage.withdrawing
                Layout.fillWidth: true; Layout.preferredHeight: 160
                clip: true
                background: Rectangle { color: "#111820"; radius: 9; border.color: "#415064" }
                TextArea {
                    id: revisionText; objectName: "revisionText"
                    Accessible.name: "已发送消息的内容"
                    color: "#e4eaf0"; font.pixelSize: 15; padding: 12
                    selectByMouse: true; wrapMode: TextEdit.Wrap
                    background: null
                }
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap
                text: "已执行的文件修改可通过修改卡片单独回退。"
                color: "#a7b3c0"; font.pixelSize: 12
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap; visible: !!text
                text: reviseMessage.failure; color: "#e0af9b"; font.pixelSize: 12
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                GlassButton { id: cancelRevision; material: window.material; text: "取消"; quiet: true; onClicked: reviseMessage.close() }
                GlassButton {
                    objectName: "applyMessageRevision"
                    material: window.material; selected: true
                    text: reviseMessage.withdrawing ? "确认撤回" : "重新发送"
                    enabled: !controller.busy && (reviseMessage.withdrawing
                        || (revisionText.text.trim().length > 0 && !revisionText.inputMethodComposing))
                    onClicked: {
                        const success = reviseMessage.withdrawing
                            ? controller.withdrawMessage(reviseMessage.sessionId, reviseMessage.historyIndex)
                            : controller.editMessage(reviseMessage.sessionId, reviseMessage.historyIndex, revisionText.text)
                        if (success) reviseMessage.close()
                        else reviseMessage.failure = controller.error || "该消息目前无法修改。"
                    }
                }
            }
        }
    }
    Popup {
        id: renamePopup
        parent: Overlay.overlay; anchors.centerIn: parent; width: 380; padding: 22; modal: true; focus: true
        background: GlassSurface { material: window.material; radius: 20 }
        onClosed: if (window.chatVisible) window.focusWorkComposer()
        contentItem: Column { spacing: 16
            Text { text: "重命名对话"; color: "#edf0f3"; font.pixelSize: 17 }
            TextField { id: renameField; width: parent.width; color: "#edf0f3"; background: GlassSurface { material: window.material; radius: 10 } onAccepted: {controller.renameSession(text); renamePopup.close()} }
            GlassButton { material: window.material; text: "保存"; width: parent.width; onClicked: {controller.renameSession(renameField.text); renamePopup.close()} }
        }
    }
    FileDialog { id: files; title: "添加图片或文件"; fileMode: FileDialog.OpenFiles; nameFilters: ["常用文件 (*.png *.jpg *.jpeg *.webp *.docx *.docm *.dotx *.dotm *.xlsx *.xlsm *.xltx *.xltm *.pptx *.pptm *.ppsx *.ppsm *.potx *.pdf *.rtf *.odt *.ods *.odp *.md *.txt *.csv *.tsv *.py *.js *.ts *.json *.qml *.css *.html)", "办公文件 (*.docx *.docm *.dotx *.dotm *.xlsx *.xlsm *.xltx *.xltm *.pptx *.pptm *.ppsx *.ppsm *.potx *.pdf *.rtf *.odt *.ods *.odp *.md *.txt *.csv *.tsv)", "图片 (*.png *.jpg *.jpeg *.webp)", "所有文件 (*)"]; onAccepted: controller.addAttachmentUrls(selectedFiles) }
    Column {
        visible: !window.codingVisible; x: 16; y: 80; width: window.sideWidth - 32; spacing: 8
        Item {
            objectName: "modeSegments"
            width: parent.width; height: 42
            GlassSurface {
                anchors.fill: parent; material: window.material; radius: 14; emphasis: 0.2
                hoverAmount: modeHover.hovered ? 1 : 0; pointer: modeHover.point.position
            }
            HoverHandler { id: modeHover }
            // One moving inlay for the group. Only the selection animates on a mode switch.
            Rectangle {
                objectName: "modeIndicator"
                visible: window.chatVisible
                property real progress: window.conversationOnly ? 0 : 1
                Behavior on progress {
                    enabled: !window.material.reduced
                    NumberAnimation { duration: 200; easing.type: Easing.InOutCubic }
                }
                readonly property real stretch: 24 * progress * (1 - progress)
                x: modeBar.x + chatMode.x + (workMode.x - chatMode.x) * progress - stretch / 2
                y: modeBar.y
                width: modeBar.buttonWidth + stretch; height: modeBar.height; radius: 11
                border.color: "#78b4dcff"; border.width: 1
                gradient: Gradient {
                    GradientStop { position: 0; color: window.material.solid ? "#3a5c84" : "#6470b4ff" }
                    GradientStop { position: 1; color: window.material.solid ? "#284868" : "#344d8ce0" }
                }
                Rectangle {
                    anchors.fill: parent; anchors.margins: 1
                    radius: Math.max(0, parent.radius - 1)
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: "#42ffffff" }
                        GradientStop { position: 0.48; color: "#00ffffff" }
                    }
                }
            }
            Row {
                id: modeBar
                anchors.fill: parent; anchors.margins: 3; spacing: 2
                readonly property real buttonWidth: setup.developer ? (width - 2 * spacing) / 3 : (width - spacing) / 2
                GlassButton {
                    id: chatMode
                    sharedIndicator: true
                    objectName: "selectChatMode"; material: window.material; width: modeBar.buttonWidth; height: 36; quiet: true; cornerRadius: 11
                    glyph: "mode-chat"; illustrated: false; text: "Chat"; selected: window.chatVisible && window.conversationOnly
                    glyphInk: selected ? "#f2f8ff" : hovered ? Theme.textPrimary : "#a8bbd0"
                    tip: "通用、学习、写作和办公助手"; enabled: !controller.busy
                    onClicked: { controller.setConversationMode("chat"); workbench.navigate("chat"); window.focusWorkComposer() }
                }
                GlassButton {
                    id: workMode
                    sharedIndicator: true
                    objectName: "selectWorkMode"; material: window.material; width: modeBar.buttonWidth; height: 36; quiet: true; cornerRadius: 11
                    glyph: "mode-work"; illustrated: false; text: "Work"; selected: window.chatVisible && !window.conversationOnly
                    glyphInk: selected ? "#f2f8ff" : hovered ? Theme.textPrimary : "#a8bbd0"
                    tip: "执行任务与使用工具"; enabled: !controller.busy
                    onClicked: { controller.setConversationMode("work"); workbench.navigate("chat"); window.focusWorkComposer() }
                }
                GlassButton {
                    id: codeMode
                    sharedIndicator: true
                    material: window.material; width: modeBar.buttonWidth; height: 36; quiet: true; cornerRadius: 11
                    glyph: "mode-code"; illustrated: false; text: "Code"; visible: setup.developer
                    glyphInk: selected ? "#f2f8ff" : hovered ? Theme.textPrimary : "#a8bbd0"
                    selected: window.codingVisible; onClicked: workbench.navigate("development")
                }
            }
        }
        Row {
            spacing: 8
            GlassButton { id: toolsEntry; objectName: "workToolsEntry"; material: window.material; width: Math.round((parent.parent.width - 8) * 0.41); height: 38; text: window.label("功能", "Tools"); glyph: "grid-2x2"; illustrated: true; selected: workbench.navigationOpen; onClicked: workbench.toggleNavigation() }
            GlassButton {
                objectName: "sidePanelEntry"
                compactContent: width < 116
                material: window.material; width: parent.parent.width - parent.spacing - toolsEntry.width; height: 38
                text: workbench.browserVisible ? "收起侧栏" : "浏览器·办公"
                glyph: workbench.browserVisible ? "chevron-right" : "globe"
                illustrated: !workbench.browserVisible
                selected: workbench.browserVisible; onClicked: workbench.toggleBrowser()
            }
        }
    }
    Item {
        objectName: "workNavigation"
        visible: !window.codingVisible && workbench.navigationOpen
        x: 16; y: 184; width: window.sideWidth - 32
        height: Math.max(0, sidebarFooter.y - y - sidebarFooter.gap)
        GlassSurface {
            anchors.fill: parent
            material: window.material
            radius: 16
            tint: "#201a2638"
            emphasis: 0.16
        }
        Column {
            anchors.fill: parent; anchors.margins: 8; spacing: 6
            RowLayout {
                width: parent.width; height: 26
                Text {
                    text: window.label("功能中心", "Features")
                    color: Theme.textSecondary; font.pixelSize: Theme.captionSize; font.weight: Font.DemiBold
                    leftPadding: 6; Layout.fillWidth: true
                }
                GlassButton {
                    material: window.material; quiet: true; embedded: true
                    implicitWidth: 26; implicitHeight: 26; cornerRadius: 8
                    glyph: "x"; tip: window.label("返回对话列表", "Back to chats")
                    onClicked: workbench.toggleNavigation()
                }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.divider }
            Flickable {
                width: parent.width
                height: Math.max(0, parent.height - 39)
                contentHeight: navigation.height; clip: true; boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: AppScrollBar {}
                Column {
                    id: navigation; width: parent.width; spacing: 4
                    readonly property var sections: [
                        {
                            title: window.label("工作区", "Workspace"),
                            items: [
                                {key:"task", label:window.label("任务", "Tasks"), icon:"list-checks"},
                                {key:"files", label:window.label("文件与项目", "Files & projects"), icon:"folder"},
                                {key:"office", label:window.label("办公", "Office"), icon:"office"},
                                {key:"preview", label:window.label("代码预览", "Code preview"), icon:"file-code"}
                            ]
                        },
                        {
                            title: window.label("能力与扩展", "Capabilities"),
                            items: [
                                {key:"search", label:window.label("联网搜索", "Web search"), icon:"search"},
                                {key:"skills", label:window.label("技能", "Skills"), icon:"book-open-check"},
                                {key:"tools", label:window.label("工具与插件", "Tools & plugins"), icon:"blocks"},
                                {key:"knowledge", label:window.label("知识库", "Knowledge"), icon:"library-big"},
                                {key:"connectors", label:window.label("连接器", "Connectors"), icon:"cable"},
                                {key:"computer", label:window.label("电脑操作", "Computer use"), icon:"mouse-pointer-2"}
                            ]
                        },
                        {
                            title: window.label("系统与智能", "System"),
                            items: [
                                {key:"config", label:window.label("模型与配置", "Model settings"), icon:"cpu"},
                                {key:"agents", label:"Agents", icon:"network"},
                                {key:"schedules", label:window.label("定时任务", "Schedules"), icon:"calendar-clock"},
                                {key:"evolution", label:window.label("演化", "Evolution"), icon:"sparkles"}
                            ]
                        }
                    ]
                    Repeater {
                        model: navigation.sections
                        Column {
                            id: navSection
                            required property var modelData
                            required property int index
                            readonly property var visibleItems: modelData.items.filter(item =>
                                (setup.developer || item.key !== "evolution")
                                && (!window.conversationOnly || !["computer", "office"].includes(item.key))
                            )
                            visible: visibleItems.length > 0
                            width: navigation.width; spacing: 3
                            topPadding: index > 0 ? 8 : 2
                            Text {
                                text: navSection.modelData.title
                                color: Theme.sectionLabel; font.pixelSize: 11; font.weight: Font.DemiBold
                                leftPadding: 8; bottomPadding: 2
                            }
                            Repeater {
                                model: navSection.visibleItems
                                GlassButton {
                                    required property var modelData
                                    material: window.material; width: navSection.width
                                    text: modelData.label; glyph: modelData.icon; illustrated: true; quiet: true; embedded: true
                                    leftAligned: true; rail: true; height: 36; cornerRadius: 10
                                    selected: workbench.page === modelData.key
                                    onClicked: {
                                        if (modelData.key === "skills") skillsDialog.open()
                                        else if (modelData.key === "search") searchPanel.open()
                                        else if (modelData.key === "files") workbench.toggleFiles()
                                        else if (modelData.key === "config" && !setup.developer) {
                                            workbench.modelRows.reload()
                                            if (workbench.modelRows.rows.length) modelEditor.openFor("", true)
                                            else onboarding.showSetup()
                                        }
                                        else workbench.navigate(modelData.key)
                                    }
                                }
                            }
                        }
                    }
                    Item { width: 1; height: 4 }
                }
            }
        }
    }
    Rectangle {
        visible: window.codingVisible; width: window.mainRight; height: 39; color: "#151b26"
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 8; spacing: 4
            Image { source: brandUrl; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
            Text { text: "revon"; color: "#e8edf5"; font.pixelSize: 13; font.weight: Font.DemiBold; rightPadding: 10 }
            IdeButton { text: "Chat"; enabled: !controller.busy; onClicked: { controller.setConversationMode("chat"); workbench.navigate("chat") } }
            IdeButton { text: "Work"; enabled: !controller.busy; onClicked: { controller.setConversationMode("work"); workbench.navigate("chat") } }
            Text { text: "Code"; color: "#9bc6ff"; font.pixelSize: 12; font.weight: Font.DemiBold; leftPadding: 6; rightPadding: 6 }
            Item { Layout.fillWidth: true }
            IdeButton { glyph: "search"; text: "快速打开文件    Ctrl+P"; selected: true; enabled: workbench.nativePageReady && !workbench.busy; onClicked: window.quickFileRequested() }
            Item { Layout.fillWidth: true }
            IdeButton { glyph: "globe"; tip: "内置浏览器"; selected: workbench.browserVisible && workbench.sideTool === "browser"; onClicked: workbench.toggleSideTool("browser") }
            IdeButton { glyph: "office"; tip: "内置办公"; selected: window.officeInPanel; onClicked: workbench.toggleSideTool("office") }
            IdeButton { glyph: "message-square"; text: "AI 对话"; selected: window.agentPaneOpen; onClicked: window.agentPaneOpen = !window.agentPaneOpen }
            IdeButton { glyph: "settings-2"; tip: "桌面设置"; onClicked: settings.open() }
        }
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#263142" }
    }
    Item {
        id: nativePage; objectName: "nativePage"
        x: window.codingVisible ? 0 : window.sideWidth + 12
        y: window.codingVisible ? 39 : 76
        width: window.mainRight - x - (window.codingVisible ? window.codingWidth : 12)
        height: window.height - y - (window.codingVisible ? 0 : 12)
        visible: !window.chatVisible && workbench.page !== "connectors" && workbench.page !== "office"

        Rectangle {
            id: hostError; width: parent.width; height: hostErrorText.height + 24
            visible: workbench.nativePageReady && workbench.error !== ""
            color: Theme.dangerSurface; border.color: Theme.dangerBorder; border.width: 1; radius: 10
            Glyph { x: 12; y: 12; name: "triangle-alert"; ink: Theme.danger; width: 16; height: 16 }
            Text { id: hostErrorText; x: 34; y: 12; width: parent.width - 92; text: workbench.error; color: Theme.dangerText; wrapMode: Text.Wrap; font.pixelSize: 12 }
            GlassButton { material: window.material; glyph: "x"; x: parent.width - width - 8; y: 8; tip: "关闭提示"; onClicked: workbench.clearError() }
        }
        Column {
            visible: !workbench.nativePageReady || (market.selected && market.status !== Loader.Ready); anchors.centerIn: parent; width: parent.width - 64; spacing: 16
            Text { width: parent.width; text: workbench.error || (market.selected && market.status === Loader.Error ? "插件市场界面加载失败" : "正在载入 " + workbench.pageTitle + "…"); color: Theme.textSecondary; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter }
            GlassButton { material: window.material; text: "重新载入"; visible: workbench.error !== ""; anchors.horizontalCenter: parent.horizontalCenter; onClicked: workbench.navigate(workbench.page) }
        }
        Loader {
            id: market
            property bool selected: workbench.page === "tools"
            property bool visited: false
            onSelectedChanged: if (selected) visited = true
            active: selected || visited
            asynchronous: true
            anchors.fill: parent
            anchors.topMargin: hostError.visible ? hostError.height + 8 : 0
            visible: selected && workbench.nativePageReady && status === Loader.Ready
            sourceComponent: PluginMarketPage { material: window.material }
        }
        Repeater {
            model: ["development", "task", "files", "config", "agents", "knowledge", "evolution", "schedules", "preview", "computer", "connector_accounts"]
            Loader {
                required property string modelData
                property bool selected: workbench.page === modelData
                property bool visited: false
                onSelectedChanged: if (selected) visited = true
                Component.onCompleted: if (selected) visited = true
                anchors.fill: parent
                anchors.topMargin: hostError.visible ? hostError.height + 8 : 0
                active: visited; asynchronous: true
                visible: selected && status === Loader.Ready && workbench.nativePageReady
                sourceComponent: WorkspacePage {
                    id: loadedPage; material: window.material; pageKey: modelData
                    Connections { target: window; enabled: loadedPage.visible && loadedPage.ide; function onQuickFileRequested() { loadedPage.openQuick() } }
                }
            }
        }
    }

    Loader {
        id: officeLoader
        property bool visited: false
        visible: workbench.page === "office" || window.officeInPanel
        onVisibleChanged: if (visible) visited = true
        active: visited || visible
        // Resize the entire Office host. Moving WebEngineView between parents
        // during a swap-chain resize can leave its input and render surfaces apart.
        x: window.officeProjecting ? 0 : window.officeInPanel ? browserPanel.x + 1 : window.sideWidth + 8
        y: window.officeProjecting ? 0 : window.officeInPanel ? 58 : 76
        width: window.officeProjecting ? window.width : window.officeInPanel ? browserPanel.width - 1 : window.mainRight - x - 8
        height: window.officeProjecting ? window.height : window.height - y - 8
        z: window.officeProjecting ? 10000 : window.officeInPanel ? browserPanel.z + 1 : 2
        source: "OfficePage.qml"
    }

    Loader {
        id: codingPanel
        property bool visited: false
        onVisibleChanged: if (visible) visited = true
        active: visited; asynchronous: true
        visible: window.codingVisible && window.agentPaneOpen && workbench.nativePageReady
        x: window.mainRight - width - 6; y: nativePage.y + 6
        width: Math.max(0, window.codingWidth - 12); height: nativePage.height - 12
        sourceComponent: CodingPanel {
            material: window.material
            decisionDialogOpen: decisionDialogs.opened
            onPermissionRequested: permissionPopup.open()
            onDecisionModeRequested: decisionDialogs.showModes()
            onPlannerKeyRequested: plannerKey.open()
            onStackSetupRequested: stackPanel.showFor("",false)
            onSharedSkillsRequested: skillsDialog.open()
            onSharedToolsRequested: toolCatalog.open()
            Component.onCompleted: if (visible) Qt.callLater(focusComposer)
        }
    }
    Loader {
        id: connectorPage
        property bool visited: false
        onVisibleChanged: if (visible) visited = true
        active: visited; asynchronous: true
        visible: workbench.page === "connectors"
        x: window.sideWidth + 24; y: 78
        width: window.mainRight - x - 24; height: window.height - y - 18
        sourceComponent: ConnectorsPage { material: window.material }
    }
    Item {
        id: browserPanel; objectName: "browserPanel"
        x: !workbench ? 0 : workbench.browserExpanded ? window.sideWidth : window.mainRight
        width: !workbench ? 0 : workbench.browserExpanded ? window.width - window.sideWidth : window.browserPanelWidth
        height: parent ? parent.height : 0; z: workbench && workbench.browserExpanded ? 5 : 0
        visible: !!workbench && workbench.browserVisible
        Loader {
            anchors.fill: parent
            active: browserPanel.visible && workbench.sideTool === "preview"
            sourceComponent: OutputPreview { material: window.material }
        }
        Loader {
            anchors.fill: parent
            visible: workbench.sideTool === "browser"
            active: workbench.browserLoaded
            sourceComponent: workbench.sagix.enabled ? sagixBrowser : fallbackBrowser
            asynchronous: !workbench.sagix.enabled
        }
        Component { id: sagixBrowser; SagixPane { material: window.material } }
        Component { id: fallbackBrowser; BrowserPane { material: window.material } }
        Item {
            objectName: "officeSideHeader"
            anchors.fill: parent; visible: workbench.sideTool === "office"
            Rectangle { anchors.fill: parent; color: "#151b23" }
            Rectangle { width: 1; height: parent.height; color: "#34404d" }
            SideToolTabs { x: 12; y: 16; material: window.material }
            Row {
                anchors.right: parent.right; anchors.rightMargin: 12; y: 14; spacing: 6
                GlassButton {
                    material: window.material
                    glyph: workbench.browserExpanded ? "panel-left" : "panels-top-left"
                    tip: workbench.browserExpanded ? "恢复侧栏宽度" : "展开办公"
                    onClicked: workbench.toggleBrowserWidth()
                }
                GlassButton { material: window.material; glyph: "chevron-right"; tip: "收起侧栏"; onClicked: workbench.toggleBrowser() }
            }
            Text {
                visible: workbench.page === "office"
                x: 16; y: 76; width: parent.width - 32; wrapMode: Text.Wrap
                text: "办公已在主区域打开。"; color: Theme.textMuted; font.pixelSize: 13
            }
        }
        MouseArea {
            enabled: !workbench.browserExpanded
            x: -4; width: 8; height: parent.height; cursorShape: Qt.SplitHCursor
            property real startX
            property real startWidth
            onPressed: mouse => { startX = mapToItem(window.contentItem, mouse.x, mouse.y).x; startWidth = workbench.browserWidth }
            onPositionChanged: mouse => { if (pressed) workbench.resizeBrowser(startWidth + startX - mapToItem(window.contentItem, mouse.x, mouse.y).x) }
        }
    }
    Popup {
        id: permissionPopup; objectName: "permissionPopup"
        parent: Overlay.overlay; x: 14
        y: Math.max(12, (window.codingVisible ? window.height - 148 : sidebarFooter.y + permissionButton.y) - height - 10)
        width: window.sideWidth - 28; padding: 16; focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: GlassSurface { material: window.material; radius: 18; emphasis: 0.4 }
        contentItem: Column {
            spacing: 10
            Text { text: "运行权限"; color: "#ecf0f4"; font.pixelSize: 15; font.weight: Font.DemiBold }
            Repeater { model: [{key:"sandbox",label:"沙箱运行",hint:"工作区内读写，系统命令关闭"}, {key:"manual",label:"手动批准",hint:"每次工具执行前由你确认"}, {key:"full",label:"完全访问",hint:"不限工作区，保留工具拒绝规则"}]
                Column { required property var modelData; width: parent.width; spacing: 6
                    GlassButton {
                        objectName: "permissionChoice_" + modelData.key
                        material: window.material; width: parent.width; text: modelData.label
                        glyph: modelData.key; illustrated: true; selected: workbench.permission === modelData.key
                        enabled: !controller.busy && !workbench.busy && workbench.approvals.length === 0
                        onClicked: {workbench.setPermission(modelData.key); permissionPopup.close()}
                    }
                    Text { width: parent.width; text: modelData.hint; wrapMode: Text.Wrap; color: Theme.textMuted; font.pixelSize: Theme.captionSize }
                }
            }
            Text { width: parent.width; text: "沙箱采用 revon 工具与路径限制。权限不替代网站登录和连接器授权。"; wrapMode: Text.Wrap; color: Theme.textMuted; font.pixelSize: Theme.captionSize }
        }
    }
    DecisionDialogs {
        id: decisionDialogs; material: window.material; service: workbench.decisions
        approvalsPending: workbench.approvals.length > 0
    }
    // Approval: an opaque card over a scrim (content must not bleed through the
    // command being approved), the risky action as the solid primary, and keys that
    // cannot fire by accident: plain Enter does nothing, Ctrl+Enter approves, Esc denies.
    Rectangle {
        objectName: "approvalScrim"
        visible: workbench.approvals.length > 0
        x: window.sideWidth; y: 0; width: window.mainRight - x; height: window.height
        color: Theme.scrim
        MouseArea { anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.AllButtons; onWheel: wheel => wheel.accepted = true }
    }
    Rectangle {
        id: approvalCard
        objectName: "approvalCard"
        readonly property var reviewData: {
            if (!current || current.source !== "host" || current.title !== "将审查结果发给 Code 修复？") return null
            try {
                const data=JSON.parse(current.detail)
                if (typeof data["审查报告"]==="string" && Array.isArray(data["接收模型"])) return data
            } catch(_) {}
            return null
        }
        readonly property var current: workbench.approvals.length ? workbench.approvals[0] : null
        property bool showingArgs:false
        onCurrentChanged:showingArgs=false
        readonly property bool fileProposal:!!current?.preview
        readonly property bool commandRequest:!!current && /shell_exec|run_check|terminal|命令|终端/.test(current.title)

        visible: current !== null
        x: window.sideWidth + 20; y: 82; width: window.mainRight - x - 20; height: window.height - y - 30
        color: Theme.overlayCard; radius: 20
        border.color: Theme.warningBorder; border.width: 1
        focus: visible
        onVisibleChanged: visible ? Qt.callLater(window.focusApproval) : Qt.callLater(window.focusWorkComposer)
        function resolve(approved) {
            if (current) workbench.resolveApproval(current.id, approved)
        }
        Keys.onEscapePressed: event => { resolve(false); event.accepted = true }
        Keys.onPressed: event => {
            if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && (event.modifiers & Qt.ControlModifier)) {
                resolve(true); event.accepted = true
            }
        }
        ColumnLayout {
            anchors.fill: parent; anchors.margins: 24; spacing: 14
            RowLayout {
                spacing: 10
                Glyph { name: "shield"; ink: Theme.warning; width: 22; height: 22 }
                Text { text:approvalCard.fileProposal?"核对文件修改":approvalCard.commandRequest?"命令执行授权":"等待你批准"; color: Theme.textPrimary; font.pixelSize: 22; font.weight: Font.DemiBold }
                Text {
                    objectName: "approvalQueue"
                    visible: workbench.approvals.length > 1
                    text: "还有 " + (workbench.approvals.length - 1) + " 项"
                    color: Theme.warningText; font.pixelSize: Theme.captionSize
                }
            }
            RowLayout {
                Layout.fillWidth:true
                Text {Layout.fillWidth:true;text:approvalCard.current?.title||"";textFormat:Text.PlainText;color:Theme.textPrimary;font.pixelSize:16;wrapMode:Text.Wrap}
                GlassButton {visible:approvalCard.fileProposal;material:window.material;text:approvalCard.showingArgs?"查看差异":"完整参数";onClicked:approvalCard.showingArgs=!approvalCard.showingArgs}
            }
            CardDiff {
                objectName:"approvalChangeDiff"
                visible:approvalCard.fileProposal && !approvalCard.showingArgs
                patch:approvalCard.current?.preview||""
                Layout.fillWidth:true; Layout.fillHeight:true
            }
            ReviewApprovalBody {
                objectName:"reviewApprovalBody"
                Layout.fillWidth:true; Layout.fillHeight:true
                visible:!!approvalCard.reviewData; summary:approvalCard.reviewData || ({})
            }
            AppScrollView {
                visible:!approvalCard.reviewData && (!approvalCard.fileProposal || approvalCard.showingArgs)
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                background: Rectangle { radius: 12; color: "#0b1017"; border.color: Theme.divider; border.width: 1 }
                TextArea { readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap; color: Theme.textSecondary; font.pixelSize: 13; font.family: "Cascadia Code"; padding: 14; textFormat: TextEdit.PlainText; text: approvalCard.current ? approvalCard.current.detail : ""; background: null }
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 10
                Text { Layout.fillWidth: true; text: "仅批准当前这一次操作  ·  Ctrl+Enter 批准  ·  Esc 拒绝"; color: Theme.textMuted; font.pixelSize: Theme.captionSize; elide: Text.ElideRight }
                GlassButton { objectName: "denyApproval"; material: window.material; implicitHeight: 40; implicitWidth: 112; glyph: "x"; text: "拒绝"; onClicked: approvalCard.resolve(false) }
                GlassButton { objectName: "approveApproval"; material: window.material; implicitHeight: 40; implicitWidth: 132; glyph: "check"; text:approvalCard.fileProposal?"接受并执行":approvalCard.reviewData?"批准并转交":"批准本次"; primary: true; onClicked: approvalCard.resolve(true) }
            }
        }
    }
    Connections {
        target: workbench
        function onPermissionRequested() { permissionPopup.open() }
        function onModelSetupRequested() { onboarding.showSetup() }
        function onModelEditRequested(rowId) { modelEditor.openFor(rowId) }
        function onHistoryRequested(rows) { codingHistory.rows = rows; codingHistory.open() }
    }
    Popup {
        id: codingHistory; property var rows: []
        parent: Overlay.overlay; anchors.centerIn: parent; width: Math.min(600, window.width - 60); height: Math.min(520, window.height - 80)
        modal: true; focus: true; padding: 20
        background: GlassSurface { material: window.material; radius: 20 }
        contentItem: ColumnLayout {
            Text { text: "Coding 对话历史"; color: "#edf1f5"; font.pixelSize: 18 }
            AppListView {
                Layout.fillWidth: true; Layout.fillHeight: true; model: codingHistory.rows; clip: true; spacing: 7
                delegate: GlassButton { required property var modelData; width: ListView.view.rowWidth; material: window.material; text: modelData.stamp + " · " + modelData.label; onClicked: {workbench.codingAction("restore", modelData.path); codingHistory.close()} }
            }
            GlassButton { material: window.material; text: "关闭"; onClicked: codingHistory.close() }
        }
    }
    Popup {
        id: exitPopup; objectName: "exitPopup"; parent: Overlay.overlay
        // Explicit geometry: anchors.centerIn + implicit height left the glass shorter than its content.
        width: 420; height: implicitHeight; padding: 24; modal: true; focus: true
        x: Math.round((parent.width - width) / 2); y: Math.round((parent.height - height) / 2)
        onOpened: keepWorking.forceActiveFocus(Qt.TabFocusReason)
        background: GlassSurface { material: window.material; radius: 20 }
        contentItem: Column {
            spacing: 18
            Text { text: "退出工作台？"; color: "#eef2f6"; font.pixelSize: 20 }
            Text { width: parent.width; text: workbench.hasUnsaved ? "仍有未保存的编辑或设置。退出会丢弃这些改动，并停止正在运行的任务。" : "仍有任务在运行。退出会请求停止当前任务。"; wrapMode: Text.Wrap; color: "#acb8c6"; font.pixelSize: 14 }
            Row { spacing: 10
                // The safe choice holds focus; the irreversible one is marked as danger.
                GlassButton { id: keepWorking; objectName: "keepWorking"; material: window.material; implicitHeight: 40; text: "继续工作"; selected: true; onClicked: exitPopup.close() }
                GlassButton { objectName: "confirmExit"; material: window.material; implicitHeight: 40; text: "确认退出"; danger: true; onClicked: {window.exitConfirmed = true; window.close()} }
            }
        }
    }
    Shortcut { sequence: "Ctrl+N"; enabled: !writerDesk.visible && !aurora.visible && window.chatVisible && !decisionDialogs.opened && !reviseMessage.opened && !onboarding.opened; onActivated: controller.newSession() }
    Shortcut { sequence: "Ctrl+K"; enabled: !aurora.visible && !decisionDialogs.opened && !reviseMessage.opened && !onboarding.opened && !commandPalette.opened; onActivated: window.openPalette("") }
    Shortcut { sequence: "Ctrl+L"; enabled: !aurora.visible && !decisionDialogs.opened && !reviseMessage.opened && !onboarding.opened; onActivated: { if (!window.chatVisible) workbench.navigate("chat"); Qt.callLater(window.focusWorkComposer) } }
    Shortcut { sequence: "Alt+Left"; enabled: !aurora.visible && !window.chatVisible && !decisionDialogs.opened && !onboarding.opened; onActivated: workbench.navigate("chat") }
    CommandPalette {
        id: commandPalette
        parent: Overlay.overlay
        x: Math.round((parent.width - width) / 2); y: Math.round((parent.height - height) / 3)
        width: Math.min(620, window.width - 48)
        height: Math.min(460, window.height - 80)
        material: window.material
        onClosed: if (window.chatVisible && !modelEditor.opened && !rolePicker.opened) window.focusWorkComposer()
    }
    function openPalette(query) {
        commandPalette.items = window.paletteItems()
        commandPalette.open()
        if (query) commandPalette.query = query
    }
    function go(page) {
        if (page === "files") workbench.toggleFiles()
        else workbench.navigate(page)
    }
    // 命令面板条目：每次打开现取（命令 / 页面 / 模型 / 思考强度 / 角色 / 最近对话）。
    function paletteItems() {
        const out = []
        const add = (label, group, icon, run, keywords, hint, iconUrl) => out.push({label: label, group: group, icon: icon, iconUrl: iconUrl || "", run: run, keywords: keywords || "", hint: hint || ""})
        add("新建对话", "命令", "square-pen", () => { workbench.navigate("chat"); controller.newSession() }, "new chat /new", "Ctrl N")
        add("聚焦输入框", "命令", "message-square", () => { workbench.navigate("chat"); Qt.callLater(window.focusWorkComposer) }, "input", "Ctrl L")
        add("筛选对话", "命令", "search", () => { search.forceActiveFocus(); search.selectAll() }, "history session filter")
        add("联网搜索", "命令", "globe", () => searchPanel.open(), "search web /search")
        add("思考强度…", "命令", "gauge", () => effortPicker.open(), "effort reasoning /effort")
        add("切换角色…", "命令", "bot", () => rolePicker.open(), "role template /role")
        if (setup.developer) add("全栈开发师 · 前后端并行", "Code", "git-branch", () => window.openStack("split"), "fullstack frontend backend 前端 后端 开发")
        add("技能 · Skills", "页面", "book-open-check", () => skillsDialog.open(), "技能 skills")
        add(window.label("极光域", "Aurora"), "页面", "aurora", () => aurora.open(), "极光域 贡献 模型 鸣谢 aurora credits contributors")
        add("管理模型", "命令", "settings-2", () => window.openModelEditor(""), "model edit key /models")
        add("添加模型", "命令", "plus", () => onboarding.showSetup(), "model add setup")
        add("切换到 Chat", "命令", "message-square", () => { controller.setConversationMode("chat"); workbench.navigate("chat") }, "mode chat")
        add("切换到 Work", "命令", "briefcase-business", () => { controller.setConversationMode("work"); workbench.navigate("chat") }, "mode work")
        add("壁纸", "命令", "image", () => wallpaperSettings.open(), "wallpaper background")
        add("桌面宠物…", "命令", "sparkles", () => petSettings.open(), "pet desktop 宠物")
        add(workbench.pets.enabled ? "隐藏桌面宠物" : "显示桌面宠物", "命令", "sparkles", () => workbench.pets.toggle(), "pet toggle show hide 宠物")
        add("事前规划与外观", "命令", "sliders-horizontal", () => options.open(), "planning glass appearance 规划")
        if (!controller.busy && !workbench.busy)
            add("任务决策", "命令", "list-checks", () => decisionDialogs.showModes(), "decision 自主 用户 提问")
        add("桌面设置", "命令", "settings-2", () => settings.open(), "gateway connection settings 连接与外观 通知 唤醒")
        add("重新运行首次引导", "命令", "sparkles", () => onboarding.showGuide(), "welcome guide onboarding language")
        const pages = [["task", "任务", "list-checks"], ["files", "文件与项目", "folder"], ["tools", "工具与插件", "blocks"],
                       ["config", "模型与配置", "cpu"], ["agents", "Agents", "network"], ["knowledge", "知识库", "library-big"],
                       ["schedules", "定时任务", "calendar-clock"], ["connectors", "连接器", "cable"], ["preview", "代码预览", "file-code"],
                       ["computer", "电脑操作", "mouse-pointer-2"], ["development", "Coding", "code"], ["evolution", "演化", "sparkles"]]
        if (!window.conversationOnly) pages.push(["office", "办公", "office"])
        for (const page of pages)
            if (setup.developer || (page[0] !== "development" && page[0] !== "evolution"))
                add("打开 " + page[1], "页面", page[2], () => window.go(page[0]), page[0])
        for (const model of controller.models)
            add(window.modelTitle(model), "模型", "box", () => controller.setModel(model), "model 模型 " + (controller.routeProviders[model] || ""), [controller.model === model ? "当前模型" : "", controller.routeProviders[model]].filter(Boolean).join(" · "), window.modelIcon(model))
        for (const level of controller.reasoningLevels)
            add("思考强度：" + effortPicker.labels[level], "思考", "gauge", () => controller.setReasoning(level), "effort " + level, controller.reasoning === level ? "当前" : "思考")
        add("角色：通用助手", "角色", "bot", () => controller.templates.select(""), "role general")
        for (const role of controller.templates.rows)
            add("角色：" + role.name, "角色", role.icon, () => controller.templates.select(role.id), "role " + role.id, role.active ? "当前" : "角色")
        for (let i = 0; i < Math.min(40, controller.sessions.rowCount()); ++i) {
            const index = controller.sessions.index(i, 0)
            const sid = controller.sessions.data(index, 256), title = controller.sessions.data(index, 257), when = controller.sessions.data(index, 258)
            add(title || "未命名对话", "对话", "message-square", () => { workbench.navigate("chat"); controller.selectSession(sid) }, "session", when)
        }
        return out
    }
    Shortcut { sequence: "Escape"; enabled: !window.officeShowing && !aurora.visible && controller.busy && !decisionDialogs.opened && workbench.approvals.length === 0 && !options.opened && !settings.opened && !wallpaperSettings.opened && !petSettings.opened && !searchPanel.opened && !modelMenu.opened && !effortPicker.opened && !modelEditor.opened && !onboarding.opened && !localToolSetup.opened && !mediaModels.opened && !toolCatalog.opened && !skillsDialog.opened; onActivated: controller.stop() }
    Connections {
        target: controller
        function onDraftChanged() { if (editor.text !== controller.draft) editor.text = controller.draft }
        function onCommandRequested(action, argument) {
            if (action === "palette") window.openPalette("")
            else if (action === "models" && controller.canSelectModel) modelMenu.open()
            else if (action === "roles") rolePicker.open()
            else if (action === "search") searchPanel.open()
            else if (action === "navigate") window.go(argument)
            else if (action === "task") {
                workbench.navigate("task")
                if (argument) Qt.callLater(() => workbench.formValues("task", {prompt: argument}))
            }
        }
        function onFocusComposer() { window.focusWorkComposer(); window.followTail = true; messages.positionViewAtEnd() }
        function onStreamAdvanced() { if (messages.presented && window.followTail) Qt.callLater(messages.followLatest) }
    }
    Component.onCompleted: {
        if (setup.needsGuide && (typeof smokeMode === "undefined" || !smokeMode)) onboarding.showGuide()
        else focusWorkComposer()
        Qt.callLater(refreshBackdrop)
        Qt.callLater(controller.refreshConnection)
    }
}
