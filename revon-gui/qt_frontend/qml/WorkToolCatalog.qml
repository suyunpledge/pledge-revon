import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: panel
    objectName: "workToolCatalog"
    required property var material
    required property var service
    required property bool changesAllowed
    required property bool chatMode
    property string category: "全部"
    property bool codeMode: false
    readonly property bool sciencePage: !codeMode && !chatMode && category === "科研助手"
    readonly property bool hasLibrary: !codeMode && !chatMode && service.rows.some(row => row.category === "科研助手")
    readonly property bool universePage: hasLibrary && category === "ToolUniverse"
    readonly property bool general: !codeMode && !controller.templates.activeId && controller.templates.specialties.length>0
    readonly property var filtered: {
        if (!visible) return []
        const term = search.text.trim().toLowerCase()
        const rows=Array.from(service.rows)
        if(general && (category==="专业助手" || (term && category==="全部"))){
            for(const p of controller.templates.specialties)rows.push({id:p.role,label:p.name,description:p.detail,
                 category:"专业助手",intro:true,mode:p.mode})
        }
        return rows.filter(row => (category === "全部" || row.category === category)
            && (!term || (row.label + " " + row.id + " " + row.description).toLowerCase().includes(term)))
    }
    anchors.centerIn: parent
    width: Math.min(680, parent.width - 48)
    height: Math.min(universePage ? 704 : 630, parent.height - 48)
    padding: 20
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: "#7705080d" }
    background: GlassSurface { material: panel.material; radius: 24; tint: "#e11c2430" }
    onOpened: { category = "全部"; search.clear(); if(codeMode)service.refreshProject(); else service.refresh(); search.forceActiveFocus() }

    contentItem: ColumnLayout {
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            Text { Layout.fillWidth: true; text:panel.codeMode?"项目共享工具": panel.chatMode ? "Chat 工具" : "Work 工具"; color: "#eef2f7"; font.pixelSize: 20; font.weight: Font.DemiBold }
            GlassButton {
                objectName: "toggleWorkTools"
                material: panel.material; glyph: "blocks"; tip: "影响 Chat、Work 和 Code 的共享扩展"; text: panel.service.enabled ? "调用已开启" : "调用已关闭"
                selected: panel.service.enabled; enabled: panel.changesAllowed
                onClicked: panel.service.setEnabled(!panel.service.enabled)
            }
            GlassButton { material: panel.material; glyph: "x"; tip: "关闭"; onClicked: panel.close() }
        }
        Text {
            visible:panel.codeMode
            Layout.fillWidth:true; wrapMode:Text.Wrap; color:Theme.textMuted; font.pixelSize:12
            text:workbench.permission==="sandbox" ? "当前为沙箱运行。连接器需按原权限切换至手动批准或完全访问。" :
                 workbench.hasUnsavedDocuments ? "编辑器有未保存内容，本轮只读。保存后可使用已授权的连接器。" :
                 "这些扩展与 Work 共用项目授权和开关。请在连接器页配对并发现 MCP 工具。"
        }
        TextField {
            id: search
            objectName: "workToolSearch"
            Layout.fillWidth: true; Layout.preferredHeight: 40
            placeholderText: panel.universePage ? "搜索科研工具，例如卡方检验、地震、WorldBank" : "搜索名称或工具标识"
            color: "#edf1f5"; placeholderTextColor: "#9daab9"
            leftPadding: 12; selectByMouse: true
            background: GlassSurface { material: panel.material; radius: 10; emphasis: search.activeFocus ? 0.65 : 0 }
        }
        Flow {
            Layout.fillWidth: true; spacing: 6
            Repeater {
                model: {
                    if (!panel.visible) return []
                    if (panel.codeMode) return ["全部", "连接器", "项目插件", "后台 Code"]
                    const available=new Set(panel.service.rows.map(r=>r.category))
                    const groups=["全部",...["计算","附件阅读","文本","搜索","文件与代码","媒体","3D 建模","Sagix 浏览器","连接器","项目插件","后台 Code","其他"].filter(k=>available.has(k))]
                    if (panel.general)groups.splice(1,0,"专业助手")
                    if (panel.chatMode && available.has("转到 Work"))groups.splice(1,0,"转到 Work")
                    if (available.has("办公助手"))groups.splice(1,0,"办公助手")
                    if (panel.service.rows.some(row => row.category === "AI 课堂"))
                        groups.splice(1, 0, "AI 课堂")
                    if (panel.service.rows.some(row => row.category === "写作助手"))
                        groups.splice(1, 0, "写作助手")
                    if (panel.hasLibrary)
                        groups.splice(1, 0, "科研助手", "ToolUniverse")
                    if (panel.service.rows.some(row => row.category === "对话卡片"))
                        groups.splice(1, 0, "对话卡片")
                    return groups
                }
                GlassButton {
                    required property string modelData
                    objectName: "workCategory_" + modelData
                    material: panel.material; text: modelData; height: 30
                    selected: panel.category === modelData
                    onClicked: {
                        if (panel.universePage || modelData === "ToolUniverse") search.clear()
                        panel.category = modelData
                    }
                }
            }
        }
        Loader {
            active: panel.visible && panel.universePage
            visible: active
            Layout.fillWidth: true; Layout.fillHeight: true
            sourceComponent: UniversePane {
                settings: panel.service
                material: panel.material
                query: search.text
                editable: panel.changesAllowed
                onPicked: panel.close()
                onFilterRequested: text => search.text = text
            }
        }
        RowLayout {
            visible: panel.sciencePage
            Layout.fillWidth: true
            spacing: 7
            Text { text: "检索来源"; color: Theme.textSecondary; font.pixelSize: 13; rightPadding: 6 }
            Repeater {
                model: panel.sciencePage ? panel.service.scienceOptions.filter(name => name !== "ToolUniverse") : []
                GlassButton {
                    required property string modelData
                    objectName: "scienceSource_" + modelData
                    material: panel.material
                    Layout.preferredHeight: 32
                    text: modelData
                    selected: panel.service.scienceSources.includes(modelData)
                    glyph: selected ? "check" : ""
                    enabled: panel.changesAllowed && panel.service.enabled
                    tip: (selected ? "停用 " : "启用 ") + modelData + " 学术检索"
                    Accessible.name: modelData + (selected ? " 已启用" : " 已停用")
                    onClicked: panel.service.setScienceSource(modelData, !selected)
                }
            }
            Item { Layout.fillWidth: true }
        }
        Text {
            visible: panel.sciencePage && (panel.service.error === "无法保存学术来源。" || !panel.service.scienceSources.length)
            text: panel.service.error === "无法保存学术来源。" ? panel.service.error : "学术检索已停用，仍可回读已有记录、整理引用和计算统计。"
            Layout.fillWidth: true
            color: Theme.textSecondary; font.pixelSize: 12
        }
        RowLayout {
            visible: !panel.sciencePage && !panel.universePage
            Layout.fillWidth: true
            GlassButton { material: panel.material; visible: !panel.chatMode && !panel.codeMode && panel.category!=="专业助手"; quiet: true; text: "全部启用"; enabled: panel.changesAllowed && panel.service.enabled; onClicked: panel.service.setAll(true) }
            GlassButton { material: panel.material; visible: !panel.chatMode && !panel.codeMode && panel.category!=="专业助手"; quiet: true; text: "全部关闭"; enabled: panel.changesAllowed && panel.service.enabled; onClicked: panel.service.setAll(false) }
            Text {
                Layout.fillWidth: true
                text: panel.general && panel.category==="专业助手"?(panel.chatMode?"可在 Chat 转入学习、写作或办公。其他专业任务需确认后转到 Work。":"以下是专业能力介绍。通用助手需要你确认转入后才可使用相应的专属工具。"):panel.service.loading ? "正在读取网关工具…" : panel.service.error
                color: "#b5c0cd"; font.pixelSize: 12; elide: Text.ElideRight
            }
        }
        AppListView {
            id: tools
            visible: !panel.universePage
            Layout.fillWidth: true; Layout.fillHeight: true
            model: panel.universePage ? [] : panel.filtered; clip: true; spacing: 7
            delegate: Item {
                id: entry
                required property var modelData
                readonly property bool cardTool: !panel.codeMode && modelData.id === "keystone_show_card"
                readonly property bool intro: !!modelData.intro
                objectName:intro?"specialty_"+modelData.id:""
                width: tools.rowWidth; height: panel.sciencePage ? 54 : 62
                GlassSurface { anchors.fill: parent; material: panel.material; radius: 12; tint: "#25384350" }
                RowLayout {
                    anchors.fill: parent; anchors.margins: 10; spacing: 12
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 4
                        Text {
                            Layout.fillWidth: true; text: modelData.label; textFormat: Text.PlainText
                            elide: Text.ElideRight; color: entry.cardTool ? Theme.auroraTeal : "#ebf0f6"; font.pixelSize: 14
                            font.weight: entry.cardTool ? Font.DemiBold : Font.Normal
                        }
                        Text {
                            Layout.fillWidth: true; text: modelData.description || modelData.id; textFormat: Text.PlainText
                            elide: Text.ElideRight; color: "#a3b0bf"; font.pixelSize: 11
                        }
                    }
                    Text {
                        visible:entry.intro;text:entry.modelData.mode==="work"?"Work · 需确认":"Chat · 需确认"
                        font.pixelSize:12;color:Theme.auroraTeal
                    }
                    GlassButton {
                        visible:!entry.intro
                        objectName: entry.intro?"":"workTool_" + modelData.id
                        material: panel.material; height: 32
                        text: !modelData.available ? "权限不可用" : !selected ? "已关闭" : entry.cardTool ? "自动选用" : "已启用"
                        tip: entry.cardTool ? "开启后，模型会根据对话选择卡片或文字。Chat 和 Work 共用此开关。" : ""
                        selected: !entry.intro && modelData.available && modelData.enabled && panel.service.enabled
                        enabled: !entry.intro && panel.changesAllowed && panel.service.enabled && modelData.available
                        Accessible.name: modelData.label + " · " + text
                        onClicked: panel.service.setTool(modelData.id, !modelData.enabled)
                    }
                }
            }
        }
        Text {
            Layout.fillWidth: true; visible: !panel.universePage && !panel.service.loading && !panel.filtered.length
            text: "没有匹配的工具"; color: "#a3b0bf"; font.pixelSize: 13
        }
    }
}
