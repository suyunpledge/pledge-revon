import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: pane
    objectName: "codingGlassPanel"
    required property var material
    property bool decisionDialogOpen: false
    readonly property var stateData: workbench.coding
    PageSnapshot { id: project; pageKey: "development" }
    property string tab: "chat"
    signal permissionRequested()
    signal plannerKeyRequested()
    signal stackSetupRequested()
    signal sharedSkillsRequested()
    signal sharedToolsRequested()
    readonly property string stackMode: stateData.fullstack?.mode || "standard"
    readonly property bool parallel: stackMode === "split"
    readonly property var teamRows: stateData.team?.lanes || []
    function stackModel(side) {
        const key = stateData.fullstack?.[side]
        return stateData.modelChoices?.[key]?.model || (key && key !== "继承配置" ? key : stateData.activeModelId || "跟随 Code")
    }
    signal decisionModeRequested()
    readonly property var planningModes: [
        {value: "none", label: "直接回答"}, {value: "low", label: "简要规划"},
        {value: "medium", label: "标准规划"}, {value: "high", label: "深入规划"}
    ]
    readonly property var modelRoles: [
        {value:"default", label:"默认编程"}, {value:"simple", label:"简单任务"},
        {value:"complex", label:"复杂任务"}, {value:"review", label:"代码复审"},
        {value:"subagent", label:"子 Agent 默认模型"}
    ]
    function run(action, value = "") { workbench.codingAction(action, value) }
    function modelOption(value) { return pane.stateData.modelChoices?.[value]?.label || "继承配置" }
    function modelIcon(value) { return pane.stateData.modelChoices?.[value]?.providerIcon || "" }
    function focusComposer() {
        if (visible && !decisionDialogOpen) {
            composer.editor.forceActiveFocus()
            composer.refreshInputMethod()
        }
    }
    onVisibleChanged: if (visible) Qt.callLater(focusComposer)
    Connections {
        target: workbench
        function onCodingDraftChanged() {
            if (composer.text !== workbench.codingDraft)
                composer.text = workbench.codingDraft
        }
        function onCodingFocusRequested() { pane.focusComposer() }
    }

    GlassSurface { anchors.fill: parent; material: pane.material; radius: 24; tint: "#1a263441" }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: pane.width < 340 ? 9 : 13; spacing: pane.width < 340 ? 6 : 10
        RowLayout {
            Layout.fillWidth: true
            Glyph { visible: pane.width > 344; name: "bot"; Layout.preferredWidth: 19; Layout.preferredHeight: 19 }
            GlassButton {
                objectName:"codeTeamButton"; material:pane.material; glyph:pane.parallel ? "git-branch" : "code-xml"
                text:pane.parallel ? "前后端并行" : pane.stackMode === "single" ? "全栈模式" : "Code"
                maximumTextWidth:Math.max(62,pane.width - 216); Layout.minimumWidth:74
                selected:pane.stackMode !== "standard"; quiet:!selected; enabled:!!pane.stateData.ready && !pane.stateData.busy
                tip:"全栈开发师 · 单模型或前后端双模型设置"
                onClicked:pane.stackSetupRequested()
            }
            Item { Layout.fillWidth: true }
            GlassButton { material: pane.material; glyph: "square-pen"; tip: "新对话"; quiet: true; enabled: !pane.stateData.busy; onClicked: { pane.tab = "chat"; pane.run("new") } }
            GlassButton { material: pane.material; glyph: "clock-3"; tip: "历史对话"; quiet: true; enabled: !pane.stateData.busy; onClicked: pane.run("history") }
            GlassButton { objectName: "codeSettingsButton"; material: pane.material; glyph: "sliders-horizontal"; tip: "Code 选项"; selected: choices.opened; onClicked: choices.showChoices("settings") }
        }
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                readonly property string file: project.data.document?.relative || ""
                text: [pane.stateData.project || "尚未打开项目", file].filter(Boolean).join(" / ")
                color: "#a5b0bf"; font.pixelSize: 12; elide: Text.ElideMiddle
                Accessible.name: "Agent 工作区 " + text
            }
            GlassButton {
                objectName:"previewCodeHtml"; material:pane.material; glyph:"globe"
                visible:workbench.sagix.enabled && /\.html?$/i.test(project.data.document?.relative || "")
                tip:"用溯览的隔离环境预览已保存的 HTML"
                Layout.preferredHeight:30; quiet:true
                onClicked:workbench.previewCodeHtml()
            }
            GlassButton {
                material: pane.material; glyph: "shield"; text: workbench.permissionLabel
                height: 30; Layout.preferredHeight: 30; selected: true
                enabled: !workbench.busy && !controller.busy && workbench.approvals.length === 0
                onClicked: pane.permissionRequested()
            }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 5
            Repeater {
                model: [{key:"chat", label:"对话"}, {key:"tasks", label:"任务"},
                        {key:"agents", label:pane.parallel || pane.teamRows.length ? "协作" : "子 Agent"}, {key:"events", label:"事件"}]
                GlassButton {
                    required property var modelData
                    material: pane.material; text: modelData.label
                    Layout.fillWidth: true; Layout.minimumWidth:0; Layout.preferredWidth:1; Layout.preferredHeight: 32
                    selected: pane.tab === modelData.key; quiet: !selected
                    onClicked: pane.tab = modelData.key
                }
            }
        }
        RowLayout {
            objectName: "codeTeamStrip"
            Layout.fillWidth:true; spacing:6; visible:pane.parallel || !!pane.stateData.team?.busy
            Repeater {
                model: ["frontend","backend"]
                Rectangle {
                    id: laneCard
                    required property string modelData
                    required property int index
                    readonly property var live:pane.teamRows[index] || ({})
                    readonly property bool actual: !!pane.stateData.team?.busy || !!pane.stateData.canResume
                    readonly property string laneStatus: actual ? (live.tool || live.status || "等待") : (live.model && live.model===pane.stackModel(modelData) ? live.status : "配置")
                    readonly property string hue:index===0?"#99caff":"#76e5c8"
                    Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredWidth:1; Layout.preferredHeight:53
                    radius:10; color:index===0?"#2539587b":"#2029665f"; border.color:index===0?"#414e86b9":"#41319480"
                    Column {
                        anchors.fill:parent; anchors.margins:7; spacing:3
                        RowLayout {
                            width:parent.width; spacing:4
                            Text { text:laneCard.index===0?"前端":"后端"; font.pixelSize:12; font.weight:Font.DemiBold; color:laneCard.hue }
                            Text { Layout.fillWidth:true; text:laneCard.laneStatus; elide:Text.ElideRight; horizontalAlignment:Text.AlignRight; font.pixelSize:10; color:Theme.textMuted }
                        }
                        Text {
                            width:parent.width; textFormat:Text.PlainText
                            text:laneCard.actual && laneCard.live.model ? laneCard.live.model : pane.stackModel(laneCard.modelData)
                            elide:Text.ElideMiddle; color:Theme.textPrimary; font.pixelSize:12
                        }
                    }
                    MouseArea { anchors.fill:parent; cursorShape:Qt.PointingHandCursor
                        onClicked: if (laneCard.actual) pane.tab="agents"; else pane.stackSetupRequested()
                    }
                }
            }
        }
        Item {
            Layout.fillHeight: true; Layout.fillWidth: true; Layout.minimumHeight: 80
            TranscriptList {
                id: transcript; objectName: "codingTranscript"
                anchors.fill: parent; visible: pane.tab === "chat"
                model: workbench.codingMessages; clip: true; spacing: 12
                delegate: Item {
                    required property string roleName
                    required property string textContent
                    required property string stamp
                    required property var toolReceipts
                    readonly property bool fromUser: roleName === "你" || roleName === "user"
                    visible: !!textContent || (workbench.desktopPrefs.showToolCalls && toolReceipts.length > 0)
                    width: transcript.textWidth; height: visible ? bubble.height + 3 : 0
                    Item {
                        id: bubble
                        x: fromUser ? 24 : 1; width: parent.width - 25
                        height: messageContent.height + 22
                        GlassSurface { anchors.fill: parent; material: pane.material; radius: 14; emphasis: fromUser ? 0.48 : 0; tint: "#20334356" }
                        Column {
                            id: messageContent
                            x: 12; y: 11; width: parent.width - 24; spacing: 6
                            RowLayout {
                                width: parent.width
                                Text { text: fromUser ? "你" : roleName === "assistant" ? "Code Agent" : roleName; color: "#e2e9f0"; font.pixelSize: 12; font.weight: Font.DemiBold }
                                Item { Layout.fillWidth: true }
                                Text { text: stamp; color: "#8593a5"; font.pixelSize: 11 }
                            }
                            ToolReceipts {
                                material: pane.material; width: parent.width; receipts: toolReceipts || []
                                showDetails: workbench.desktopPrefs.showToolCalls
                                visible: receipts.length > 0 && (showDetails || hasAttachments)
                            }
                            TextEdit {
                                visible: text.length > 0
                                width: parent.width; height: contentHeight
                                text: textContent; textFormat: fromUser ? TextEdit.PlainText : TextEdit.MarkdownText
                                font.pixelSize: 14; color: "#dce3ec"
                                readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                                onLinkActivated: link => {
                                    if (link.startsWith("https://") || link.startsWith("http://")) workbench.openBrowser(link)
                                    else pane.run("openFile", link)
                                }
                            }
                        }
                    }
                }
                footer: Column {
                    width: transcript.textWidth; spacing: 10
                    TodoList { width: parent.width; items: pane.stateData.todos || []; running: !!pane.stateData.taskRunning }
                    Repeater {
                        model: pane.stateData.changes || []
                        Item {
                            required property var modelData
                            width: parent.width - 2; height: changeContent.height + 20
                            GlassSurface { anchors.fill: parent; material: pane.material; radius: 14; tint: "#25314556" }
                            Column {
                                id: changeContent; x: 10; y: 10; width: parent.width - 20; spacing: 6
                                Text {
                                    width:parent.width; elide:Text.ElideRight; textFormat:Text.PlainText
                                    text: (modelData.lane ? modelData.lane+"   ·   " : "") +
                                        (modelData.restored ? "已回退本次修改" : modelData.stale ? "文件已变化，请复核" :
                                         modelData.count ? "已修改 " + modelData.count + " 个文件" : "工作区差异")
                                    color: modelData.stale ? "#ffb988" : modelData.lane==="前端" ? "#a8ccff" : modelData.lane==="后端" ? "#8bdecd" : "#e1e8ef"
                                    font.pixelSize:13; font.weight:Font.DemiBold
                                }
                                Text { width: parent.width; text: modelData.files.join(" · "); textFormat:Text.PlainText; elide: Text.ElideMiddle; color: "#a4b1bf"; font.pixelSize: 12; visible: !!text }
                                TextEdit {
                                    width: parent.width; visible: !!text; readOnly: true; selectByMouse: true
                                    textFormat: TextEdit.PlainText; wrapMode: TextEdit.WrapAnywhere
                                    text: (modelData.backups || []).length ? "手动恢复备份\n" + modelData.backups.join("\n") : ""
                                    color: "#b8c4d2"; font.pixelSize: 12
                                }
                                Flow {
                                    width: parent.width; spacing: 5
                                    GlassButton { material: pane.material; glyph: "code"; text: "查看修改"; enabled: !pane.stateData.busy; onClicked: pane.run("diff", modelData.id) }
                                    GlassButton { material: pane.material; glyph: "undo-2"; text: "回退"; tip:(modelData.lane || "Code") + " · " + modelData.files.join("、"); visible: modelData.canRevert; enabled: !pane.stateData.busy; onClicked: pane.run("revert", modelData.id) }
                                }
                            }
                        }
                    }
                }
            }
            Flickable {
                anchors.fill: parent; clip: true
                visible: pane.tab === "chat" && transcript.count === 0 && !(pane.stateData.changes || []).length
                contentWidth: width; contentHeight: welcome.height + 24
                ScrollBar.vertical: AppScrollBar {}
                Column {
                    id: welcome; x: 10; y: 12; width: parent.width - 20; spacing: 10
                    Text { width: parent.width; text: pane.stateData.ready ? "开始一个任务" : "正在载入 Code…"; color: "#edf1f6"; font.pixelSize: 20; font.weight: Font.DemiBold }
                    Text { width: parent.width; text: pane.stateData.locked || "可直接查找和修改项目文件，也可以选中代码后提问。"; color: "#a3b0bf"; font.pixelSize: 13; wrapMode: Text.Wrap }
                    Repeater {
                        model: [{label:"解释项目结构", icon:"book-open"}, {label:"找出并修复测试", icon:"clipboard-check"}, {label:"添加一个功能", icon:"plus"}]
                        GlassButton {
                            required property var modelData; required property int index
                            material: pane.material; width: parent.width
                            text: modelData.label; glyph: modelData.icon; enabled: !!pane.stateData.ready && !pane.stateData.locked
                            onClicked: pane.run("template", String(index))
                        }
                    }
                }
            }
            AppScrollView {
                id: details; anchors.fill: parent; visible: pane.tab !== "chat"; clip: true
                contentWidth: availableWidth
                Column {
                    width: details.availableWidth
                    Column {
                        width:parent.width; spacing:9
                        visible:pane.tab==="agents" && pane.teamRows.length>0
                        RowLayout {
                            width:parent.width
                            Text { text:"本轮协作"; font.pixelSize:15; color:Theme.textPrimary; font.weight:Font.DemiBold }
                            Item { Layout.fillWidth:true }
                            GlassButton { material:pane.material; text:"复核文件"; glyph:"refresh-cw"; Layout.preferredHeight:28
                                objectName:"recheckTeam"; quiet:true; enabled:!pane.stateData.busy
                                tip:"重新读回本轮写过的文件，检查是否已被修改"; onClicked:pane.run("review")
                            }
                        }
                        Repeater {
                            model:pane.teamRows
                            Text {
                                required property var modelData
                                width:parent.width; wrapMode:Text.WrapAnywhere; textFormat:Text.PlainText
                                text:modelData.name + "   ·   " + modelData.status + "   /   " + modelData.model + "\n" +
                                    (modelData.files?.length ? modelData.files.join("  ·  ") : "暂无文件写入")
                                color: modelData.side==="frontend"?"#9aceff":"#8adfc7"; font.pixelSize:12
                            }
                        }
                        Text { text:"共享进度"; font.pixelSize:13; color:Theme.textSecondary; font.weight:Font.DemiBold }
                        Repeater {
                            model:(pane.stateData.team?.notes || []).slice().reverse()
                            Text {
                                required property var modelData
                                width:parent.width; wrapMode:Text.Wrap; textFormat:Text.PlainText; lineHeight:1.2
                                text:modelData.seq+"   "+modelData.label+"   "+modelData.text
                                font.pixelSize:12; color:["conflict","blocked"].includes(modelData.kind)?"#ffc180":Theme.textSecondary
                            }
                        }
                    }
                    TodoList { width: parent.width; items: pane.tab === "tasks" ? (pane.stateData.todos || []) : []; running: !!pane.stateData.taskRunning }
                    TextArea {
                        width: parent.width
                        text: pane.tab === "tasks" ? pane.stateData.tasks || "暂无任务"
                            : pane.tab === "agents" ? (pane.stateData.agents || []).map(a => a.name + "  ·  " + a.status + "\n" + a.output).join("\n\n") || (pane.teamRows.length?"":"暂无子 Agent")
                            : pane.stateData.events || "暂无事件"
                        color: "#cbd5e1"; font.pixelSize: 13; padding: 10
                        readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                        background: null
                    }
                }
            }
        }
        Item {
            id: composerCard
            Layout.minimumWidth:0; Layout.fillWidth: true; Layout.preferredHeight: composerBody.height + 20
            GlassSurface { anchors.fill: parent; material: pane.material; radius: 18; emphasis: composer.editor.activeFocus ? 0.45 : 0; tint: "#143e4654" }
            Column {
                id: composerBody; x: 10; y: 10; width: parent.width - 20; spacing: 8
                Flow {
                    width: parent.width; spacing: 5; visible: (pane.stateData.contexts || []).length > 0
                    Repeater {
                        model: pane.stateData.contexts || []
                        GlassButton { required property string modelData; required property int index; material: pane.material; glyph: "x"; text: modelData.length > 20 ? modelData.slice(0, 17) + "…" : modelData; onClicked: pane.run("removeContext", String(index)) }
                    }
                }
                ComposerText {
                    id: composer
                    width: parent.width; height: Math.min(104, Math.max(54, editor.contentHeight + 8))
                    editorName: "codingMessageEditor"; placeholder: "输入任务描述…"
                    suggestion: workbench.codingSuggestion
                    onDismissSuggestion: workbench.dismissCodingSuggestion()
                    pasteWorkspace: workbench.workspace
                    attachOnPaste: paths => {
                        if (!pane.stateData.ready) return false
                        pane.run("attachPaths", JSON.stringify(paths))
                        return true
                    }
                    text: workbench.codingDraft
                    onTextChanged: workbench.setCodingDraft(text)
                    onSubmit: if (text.trim() && pane.stateData.ready && !pane.stateData.loading) { pane.tab = "chat"; pane.run("send") }
                }
                GridLayout {
                    id: composerActions; width: parent.width; columnSpacing: 5; rowSpacing: 5
                    columns: modelButton.implicitWidth + actionButtons.implicitWidth + columnSpacing <= width ? 2 : 1
                    GlassButton {
                        id: modelButton; objectName: "codingModelButton"; material: pane.material; glyph: "box"
                        text: pane.parallel ? "双模型设置" : pane.stateData.activeModelId || "继承配置"
                        icon.source: pane.parallel ? "" : pane.stateData.activeModelIcon || ""
                        wrapLabel: true; maximumTextWidth: Math.max(48, composerActions.width - 52)
                        Layout.alignment: Qt.AlignLeft
                        tip: "切换 Code 模型：" + text + (pane.stateData.activeModelProvider ? " · " + pane.stateData.activeModelProvider : "")
                        onClicked: pane.parallel ? pane.stackSetupRequested() : choices.showChoices("model")
                    }
                    RowLayout {
                        id: actionButtons; Layout.fillWidth: true; spacing: 5
                        GlassButton { material: pane.material; glyph: "paperclip"; tip: "附加当前编辑器"; enabled: !!pane.stateData.hasDocument; onClicked: pane.run("attach") }
                        GlassButton { material: pane.material; glyph: "sliders-horizontal"; tip: "事前规划"; text: pane.width > 390 ? (pane.stateData.planningPolicy === "auto" ? "自动规划" : (pane.planningModes.find(m => m.value === pane.stateData.planning) || pane.planningModes[0]).label) : ""; onClicked: choices.showChoices("planning") }
                        Item { Layout.fillWidth: true }
                        GlassButton { objectName: "continueCoding"; material: pane.material; text: "继续"; tip: "继续已停止的任务"
                            visible: !!pane.stateData.canResume && !pane.stateData.busy; onClicked: pane.run("resume") }
                        GlassButton { material: pane.material; glyph: "square"; tip: "停止任务并清除队列"; visible: !!pane.stateData.busy || !!pane.stateData.queue; onClicked: pane.run("cancel") }
                        GlassButton {
                            material: pane.material; glyph: "arrow-up"; primary: true
                            cornerRadius: 19; enabled: !!pane.stateData.ready && !pane.stateData.loading && composer.text.trim().length > 0 && !composer.editor.inputMethodComposing
                            tip: pane.stateData.busy ? "排队发送" : "发送任务"
                            onClicked: composer.submit()
                        }
                    }
                }
            }
        }
        Text {
            Layout.fillWidth: true; elide: Text.ElideRight; color: "#9caaba"; font.pixelSize: 11
            text: (pane.stateData.queue ? "排队 " + pane.stateData.queue + "/3 · " : "") +
                  (workbench.hasUnsavedDocuments && !pane.stateData.busy ? "有未保存的编辑，本轮只读 · 保存后可修改项目" :
                    pane.stateData.status || "Enter 发送 · Shift+Enter 换行")
        }
        UsageFooter { objectName: "codingUsageFooter"; Layout.minimumWidth:0; Layout.fillWidth: true; usage: pane.stateData.turnUsage || ({}) }
    }

    Popup {
        id: choices; objectName: "codingOptions"
        parent: Overlay.overlay
        x: pane.x + (pane.width - width) / 2
        y: pane.y + Math.max(8, (pane.height - height) / 2)
        width: Math.min(420, pane.width - 16); padding: 16
        height: Math.min(pane.height - 16, optionList.contentHeight + 32)
        modal: true; focus: true
        property string kind: "settings"
        property string roleModel: "default"
        function showChoices(value) { controller.planning.refresh(); kind = value; open() }
        onClosed: pane.focusComposer()
        background: GlassSurface { material: pane.material; radius: 22; tint: "#ed18212b" }
        contentItem: ListView {
            id: optionList
            spacing: 5; clip: true
            ScrollBar.vertical: AppScrollBar {}
            model: choices.kind === "planning" ? [
                    {value:"auto", label:"自动判断", action:"planningPolicy", selected:pane.stateData.planningPolicy === "auto"},
                    {value:"manual", label:"手动开启", action:"planningPolicy", selected:pane.stateData.planningPolicy === "manual"},
                    ...(pane.stateData.planningPolicy === "manual" ? pane.planningModes.map(m => ({value:m.value, label:"下个任务 · " + m.label, action:"planning", selected:pane.stateData.planning === m.value})) : [])]
                : choices.kind === "model" ? (pane.stateData.models || []).map(m => ({
                    value: m, label: pane.modelOption(m), icon: pane.modelIcon(m), action: "model", selected: pane.stateData.model === m}))
                : choices.kind === "planner" ? controller.planning.options.map(m => ({
                      value: m.value, label: m.label, icon: m.providerIcon || "", action: "planner", selected: controller.planning.model === m.value}))
                : choices.kind === "role" ? [
                    {value:"default", label:"默认"}, {value:"simple", label:"简单任务"},
                    {value:"complex", label:"复杂任务"}, {value:"review", label:"代码复审"}
                ].map(m => ({value: m.value, label: m.label, action:"role", selected: pane.stateData.role === m.value}))
                : choices.kind === "roles" ? pane.modelRoles.map(m => ({
                    label: m.label + " · " + pane.modelOption((pane.stateData.roleModels || {})[m.value]),
                    icon: pane.modelIcon((pane.stateData.roleModels || {})[m.value]), submenu: "roleModel", role: m.value}))
                : choices.kind === "roleModel" ? (pane.stateData.models || []).map(m => ({
                    label: pane.modelOption(m), icon: pane.modelIcon(m), value: choices.roleModel + "\n" + m, action: "roleModel",
                    selected: (pane.stateData.roleModels || {})[choices.roleModel] === m}))
                : [{label:"全栈开发师 · 模式与模型", action:"stackSetup"},
                   {label:"共享项目技能", action:"sharedSkills"}, {label:"MCP 与插件工具", action:"sharedTools"},
                   {label:"任务决策 · " + workbench.decisions.modeLabel, action:"decisionMode"},
                   {label:"事前规划", submenu:"planning"}, {label:"执行模型", submenu:"model"}, {label:"规划模型", submenu:"planner"},
                   ...(controller.planning.endpoint && !controller.isDemo ? [{label:"独立规划密钥", action:"plannerKey"}] : []), {label:"任务角色", submenu:"role"},
                   {label:pane.stateData.simple ? "切换到专业视图" : "切换到简洁视图", action:"density"},
                   {label:"复审", action:"review"}, {label:"运行测试", action:"tests"}, {label:"重试任务", action:"retry"},
                   ...(pane.parallel ? [] : [{label:"创建子 Agent", action:"delegate"}]), {label:"模型角色设置", submenu:"roles"}, {label:"审批记录", action:"approvals"}]
            delegate: GlassButton {
                required property var modelData
                objectName: modelData.action === "decisionMode" ? "codeDecisionMode" : ""
                material: pane.material; width: optionList.width - (optionList.ScrollBar.vertical.visible ? optionList.ScrollBar.vertical.width + 2 : 0); height: 37
                text: modelData.label; maximumTextWidth: width - (modelData.icon ? 70 : 52); tip: text
                icon.source: modelData.icon || ""
                leftAligned: modelData.icon !== undefined
                selected: !!modelData.selected
                enabled: modelData.action !== "decisionMode" || (!controller.busy && !workbench.busy)
                glyph: modelData.submenu ? "chevron-right" : modelData.selected ? "check" : ""
                Glyph {
                    anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                    width: 15; height: 15; visible: !!modelData.icon && !!name
                    name: modelData.submenu ? "chevron-right" : modelData.selected ? "check" : ""
                    ink: modelData.selected ? Theme.accent : Theme.textSecondary
                }
                onClicked: {
                    if (modelData.submenu) {
                        if (modelData.role) choices.roleModel = modelData.role
                        choices.kind = modelData.submenu
                    }
                    else if (modelData.action === "sharedSkills") { choices.close(); pane.sharedSkillsRequested() }
                    else if (modelData.action === "sharedTools") { choices.close(); pane.sharedToolsRequested() }
                    else if (modelData.action === "stackSetup") { choices.close(); pane.stackSetupRequested() }
                    else if (modelData.action === "planner") { controller.planning.save("model", modelData.value); choices.close() }
                    else if (modelData.action === "planningPolicy") {
                        pane.run("planningPolicy", modelData.value)
                        if (modelData.value === "auto") choices.close()
                    }
                    else if (modelData.action === "plannerKey") { choices.close(); pane.plannerKeyRequested() }
                    else if (modelData.action === "decisionMode") { choices.close(); pane.decisionModeRequested() }
                    else { pane.run(modelData.action, modelData.value || ""); choices.close() }
                }
            }
        }
    }
}
