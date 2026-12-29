import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: panel
    objectName: "fullstackSetup"
    required property var material
    property string mode: "single"
    property string front: ""
    property string back: ""
    property string executor: ""
    readonly property bool inWork: workbench.page === "chat"
    readonly property var state: workbench.coding
    readonly property bool parallel: mode === "split"
    readonly property bool canSave: !state.busy && state.ready && (parallel ? (frontChoice.currentIndex >= 0 && backChoice.currentIndex >= 0) : mainChoice.currentIndex >= 0)
    readonly property var choices: (state.models || []).map(key => {
        const m = state.modelChoices?.[key] || {}
        return {key: key, text: m.model ? (m.model + "   ·   " + (m.provider || key.split(" / ")[0])) :
                ("跟随 Code   ·   " + (state.activeModelId || "默认模型")), icon: m.providerIcon || ""}
    })
    parent: Overlay.overlay
    modal: true
    focus: true
    width: Math.min(568, parent.width - 32)
    height: Math.min(parent.height - 40, content.implicitHeight + 42)
    x: Math.round((parent.width - width) / 2)
    y: Math.round((parent.height - height) / 2)
    padding: 20
    background: GlassSurface { material: panel.material; radius: 22; tint: "#f317202e" }

    function showFor(which, occupied) {
        const config = state.fullstack || {}
        mode = which || (config.mode === "split" ? "split" : "single")
        front = config.frontend || "继承配置"
        back = config.backend || "继承配置"
        contract.text = state.sharedContract || ""
        executor = state.model || "继承配置"
        open()
    }
    function save() {
        if (!canSave) return
        const config = {mode:mode,contract:contract.text.trim()}
        if (parallel) {
            config.frontend = front
            config.backend = back
        } else config.executor = executor
        workbench.codingAction("fullstack",JSON.stringify(config))
        close()
    }

    AppScrollView {
        id: setupScroll
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ColumnLayout {
            id: content
            width: Math.max(0, setupScroll.availableWidth - 4)
            spacing: 14
            RowLayout {
                Layout.fillWidth: true
                Glyph { name:"code-xml"; Layout.preferredWidth:22; Layout.preferredHeight:22; ink:"#91c4ff" }
                Text { text: panel.inWork ? "后台 Code" : "全栈开发师"; color:Theme.textPrimary; font.pixelSize:20; font.weight:Font.DemiBold }
                Item { Layout.fillWidth:true }
                GlassButton { material:panel.material; glyph:"x"; quiet:true; tip:"关闭"; onClicked:panel.close() }
            }
            Text {
                Layout.fillWidth:true; textFormat:Text.PlainText; elide:Text.ElideMiddle
                text:(panel.inWork?"Work   /   ":"Code   /   ")+workbench.workspace; color:Theme.textMuted; font.pixelSize:12
            }
            RowLayout {
                Layout.fillWidth:true; spacing:8
                GlassButton {
                    objectName:"stackSingle"; Layout.fillWidth:true; Layout.preferredWidth:1; Layout.preferredHeight:42
                    material:panel.material; text:"全栈模式"; glyph:"code-xml"; selected:!panel.parallel
                    onClicked:panel.mode="single"
                }
                GlassButton {
                    objectName:"stackSplit"; Layout.fillWidth:true; Layout.preferredWidth:1; Layout.preferredHeight:42
                    material:panel.material; text:"前后端并行"; glyph:"git-branch"; selected:panel.parallel
                    onClicked:panel.mode="split"
                }
            }
            ColumnLayout {
                visible: !panel.parallel
                Layout.fillWidth:true; spacing:10
                Text {
                    Layout.fillWidth:true; wrapMode:Text.Wrap; font.pixelSize:14; color:Theme.textSecondary
                    text:panel.inWork ? "你仍在 Work 中对话。需要委派时，Agent 会先拆分步骤和验收项，再交给所选模型执行。" : "一个模型负责界面、接口和联调。"
                }
                StackModelChoice {
                    id:mainChoice; objectName:"workCodeExecutor"; Layout.fillWidth:true; Layout.preferredHeight:40
                    model:panel.choices
                    currentIndex:panel.choices.findIndex(row=>row.key===panel.executor)
                    onActivated:panel.executor=currentValue
                    Accessible.name:"Code 执行模型"
                }
            }
            ColumnLayout {
                Layout.fillWidth:true; visible:panel.parallel; spacing:8
                Label { text:"前端   ·   界面与交互"; color:"#94c5ff"; font.weight:Font.DemiBold }
                StackModelChoice {
                    id:frontChoice; objectName:"frontendModelChoice"; Layout.fillWidth:true; Layout.preferredHeight:39
                    model:panel.choices
                    currentIndex:panel.choices.findIndex(row=>row.key===panel.front)
                    onActivated:panel.front=currentValue
                    Accessible.name:"前端模型"
                }
                Label { text:"后端   ·   服务与数据"; color:"#79e0cb"; font.weight:Font.DemiBold; Layout.topMargin:4 }
                StackModelChoice {
                    id:backChoice; objectName:"backendModelChoice"; Layout.fillWidth:true; Layout.preferredHeight:39
                    model:panel.choices
                    currentIndex:panel.choices.findIndex(row=>row.key===panel.back)
                    onActivated:panel.back=currentValue
                    Accessible.name:"后端模型"
                }
                Text {
                    Layout.fillWidth:true; font.pixelSize:12; wrapMode:Text.Wrap; color:"#ffc487"
                    visible: frontChoice.currentIndex < 0 || backChoice.currentIndex < 0
                    text:"原模型已移除，请重新选择。"
                }
                Label { text:"共享接口约定（可选）"; color:Theme.textSecondary; Layout.topMargin:4 }
                TextField {
                    id:contract; objectName:"fullstackContract"; Layout.fillWidth:true; Layout.preferredHeight:38
                    maximumLength:3200; placeholderText:"例  GET /api/cards 返回 { items: [] }"
                    placeholderTextColor:"#8294aa"; color:"#ebf4ff"; leftPadding:12; selectByMouse:true
                    Accessible.name:"共享接口约定"
                    background:Rectangle { radius:8; color:"#101926"; border.color:contract.activeFocus?"#86baff":"#354457" }
                }
                Text {
                    Layout.fillWidth:true; font.pixelSize:12; wrapMode:Text.Wrap; color:Theme.textMuted; lineHeight:1.2
                    text:"两端各自请求模型，共享任务、已选项目上下文和接口约定。同一文件只由一端写入。命令和项目测试在 Code 中单独运行。"
                }
            }
            Text {
                Layout.fillWidth:true; visible:panel.inWork; wrapMode:Text.Wrap; color:Theme.textMuted; font.pixelSize:12
                text:controller.templates.activeId==="reviewer" ?
                    "本次只调整接收配置。转交审查报告时仍需逐次批准。" :
                    "这里与 Code 共用执行配置、已授权 MCP、插件和技能。应用设置不会发送消息。"
            }
            RowLayout {
                Layout.fillWidth:true
                GlassButton { material:panel.material; quiet:true; text:"恢复普通 Code"; visible:!panel.inWork && panel.state.fullstack?.mode !== "standard"; enabled:!panel.state.busy
                    onClicked:{workbench.codingAction("fullstack", JSON.stringify({mode:"standard"})); panel.close()} }
                Item { Layout.fillWidth:true }
                GlassButton { material:panel.material; text:"取消"; onClicked:panel.close() }
                GlassButton { objectName:"applyFullstack"; material:panel.material; text:panel.inWork?"保存设置":"应用到 Code"; primary:true; enabled:panel.canSave; onClicked:panel.save() }
            }
        }
    }
}
