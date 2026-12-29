import QtQuick
import QtQuick.Window
import QtQuick.Dialogs
import QtWebEngine
import QtWebChannel

Item {
    id: page
    clip: true
    property string currentWorkspace: workbench.workspace
    property bool ready: false
    property bool deckOpen: false
    property bool projecting: false
    property bool inPlace: false
    property string pendingDocument: ""
    // Keep navigation in the host. WebEngine can lose the entire DOM on a renderer restart.
    property string documentId: ""
    property int section: 1
    property string projectedSlide: ""
    property string loadError: ""
    property int crashRetries: 0
    property int priorVisibility: Window.Windowed
    property bool needsReload: false
    property int editorGeneration: 0
    property bool importingFile: false
    property bool readingFile: false
    onEditorGenerationChanged: {
        importingFile = false
        readingFile = false
    }

    function importLocal(fileUrl) {
        if (importingFile || readingFile || !ready || projecting) return
        importingFile = true
        bridge.importing()
        if (workbench.office.submitImport) {
            workbench.office.submitImport(editorGeneration + ":import", fileUrl)
        } else {
            const result = workbench.office.importSelected(fileUrl)
            importingFile = false
            bridge.imported(result)
        }
    }

    function reloadEditor() {
        needsReload = false
        loadError = ""
        ready = false
        loadWatchdog.restart()
        if (view) {
            if (view.url.toString() === page.editorUrl.toString()) view.reloadAndBypassCache()
            else view.url = page.editorUrl
        }
    }

    function failLoad(message) {
        loadWatchdog.stop()
        retry.stop()
        needsReload = false
        ready = false
        project(false)
        loadError = message
    }

    function openPending() {
        if (!pendingDocument || projecting || !ready || !visible) return
        const id = pendingDocument
        pendingDocument = ""
        bridge.openDocument(id)
    }

    function project(active) {
        const win = page.Window.window
        if (!win) return
        if (active) {
            if (!deckOpen || !visible || projecting) return
            priorVisibility = win.visibility
            inPlace = !workbench.office.canExpandProjection || !workbench.office.canExpandProjection()
            projecting = true
            if (inPlace && workbench.office.canExpandProjection) pressureNotice.restart()
            if (!inPlace) win.showFullScreen()
        } else {
            projectedSlide = ""
            if (!projecting) return
            projecting = false
            if (!inPlace && win.visibility === Window.FullScreen) win.visibility = priorVisibility
            pressureNotice.stop()
            inPlace = false
            Qt.callLater(page.openPending)
        }
        if (visible && ready) view.forceActiveFocus()
    }
    function endProjection() {
        if (projecting) {
            project(false)
            if (ready) view.runJavaScript("document.getElementById('presentation')?.close()")
        }
    }
    onVisibleChanged: {
        if (!visible) {
            endProjection()
        } else if (needsReload) {
            retry.restart()
        } else if (ready) {
            openPending()
        }
    }
    Shortcut {
        sequence: "Escape"
        enabled: page.visible && page.projecting
        onActivated: page.endProjection()
    }
    Shortcut {
        sequence: "F5"
        autoRepeat: false
        enabled: page.visible && page.ready && page.deckOpen && !page.projecting
        onActivated: view.runJavaScript("job(() => startSlideShow(false))")
    }
    Shortcut {
        sequence: "Shift+F5"
        autoRepeat: false
        enabled: page.visible && page.ready && page.deckOpen && !page.projecting
        onActivated: view.runJavaScript("job(() => startSlideShow(true))")
    }
    readonly property bool chartViewActive: ready && visible && !!Window.window
        && Window.window.visible && Window.window.visibility !== Window.Minimized
    onChartViewActiveChanged: if (workbench && workbench.office) workbench.office.setChartViewActive(chartViewActive)
    Component.onDestruction: if (workbench && workbench.office) workbench.office.setChartViewActive(false)
    readonly property url editorUrl: Qt.resolvedUrl("../office/index.html")
    onCurrentWorkspaceChanged: {
        editorGeneration++
        endProjection()
        deckOpen = false
        documentId = ""
        pendingDocument = ""
        section = 1
        crashRetries = 0
        retry.stop()
        if (view && view.url.toString()) reloadEditor()
    }

    Timer {
        id: loadWatchdog
        interval: 15000
        running: page.visible && !page.ready && !page.needsReload && page.loadError === ""
        onTriggered: if (!page.ready) page.failLoad("办公页面初始化超时，请重新加载。")
    }
    Timer {
        id: retry
        interval: page.crashRetries > 1 ? 750 : 150
        onTriggered: if (page.visible && page.needsReload) page.reloadEditor()
    }
    Timer {
        id: stable
        interval: 30000
        onTriggered: if (page.ready) page.crashRetries = 0
    }
    Timer { id: pressureNotice; interval: 3000 }

    WebChannel { id: channel; registeredObjects: [bridge] }
    QtObject {
        id: bridge
        WebChannel.id: "office"
        signal updated()
        signal editorReplied(string token, string result)
        signal importing()
        signal imported(string result)
        signal agentStatus(string text)
        signal openDocument(string id)
        function initialized() {
            loadWatchdog.stop()
            retry.stop()
            page.needsReload = false
            page.loadError = ""
            page.ready = true
            if (page.crashRetries) stable.restart()
            if (page.projecting) view.forceActiveFocus()
            page.openPending()
        }
        function rememberPosition(id: string, section: int, slide: string) {
            page.documentId = id
            page.section = section
            page.projectedSlide = slide
        }
        function recoveryState(): string {
            if (!page.documentId || (page.pendingDocument && !page.projecting)) return ""
            return JSON.stringify({id: page.documentId, section: page.section,
                                   slide: page.projecting ? page.projectedSlide : ""})
        }
        function setReaderOpen(active: bool) { page.readingFile = active }
        function presentationOpened(active: bool) { page.deckOpen = active; if (!active) page.endProjection() }
        function setSlideShow(active: bool) {
            if (active && (!page.visible || (!page.ready && !page.projecting))) {
                view.runJavaScript("document.getElementById('presentation')?.close()")
                return
            }
            page.project(active)
        }
        function request(payload: string): string { return workbench.office.request(payload) }
        function submitEditorRequest(token: string, payload: string) {
            if (workbench.office.submitEditorRequest)
                workbench.office.submitEditorRequest(page.editorGeneration + ":" + token, payload)
            else
                bridge.editorReplied(token, workbench.office.request(payload))
        }
        function pickFile() { picker.open() }
        function ask(doc: string, selection: string, prompt: string): string {
            if (controller.busy) return "当前任务仍在运行。"
            if (controller.draft.trim()) return "请先处理对话框中已有的草稿。"
            if (!prompt.trim()) return "请输入编辑要求。"
            controller.setConversationMode("work")
            const context = doc ? "内置 Office 文件 " + JSON.stringify({id: doc}) +
                (selection ? "，当前选区 " + selection : "") : "在内置 Office 中创建文件。"
            const rangeHint = /^(T\d+\.)?[A-Z]{1,2}\d+:[A-Z]{1,2}\d+$/.test(selection)
                ? "。用 office_read 的 range 读取选区和公式结果。需要制图时可用 recommendation，先用 chart 和 preview 检查布局与缺失值。"
                : ""
            controller.draft = context + rangeHint + "\n" + prompt
            controller.send()
            return controller.busy ? "" : (controller.error || "请检查当前模型和网关。")
        }
    }
    Connections {
        target: workbench.office
        ignoreUnknownSignals: true
        function onEditorReplied(token, result) {
            // Requests still finish against their original workspace. Only their
            // originating editor can consume the response.
            const prefix = page.editorGeneration + ":"
            if (!token.startsWith(prefix)) return
            const id = token.slice(prefix.length)
            if (id === "import") {
                page.importingFile = false
                bridge.imported(result)
            }
            else bridge.editorReplied(id, result)
        }
        function onChanged() { bridge.updated() }
        function onInspectChart(token, docId, version, field, start) {
            if (!page.chartViewActive) { workbench.office.finishChartView(token, "null"); return }
            const args = [docId, version, field, start].map(v => JSON.stringify(v)).join(",")
            view.runJavaScript("JSON.stringify(window.inspectOfficeChart(" + args + "))", function(raw) {
                const layout = page.chartViewActive && raw ? JSON.parse(raw) : null
                if (layout) {
                    const origin = view.mapToGlobal(0, 0)
                    layout.desktop_transform = {
                        unit: "Qt desktop logical pixels (DIP)",
                        origin: [origin.x, origin.y], scale: view.zoomFactor,
                        mapping: "desktop = origin + viewport_css * scale"
                    }
                }
                workbench.office.finishChartView(token, JSON.stringify(layout))
            })
        }
    }
    Connections {
        target: workbench
        function onOfficeDocumentRequested(id) {
            if (page.projecting && id === page.documentId) return
            page.pendingDocument = id
            page.openPending()
        }
    }
    Connections {
        target: controller
        function onStatusChanged() { if (page.visible) bridge.agentStatus(controller.busy ? controller.status : controller.error || "") }
    }
    FileDialog {
        id: picker
        title: "导入为本地办公副本"
        nameFilters: ["办公文件 (*.docx *.docm *.dotx *.dotm *.xlsx *.xlsm *.xltx *.xltm *.pptx *.pptm *.ppsx *.ppsm *.potx *.pdf *.rtf *.odt *.ods *.odp *.md *.txt *.csv *.tsv)", "文字 (*.docx *.docm *.dotx *.dotm *.odt *.rtf *.pdf *.md *.txt)", "工作表 (*.xlsx *.xlsm *.xltx *.xltm *.ods *.csv *.tsv)", "演示 (*.pptx *.pptm *.ppsx *.ppsm *.potx *.odp)"]
        onAccepted: page.importLocal(selectedFile)
    }

    // Keep the editor and its loading/error surface in the same clipped scene subtree.
    Rectangle {
        anchors.fill: parent
        color: page.projecting ? "#080a0c" : "#0f1520"
    }

    WebEngineView {
        id: view
        objectName: "officeWebView"
        z: 1
        anchors.fill: parent
        backgroundColor: "#0f1520"
        url: page.editorUrl
        webChannel: channel
        profile: WebEngineProfile { offTheRecord: true }
        settings.localContentCanAccessRemoteUrls: false
        settings.localContentCanAccessFileUrls: true
        settings.javascriptCanOpenWindows: false
        onLoadingChanged: function(info) {
            if (info.status === WebEngineView.LoadStartedStatus) {
                page.editorGeneration++
                page.ready = false
                page.loadError = ""
                loadWatchdog.restart()
            } else if (info.status === WebEngineView.LoadFailedStatus) {
                page.failLoad("办公页面加载失败：" + (info.errorString || "未知错误"))
            }
        }
        onRenderProcessTerminated: function(status, code) {
            stable.stop()
            loadWatchdog.stop()
            page.ready = false
            if (page.needsReload || page.loadError) return
            if (page.crashRetries < 2) {
                page.crashRetries += 1
                page.needsReload = true
                if (page.visible) retry.restart()
            } else {
                page.failLoad("办公页面连续中断（代码 " + code + "），请重新加载。")
            }
        }
        onNavigationRequested: function(request) {
            if (request.url.toString() !== page.editorUrl.toString()) request.reject()
        }
    }

    DropArea {
        id: officeDrop
        objectName: "officeHomeDrop"
        anchors.fill: parent
        z: 1
        enabled: page.ready && page.visible && !page.projecting && !page.documentId
                 && !page.importingFile && !page.readingFile
        function accepts(event) {
            return event.hasUrls && event.urls.length === 1 &&
                /^file:.*\.(docx|docm|dotx|dotm|xlsx|xlsm|xltx|xltm|pptx|pptm|ppsx|ppsm|potx|pdf|rtf|odt|ods|odp|md|txt|csv|tsv)$/i.test(String(event.urls[0]))
        }
        onEntered: drag => { drag.accepted = accepts(drag) }
        onDropped: drop => {
            if (!accepts(drop)) return
            page.importLocal(drop.urls[0])
            drop.accept(Qt.CopyAction)
        }
        Rectangle {
            anchors.fill: parent
            anchors.margins: 12
            visible: officeDrop.containsDrag
            radius: 18
            color: "#f2111d30"
            border.width: 2
            border.color: "#7aabff"
            Column {
                anchors.centerIn: parent
                spacing: 12
                AuroraArt { scene: "folder"; ground: "#111d30"; width: 124; height: 108; anchors.horizontalCenter: parent.horizontalCenter }
                Text { text: "松开以导入本地副本"; color: "#eaf1ff"; font.pixelSize: 17; font.weight: Font.DemiBold }
            }
        }
    }
    Rectangle {
        visible: pressureNotice.running && page.ready && page.projecting
        anchors.horizontalCenter: parent.horizontalCenter
        y: 8; z: 3; radius: 6
        width: pressureText.implicitWidth + 22
        height: pressureText.implicitHeight + 12
        color: "#ed182434"
        Text {
            id: pressureText
            anchors.centerIn: parent
            text: "内存紧张，已在窗口内放映"
            color: "#f1f5f9"; font.pixelSize: 13
        }
    }
    Rectangle {
        id: loadingCover
        anchors.fill: parent
        z: 2
        color: page.projecting ? "#080a0c" : "#0f1520"
        visible: !page.ready || page.loadError !== ""
        MouseArea { anchors.fill: parent }
        Column {
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 360)
            spacing: 14
            AuroraArt {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: page.loadError !== "" && !page.projecting && page.height > 260
                scene: "offline"; width: 124; height: 108; ground: "#0f1520"
            }
            Text {
                width: parent.width
                text: page.loadError || (page.projecting ? "正在恢复放映…" : "正在加载 Revon Office…")
                color: page.loadError !== "" ? "#f28b82" : "#c1ccd9"
                font.pixelSize: 13
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignHCenter
            }
            Rectangle {
                visible: page.loadError !== ""
                anchors.horizontalCenter: parent.horizontalCenter
                width: 112; height: 34; radius: 8
                color: "#1a73e8"
                border.color: "#8ab4f8"; border.width: 1
                Text {
                    anchors.centerIn: parent
                    text: "重新加载"
                    color: "#ffffff"
                    font.pixelSize: 13; font.weight: Font.Medium
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: { page.crashRetries = 0; page.reloadEditor() }
                }
            }
        }
    }
}
