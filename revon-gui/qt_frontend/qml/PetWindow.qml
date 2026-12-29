import QtQuick
import QtQuick.Controls
import QtQuick.Window

// 桌面宠物：无边框、透明、置顶的小窗口。可拖动并记住位置，点击聊两句（无聊天服务时打开 revon），
// 随 Agent 状态思考 / 开心 / 担心。空闲时只有低频定时器（眨眼、闲逛、入睡），
// 减少动态效果时不走动、不播放帧动画，窗口隐藏时所有定时器暂停。
Window {
    id: pet
    objectName: "petWindow"
    required property var pets
    required property var host
    required property bool reduced
    property var petChat: null
    property bool chatOpen: false
    property bool previewOnly: false
    readonly property bool isFox: !!(info.motion && info.motion.idle)
    readonly property var fox: foxSlot.item
    readonly property bool miniActive: !!fox && fox.mini.active
    property var landingPosition: null
    function saveLanding() {
        if (!landingPosition || !pets) return
        const point=landingPosition
        landingPosition=null
        pets.savePosition(point.x,point.y)
    }
    onMiniActiveChanged: if (!miniActive) saveLanding()
    Component.onDestruction: saveLanding()
    readonly property bool miniGestures: !!fox && fox.morph && !chatOpen
    readonly property bool menuOpen: menu.visible
    readonly property bool interacting: drag.pressed || clickClock.running || menuOpen
    property point savedAnchor: Qt.point(0,0)
    readonly property bool snooze: isFox && !!fox && fox.snoozing
    signal previewRequested()
    function area() { return pets.workArea(x+width/2,y+height/2) }
    function fit(px,py) {
        const r=pets.workArea(px+width/2,py+height/2)
        x=Math.max(r.left,Math.min(px,r.right-width))
        y=Math.max(r.top,Math.min(py,r.bottom-height))
    }
    property string actionFlash: ""
    property string pressRegion: "head"
    property int clickCount: 0
    property string chatter: ""
    signal settingsRequested()

    readonly property var info: pets.current
    readonly property int artW: info.width || 96
    readonly property int artH: info.height || 96
    readonly property int bubbleSpace: isFox ? 48 : 34
    // idle / walk / sleep：宠物自己的活动；Agent 情绪优先（映射见 pets.animation_state）。
    property string ambient: "idle"
    property bool blinking: false
    property int walkDirection: 1
    property int walkLeft: 0
    readonly property string animState: pets.animationState(pets.mood, ambient)
    readonly property string artState: blinking && animState === "idle" ? "sleep" : animState
    readonly property var art: info.states ? info.states[artState] : null
    // 交互姿态（pet.json interactions）：拎起 > 动作闪现 > 状态图。
    readonly property var acts: info.interactions || ({})
    readonly property bool held: drag.pressed && drag.moved
    readonly property var flashArt: actionFlash && acts[actionFlash]
        ? { "source": acts[actionFlash], "kind": "image", "frames": 1, "fps": 1, "columns": 1 } : null
    readonly property var heldArt: held && acts.pickup
        ? { "source": acts.pickup, "kind": "image", "frames": 1, "fps": 1, "columns": 1 } : null
    readonly property var shownArt: heldArt || flashArt || art
    readonly property bool live: visible && visibility !== Window.Minimized && visibility !== Window.Hidden
    readonly property bool moving: live && !reduced
    readonly property bool mirrored: ambient === "walk" && animState === "walk"
                                     && (walkDirection < 0) === (info.facing !== "left")
    // 可选的表情脸（pet.json 的 faces）：思考 / 开心 / 担心 / 睡觉时在身旁弹出，空闲和走路时不显示。
    readonly property var faces: info.faces || ({})
    readonly property int faceSpace: Object.keys(faces).length ? 68 : 0
    readonly property string face: animState !== "idle" && animState !== "walk" ? (faces[animState] || "") : ""

    readonly property int chatW: 302
    readonly property int chatH: chatOpen && petChat ? 200 : 0
    width: Math.max(artW + 24 + faceSpace, chatH ? chatW + 24 : 0)
    height: artH + bubbleSpace + chatH
    color: "transparent"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.NoDropShadowWindowHint
    transientParent: null
    title: info.name || "桌面宠物"

    function place() {
        const screens = Qt.application.screens
        let px = pets.posX, py = pets.posY, onScreen = false
        if (pets.hasPosition)
            for (let i = 0; i < screens.length; ++i) {
                const s = screens[i], cx = px + width / 2, cy = py + height / 2
                if (cx >= s.virtualX && cx < s.virtualX + s.width && cy >= s.virtualY && cy < s.virtualY + s.height)
                    onScreen = true
            }
        if (!onScreen) {
            const s = screens.length ? screens[0] : { virtualX: 0, virtualY: 0, width: 1280, height: 800 }
            px = s.virtualX + s.width - width - 48
            py = s.virtualY + s.height - height - 96
        }
        fit(px,py)
    }
    function showContextMenu(anchor, pos) {
        if (!live || held) return
        clickClock.stop()
        clickCount=0
        holdClock.stop()
        if (ambient==="walk" || (fox && fox.mini.phase==="walk")) stopWalking()
        menu.showAt(anchor,pos)
    }
    function closeCompanion() {
        // Disabling the companion may unload this window and its menu. Wait
        // for the triggering input event to finish before destroying either.
        const model=pets
        Qt.callLater(function(){ if (model && model.enabled) model.setEnabled(false) })
    }
    onClosing: {
        saveLanding()
        if (!previewOnly) closeCompanion()
    }
    Shortcut {
        sequence: "Alt+F4"
        enabled: pet.live && !menu.visible
        context: Qt.WindowShortcut
        onActivated: pet.closeCompanion()
    }
    Shortcut {
        sequences: ["Shift+F10","Menu"]
        context: Qt.WindowShortcut
        enabled: pet.live && !pet.chatOpen && !menu.visible
        onActivated: pet.showContextMenu(body,Qt.point(body.width/2,body.height/2))
    }
    function activateHost() {
        if (previewOnly) { previewRequested(); return }
        if (host.visibility === Window.Minimized || !host.visible) host.showNormal()
        host.raise()
        host.requestActivate()
    }
    function toggleChat() {
        if (!petChat) return
        chatOpen = !chatOpen
        if (chatOpen) {
            if (!petChat.reply) petChat.refreshGreeting()
            if (!(flags & Qt.WindowDoesNotAcceptFocus)) pet.requestActivate()
            Qt.callLater(() => chatInput.forceActiveFocus())
        }
    }
    function wake() {
        if (isFox) { if (fox) fox.attend(); return }
        if (ambient === "sleep") {
            ambient = "idle"
            if (acts.greet) { actionFlash = "greet"; flashEnd.restart() }
        }
        drowsy.restart()
    }
    function triggerAction(name) {
        if (isFox && fox) {
            const aliases = {celebrate:"jump", belly:"turn", feed:"find"}
            fox.ask(aliases[name] || name)
            return
        }
        if (!acts[name]) return
        actionFlash = name
        flashEnd.restart()
        stopWalking()
        wake()
        if (name === "celebrate" && moving) hop.restart()
    }
    function stopWalking() {
        if (isFox && fox) { fox.interrupt(); return }
        if (ambient === "walk") {
            ambient = "idle"
            pets.savePosition(x, y)
        }
        walker.stop()
    }

    onAnimStateChanged: {
        frame.index = 0
        if (!isFox && animState === "happy" && moving) hop.restart()
        if (!isFox && pets.mood) Qt.callLater(wake)
    }
    onReducedChanged: if (reduced) stopWalking()
    onChatOpenChanged: {
        if (!petChat) return
        if (chatOpen) {
            stopWalking()
            savedAnchor=Qt.point(pet.x,pet.y)
        }
        layoutPosition.restart()
    }
    // A pack switch can be followed immediately by closing the pet. Keep
    // deferred geometry work owned by the window, so it cannot outlive it.
    Timer {
        id: layoutPosition
        property bool packChange: false
        interval: 0
        onTriggered: {
            if (pet.live && pet.pets.enabled) {
                if (packChange) pet.place()
                else pet.fit(pet.savedAnchor.x, pet.savedAnchor.y - pet.chatH)
            }
            packChange = false
        }
    }
    onLiveChanged: if (!live) {
        saveLanding()
        layoutPosition.stop()
        if (menuOpen) menu.dismiss()
        holdClock.stop(); clickClock.stop(); clickCount=0
        stopWalking()
    }
    Component.onCompleted: place()
    property string activePack: ""
    property string activeOutfit: ""
    onInfoChanged: {
        const outfit=info.outfit || ""
        if (activeOutfit!==outfit || activePack!==info.id) saveLanding()
        if (activeOutfit!==outfit) {
            // The last tap belongs to the previous outfit. A lingering
            // multi-tap timer also holds the walking controller locked.
            clickClock.stop()
            clickCount=0
            holdClock.stop()
            activeOutfit=outfit
        }
        if (activePack===info.id) return
        if (activePack) {
            clickClock.stop()
            clickCount=0
            flashEnd.stop()
            actionFlash=""
            blinking=false
            chatter=""
            ambient="idle"
            chatOpen=false
            chatInput.text=""
            hop.stop()
            shake.stop()
            jitter.x=0
            layoutPosition.packChange = true
            layoutPosition.restart()
        }
        activePack=info.id || ""
    }

    // ------------------------------------------------------------ ambient clock

    // 眨眼：借用睡眠帧（闭眼）停留 150 ms。
    Timer {
        id: blinkClock
        interval: 3200 + Math.random() * 3000
        repeat: true
        running: !pet.isFox && pet.moving && pet.animState === "idle"
        onTriggered: { pet.blinking = true; blinkEnd.start(); interval = 3200 + Math.random() * 3000 }
    }
    Timer { id: blinkEnd; interval: 150; onTriggered: pet.blinking = false }

    // 交互姿态闪现约 1.5 秒后回到状态图。
    Timer { id: flashEnd; interval: 1500; onTriggered: pet.actionFlash = "" }
    // 雪狐单击头部立刻回应，身体单击留给聊天。计时器只分派尚未响应的手势。
    Timer {
        id: clickClock
        // A head tap reacts immediately. It has a longer chaining window
        // without adding any latency to body taps, chat or other pets.
        interval: pet.isFox && pet.pressRegion==="pat" ? 500 : 280
        onTriggered: {
            const n = pet.clickCount
            pet.clickCount = 0
            if (drag.responded) { drag.responded=false;return }
            if (n >= 3) pet.triggerAction("celebrate")
            else if (n === 2) pet.triggerAction(pet.pressRegion === "head" ? "pat" : pet.pressRegion)
            else if (n===1 && drag.brushedTail && pet.fox?.lunar &&
                     !pet.chatOpen && pet.fox.festival.supports("gift")) pet.fox.ask("gift")
            else if (pet.previewOnly) pet.previewRequested()
            else if (pet.petChat) pet.toggleChat()
            else pet.activateHost()
        }
    }
    // 待机时每 5–8 分钟冒一句闲聊（台词来自宠物包 lines.json）。
    Timer {
        id: chatterClock
        objectName: "chatterClock"
        interval: 300000 + Math.random() * 180000
        repeat: true
        running: pet.live && !pet.miniActive && pet.animState === "idle" && !pet.chatOpen && !pet.actionFlash
        onTriggered: {
            interval = 300000 + Math.random() * 180000
            const pool = pet.petChat ? pet.petChat.idleLines : []
            if (pool.length) {
                pet.chatter = pool[Math.floor(Math.random() * pool.length)]
                chatterHide.restart()
            }
        }
    }
    Timer { id: chatterHide; interval: 6000; onTriggered: pet.chatter = "" }

    // 空闲一会儿后在屏幕底部横向走几步。
    Timer {
        id: wander
        interval: 22000 + Math.random() * 26000
        repeat: true
        running: !pet.isFox && pet.moving && pet.animState === "idle" && !pet.interacting && !pet.chatOpen
        onTriggered: {
            interval = 22000 + Math.random() * 26000
            const s = pet.screen
            const minX = s ? s.virtualX : 0, maxX = s ? s.virtualX + s.width - pet.width : pet.x
            pet.walkDirection = pet.x - 140 < minX ? 1 : pet.x + 140 > maxX ? -1 : (Math.random() < 0.5 ? -1 : 1)
            pet.walkLeft = 50 + Math.floor(Math.random() * 60)
            pet.ambient = "walk"
            walker.start()
        }
    }
    Timer {
        id: walker
        interval: 33
        repeat: true
        running: false
        onTriggered: {
            const s = pet.screen
            const next = pet.x + pet.walkDirection * 2
            if (!pet.moving || pet.walkLeft <= 0 || pet.animState !== "walk"
                    || (s && (next < s.virtualX || next + pet.width > s.virtualX + s.width))) {
                pet.stopWalking()
                return
            }
            pet.x = next
            pet.walkLeft -= 1
        }
    }
    // 久无动静就睡着；Agent 有动静或被点击时醒来。
    Timer {
        id: drowsy
        interval: 180000
        running: !pet.isFox && pet.live && pet.animState === "idle" && !pet.chatOpen
        onTriggered: if (!pets.mood) pet.ambient = "sleep"
    }
    // 精灵图翻帧（只在当前状态确有多帧且允许动效时运行）。
    Timer {
        id: frame
        property int index: 0
        interval: Math.max(33, 1000 / Math.max(1, pet.shownArt ? pet.shownArt.fps : 1))
        repeat: true
        running: !pet.isFox && pet.moving && !!pet.shownArt && pet.shownArt.kind === "sheet" && pet.shownArt.frames > 1
        onTriggered: index = (index + 1) % pet.art.frames
        onRunningChanged: if (!running) index = 0
    }
    // 气泡里的小动画：思考时的点、睡觉时的 Z，2–3 fps。
    Timer {
        id: bubbleClock
        property int tick: 0
        interval: pet.animState === "sleep" ? 900 : 380
        repeat: true
        running: pet.moving && (pet.animState === "think" || pet.animState === "sleep")
        onTriggered: tick = (tick + 1) % 3
    }
    // 担心时每隔一会儿抖一下，而不是一直抖。
    Timer {
        interval: 2600
        repeat: true
        running: !pet.isFox && pet.moving && pet.animState === "worried"
        triggeredOnStart: true
        onTriggered: shake.restart()
    }

    // ------------------------------------------------------------------- body

    Item {
        id: body
        objectName: "petBody"
        width: pet.artW; height: pet.artH
        x: 12 + pet.faceSpace; y: pet.bubbleSpace + pet.chatH
        transform: [
            Scale { origin.x: body.width / 2; xScale: !pet.isFox && pet.mirrored ? -1 : 1 },
            Translate { id: jitter }
        ]

        Loader {
            id: foxSlot
            objectName: "auroraLoader"
            property var ownerWindow: pet
            anchors.fill: parent
            active: pet.isFox
            sourceComponent: AuroraCompanion { pet:foxSlot.ownerWindow }
        }
        Image {
            objectName: "petStill"
            anchors.fill: parent
            visible: !pet.isFox && !!pet.shownArt && pet.shownArt.kind === "image"
            source: visible ? pet.shownArt.source : ""
            sourceSize: Qt.size(pet.artW, pet.artH)
            fillMode: Image.PreserveAspectFit
            smooth: pet.info.smooth !== false
            cache: true
        }
        AnimatedImage {
            objectName: "petAnimated"
            anchors.fill: parent
            visible: !pet.isFox && !!pet.shownArt && pet.shownArt.kind === "animated"
            source: visible ? pet.shownArt.source : ""
            playing: visible && pet.moving
            fillMode: Image.PreserveAspectFit
            smooth: pet.info.smooth !== false
        }
        Item {
            anchors.fill: parent
            clip: true
            visible: !pet.isFox && !!pet.shownArt && pet.shownArt.kind === "sheet"
            Image {
                objectName: "petSheet"
                readonly property int columns: pet.shownArt && pet.shownArt.kind === "sheet" ? pet.shownArt.columns : 1
                readonly property int rows: pet.shownArt && pet.shownArt.kind === "sheet" ? Math.ceil(pet.shownArt.frames / columns) : 1
                source: parent.visible ? pet.shownArt.source : ""
                width: pet.artW * columns; height: pet.artH * rows
                sourceSize: Qt.size(width, height)
                x: -(frame.index % columns) * pet.artW
                y: -Math.floor(frame.index / columns) * pet.artH
                smooth: pet.info.smooth !== false
                cache: true
            }
        }
        SequentialAnimation {
            id: hop
            loops: 2
            NumberAnimation { target: body; property: "y"; to: pet.bubbleSpace + pet.chatH - 14; duration: 170; easing.type: Easing.OutQuad }
            NumberAnimation { target: body; property: "y"; to: pet.bubbleSpace + pet.chatH; duration: 190; easing.type: Easing.InQuad }
        }
        SequentialAnimation {
            id: shake
            NumberAnimation { target: jitter; property: "x"; to: -3; duration: 50 }
            NumberAnimation { target: jitter; property: "x"; to: 3; duration: 70 }
            NumberAnimation { target: jitter; property: "x"; to: -2; duration: 70 }
            NumberAnimation { target: jitter; property: "x"; to: 0; duration: 50 }
        }
    }

    // ------------------------------------------------------------- the bubble

    Rectangle {
        id: bubble
        objectName: "petBubble"
        readonly property string mark: pet.animState === "think" ? ["·", "··", "···"][bubbleClock.tick]
                                       : pet.animState === "sleep" ? ["z", "z Z", "z Z z"][bubbleClock.tick]
                                       : pet.animState === "worried" ? "!"
                                       : pet.animState === "happy" ? "✓" : ""
        visible: !pet.miniActive && !!mark && !pet.face && !pet.chatOpen && !pet.chatter
        anchors.horizontalCenter: body.horizontalCenter
        anchors.horizontalCenterOffset: pet.artW * 0.22
        y: pet.snooze ? pet.bubbleSpace+pet.artH*.32 : pet.isFox && pet.animState==="think" ? pet.bubbleSpace+32 : 2
        width: Math.max(28, label.implicitWidth + 16); height: 24; radius: 12
        color: pet.isFox ? "#ee18283f" : pet.animState === "worried" ? "#f5ffe2b0" : "#f2f7f9fb"
        border.color: pet.animState === "worried" ? "#d49a2a" : "#7f8c99"
        border.width: 1
        Text {
            id: label
            anchors.centerIn: parent
            text: bubble.mark
            color: pet.isFox ? pet.animState === "worried" ? "#ffc47c" : "#bcfff3" : pet.animState === "worried" ? "#8a4f00" : pet.animState === "happy" ? "#1d7a46" : "#33404c"
            font.pixelSize: 13; font.weight: Font.DemiBold
        }
    }

    Rectangle {
        objectName: "petChatter"
        visible: pet.chatter !== "" && !pet.chatOpen
        anchors.horizontalCenter: body.horizontalCenter
        y: 2; width: 224; height: chatterLabel.implicitHeight + 12; radius: 10
        color: "#f2f7f9fb"; border.color: "#7f8c99"; border.width: 1
        Text {
            id: chatterLabel
            anchors.centerIn: parent
            width: parent.width - 16
            text: pet.chatter
            wrapMode: Text.Wrap; font.pixelSize: 11; color: "#33404c"
            textFormat: Text.PlainText
        }
    }

    Rectangle {
        objectName: "petFace"
        visible: !!pet.face
        x: 4; y: pet.bubbleSpace + 8
        width: 62; height: 62; radius: 16
        color: "#f7fafc"; border.color: pet.animState === "worried" ? "#d49a2a" : "#8c9aa8"; border.width: 1.5
        Image {
            anchors.fill: parent; anchors.margins: 3
            source: pet.face
            sourceSize: Qt.size(112, 112)
            fillMode: Image.PreserveAspectFit
            smooth: true
        }
    }

    // ------------------------------------------------------------- pet chat

    Rectangle {
        id: chatPanel
        objectName: "petChatPanel"
        visible: pet.chatH > 0
        x: 12; y: 3
        width: pet.chatW; height: 188; radius: 19
        border.width:1; border.color:"#626985b6"
        gradient: Gradient {
            GradientStop { position:0; color:"#fa202b43" }
            GradientStop { position:1; color:"#fc101925" }
        }
        Text {
            x:14; y:10; text:"✦"; font.pixelSize:18; color:"#87f5e0"
        }
        Text {
            x:37; y:13; width:parent.width-82
            text: (pet.info.name || "桌面宠物")
            color:Theme.textPrimary; font.pixelSize:13; font.weight:Font.DemiBold
            textFormat:Text.PlainText; elide: Text.ElideRight
        }
        ToolButton {
            objectName:"petChatClose"; Accessible.name:"收起对话"
            width:36; height:36; anchors.right:parent.right; anchors.rightMargin:5; y:2
            contentItem: Text { text:"×"; font.pixelSize:21; color:Theme.textSecondary; horizontalAlignment:Text.AlignHCenter; verticalAlignment:Text.AlignVCenter }
            background:Rectangle { radius:12; color:parent.hovered?"#20ffffff":"transparent" }
            onClicked:pet.toggleChat()
        }
        AppScrollView {
            id: replies
            x:14;y:43;width:parent.width-28; height:85
            contentWidth:availableWidth;clip:true
            TextEdit {
                id: chatReply; objectName:"petChatReply"
                width: replies.availableWidth-8
                text: pet.petChat ? (pet.petChat.error || pet.petChat.reply ||
                      (pet.petChat.busy ? "正在想…" : pet.petChat.greeting)) : ""
                color: pet.petChat && pet.petChat.error ? "#ffadab" : Theme.textBody
                font.pixelSize:14;wrapMode:TextEdit.Wrap;selectByMouse:true;readOnly:true
                textFormat: TextEdit.PlainText
                onContentHeightChanged: if (pet.petChat && pet.petChat.busy)
                    replies.contentItem.contentY=Math.max(0,contentHeight-replies.height)
            }
        }
        TextField {
            id: chatInput
            objectName: "petChatInput"
            x:12; y:137; width:parent.width-92; height:39
            placeholderText: pet.petChat && pet.petChat.busy ? "正在回复…" : "和她说点什么…"
            color:Theme.textPrimary;placeholderTextColor:Theme.textMuted;leftPadding:11
            font.pixelSize:13;selectByMouse:true
            background:Rectangle {radius:11;color:"#d30b1322";border.color:chatInput.activeFocus?"#72d8de":"#4b5e78"}
            enabled: !!pet.petChat && !pet.petChat.busy
            onAccepted: if (enabled && !inputMethodComposing && text.trim()) chatSend.clicked()
        }
        Button {
            id: chatSend
            objectName: "petChatSend"
            x:parent.width-72; y:137; width:60; height:39
            text: pet.petChat && pet.petChat.busy ? "停止" : "发送"
            contentItem: Text { text:chatSend.text; color:"#f4faff";font.pixelSize:13;font.weight:Font.DemiBold;horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter }
            background:Rectangle {radius:11; color:chatSend.down?"#2f516c":chatSend.hovered?"#4c74ab":"#395b92";border.color:"#698ac7"}
            onClicked: {
                if (!pet.petChat) return
                if (pet.petChat.busy) { pet.petChat.stop(); return }
                const message = chatInput.text
                if (!message.trim()) return
                chatInput.text=""
                pet.petChat.send(message)
            }
        }
    }
    Shortcut {
        sequence: "Escape"
        enabled: pet.chatOpen && !menu.visible
        context: Qt.WindowShortcut
        onActivated: pet.chatOpen = false
    }

    // ------------------------------------------------------------ interaction

    MouseArea {
        id: drag
        objectName: "petMouse"
        anchors.fill: body
        // Include the ears above the standing bounds at the top of a jump.
        anchors.topMargin: pet.fox && pet.fox.articulated ? -44 : 0
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        hoverEnabled: pet.isFox
        property bool wokeUp: false
        property bool stoppedLantern:false
        property bool brushedTail:false
        property bool responded: false
        property double lastUp: 0
        property point lastGlobal
        property double lastTime: 0
        function beginCarry() {
            if (moved || !(pressedButtons & Qt.LeftButton)) return
            holdClock.stop()
            clickClock.stop()
            pet.clickCount=0
            responded=false
            moved=true
            if (pet.miniGestures) pet.fox.miniAction("pickup",true)
        }
        Timer {
            id:holdClock;interval:330
            onTriggered:if (pet.miniGestures && !drag.wokeUp) drag.beginCarry()
        }
        cursorShape: moved ? Qt.ClosedHandCursor : Qt.PointingHandCursor
        Accessible.role: Accessible.Button
        Accessible.name: (pet.info.name || "桌面宠物") + (pet.isFox ? "，单击头部摸头，点击身体" : "，点击")
                         + (pet.previewOnly ? "收放面板" : pet.petChat ? "聊天" : "打开 Revon") + "，拖动可移动"
        property point pressAt
        property point origin
        property bool moved: false
        onPressed: mouse => {
            if (mouse.button === Qt.RightButton) {
                clickClock.stop()
                pet.clickCount=0
                if (pet.ambient==="walk") pet.stopWalking()
                return
            }
            const here=mapToGlobal(mouse.x,mouse.y)
            const distance=Math.hypot(here.x-pressAt.x,here.y-pressAt.y)
            pressAt=here
            lastGlobal=pressAt
            lastTime=Date.now()
            clickClock.stop()
            if (pet.miniGestures) holdClock.restart()
            origin = Qt.point(pet.x, pet.y)
            moved = false
            wokeUp=pet.isFox && pet.ambient==="sleep"
            stoppedLantern=!!pet.fox?.festival.lantern
            brushedTail=false
            // Sample before wake() can replace the pose or lower a raised head.
            const point = mapToItem(body,mouse.x,mouse.y)
            let region = pet.fox ? pet.fox.contactRegion(point.x,point.y)
                : mouse.y < body.height * 0.45 ? "head" : mouse.y > body.height * 0.75 ? "tail" : "belly"
            // A pop or a nod moves the art underneath a stationary pointer.
            // Count a burst at the same spot against the first hit. A fresh
            // position must not promote an unrelated gesture.
            if (pet.isFox && pet.clickCount) {
                const head=pet.pressRegion==="pat"
                const limit=head ? 4 : 3
                const radius=head && region==="pat" ? 42 : 12
                if (lastTime-lastUp>clickClock.interval || lastTime<lastUp ||
                        pet.clickCount>=limit || distance>radius) pet.clickCount=0
                else if (distance<=5) region=pet.pressRegion
                else if (region!==pet.pressRegion) pet.clickCount=0
            }
            pet.pressRegion=region
            if (pet.fox?.lunar && !pet.miniActive && !pet.fox.festival.showing) {
                const side=point.x/body.width
                brushedTail=region==="tail" && (side<.305 || (pet.fox.action==="tail" && side>.69))
            }
            responded=false
            // The next click can promote the reaction already in progress.
            const repeatPat=pet.fox && pet.clickCount>0 && region==="pat" && pet.fox.action==="pat"
            if (!repeatPat && !(pet.miniGestures && pet.miniActive && pet.fox.mini.canChain)) {
                pet.stopWalking()
                pet.wake()
            }
        }
        onPositionChanged: mouse => {
            if (!(pressedButtons & Qt.LeftButton)) {
                if (pet.fox) pet.fox.lookAt(mouse.x,mouse.y)
                return
            }
            const at = mapToGlobal(mouse.x, mouse.y)
            const dx = at.x - pressAt.x, dy = at.y - pressAt.y
            if (!moved && Math.abs(dx) + Math.abs(dy) > 4) beginCarry()
            if (moved) {
                const now=Date.now()
                if (pet.miniActive) pet.fox.mini.tug(at.x-lastGlobal.x,at.y-lastGlobal.y,(now-lastTime)/1000)
                else if (pet.fox) pet.fox.pull(at.x-lastGlobal.x,(now-lastTime)/1000)
                lastGlobal=at; lastTime=now
                pet.x=origin.x+dx; pet.y=origin.y+dy
            }
        }
        onCanceled: {
            holdClock.stop();clickClock.stop();pet.clickCount=0
            if (moved && pet.miniActive) pet.fox.mini.drop()
            moved=false
        }
        onReleased: mouse => {
            if (mouse.button === Qt.RightButton) {
                pet.showContextMenu(drag,Qt.point(mouse.x,mouse.y))
                return
            }
            if (mouse.button !== Qt.LeftButton) return
            holdClock.stop()
            if (moved) {
                // MouseArea.pressed stays true until the release handler returns.
                // Drop ownership before asking the sequencer for the landing pose.
                moved = false
                pet.fit(pet.x,pet.y)
                if (pet.chatOpen) pet.savedAnchor=Qt.point(pet.x,pet.y+200)
                // Keep the actual release point. Persist it after the lunar
                // landing so a slow filesystem cannot interrupt the fall.
                const target=Qt.point(pet.x,pet.y+pet.chatH)
                if (pet.miniActive && pet.fox.mini.realGrab && pet.fox.mini.redPackets)
                    pet.landingPosition=target
                else pets.savePosition(target.x,target.y)
                if (pet.fox) pet.fox.roamOrigin = pet.x
                if (pet.miniActive && pet.fox.mini.realGrab) pet.fox.mini.drop()
                else if (pet.fox && !pet.chatOpen) pet.fox.play("land")
                else if (!pet.isFox && pet.moving) hop.restart()
            } else if (stoppedLantern) {
                stoppedLantern=false
                pet.clickCount=0
                responded=false
            } else if (wokeUp && pet.fox && pet.pressRegion!=="pat") {
                pet.fox.play("wake")
            } else {
                lastUp=Date.now()
                pet.clickCount += 1
                if (pet.fox && pet.pressRegion==="pat") {
                    // Head taps have their own sequence. Consume every level,
                    // including the fourth when automatic shrinking is off.
                    pet.fox.pat(mapToItem(body,mouse.x,mouse.y).x,pet.clickCount)
                    responded=true
                } else if (pet.miniGestures && pet.clickCount>=2) {
                    const gesture=pet.clickCount>=3 ? "joy" : pet.pressRegion==="tail" ? "tickle" : "wink"
                    responded=pet.fox.miniAction(gesture,false)
                }
                clickClock.restart()
            }
            moved = false
        }
    }

    WheelHandler {
        objectName: "petWheel"
        target: body
        property int accumulated:0
        onWheel: event => {
            if (!pet.fox) { pet.triggerAction("pat"); return }
            clickClock.stop()
            pet.clickCount=0
            if (pet.chatOpen || pet.held) { event.accepted=false;return }
            accumulated+=event.angleDelta.y || event.pixelDelta.y*3
            if (Math.abs(accumulated)>=120) {
                pet.fox.inspect(accumulated)
                accumulated%=120
            }
            event.accepted=true
        }
    }

    PetContextMenu {
        id: menu
        owner: pet
    }
}
