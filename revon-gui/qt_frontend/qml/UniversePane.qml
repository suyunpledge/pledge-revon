import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: library
    required property var settings
    required property var material
    required property string query
    required property bool editable
    signal picked()
    signal filterRequested(string text)
    readonly property var broker: settings.universe
    readonly property bool libraryEnabled: settings.scienceSources.includes("ToolUniverse")
    readonly property bool canRun: libraryEnabled && settings.enabled && settings.rows.some(r => r.id === "keystone_science_run" && r.enabled && r.available)
    property var results: ({tools: []})
    property var detail: null
    property string chosen: ""
    property int offset: 0
    spacing: 8

    function browse(start) {
        detail = null
        chosen = ""
        offset = Math.max(0, start)
        results = broker.search(query.trim(), offset)
        entries.positionViewAtBeginning()
    }
    Component.onCompleted: browse(0)
    onQueryChanged: delay.restart()
    Timer { id: delay; interval: 130; onTriggered: library.browse(0) }
    Connections {
        target: library.settings
        function onChanged() { delay.restart() }
    }
    RowLayout {
        Layout.fillWidth: true; spacing: 8
        Glyph { name: "flask-conical"; illustrated: true; width: 20; height: 20 }
        Text { text: "ToolUniverse " + library.broker.version; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.textPrimary }
        Text {
            Layout.fillWidth: true
            text: library.broker.busy ? library.broker.note : library.broker.installed ? "基础运行库已就绪" : "首次执行时按需安装"
            color: library.broker.installed ? Theme.auroraTeal : Theme.textSecondary
            font.pixelSize: 12; elide: Text.ElideRight
        }
        GlassButton {
            objectName: "prepareUniverse"
            material: library.material; Layout.preferredHeight: 32
            visible: !library.broker.installed || library.broker.busy
            enabled: library.broker.busy || (library.canRun && library.editable)
            text: library.broker.busy ? "取消下载" : "预先下载"
            onClicked: library.broker.busy ? library.broker.cancel() : library.broker.prepare()
        }
        GlassButton {
            objectName: "universeSwitch"
            material: library.material; Layout.preferredHeight: 32
            enabled: library.editable && !library.broker.busy
            selected: library.libraryEnabled; text: library.libraryEnabled ? "已启用" : "已关闭"
            onClicked: library.settings.setScienceSource("ToolUniverse", !library.libraryEnabled)
        }
    }
    Text {
        Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 12; color: Theme.textSecondary
        text: library.broker.note && !library.broker.busy && !library.broker.installed ? library.broker.note :
              "已索引 " + library.broker.total + " 项，本机支持 " + library.broker.capacity + " 项。搜索与查看参数均在本机完成。"
    }
    RowLayout {
        visible: !library.detail && library.libraryEnabled
        Layout.fillWidth: true; spacing: 4
        Repeater {
            model: ["统计分析","文献与引用","开放数据","天文与物理","地球与环境","社会与经济","知识与资源"]
            GlassButton {
                required property string modelData
                objectName: "universeFilter_" + modelData
                Layout.preferredHeight: 29; Layout.fillWidth: true
                material: library.material; text: modelData; embedded: true
                selected: library.query === modelData
                onClicked: library.filterRequested(selected ? "" : modelData)
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !library.detail
        Text {
            Layout.fillWidth: true
            text: library.results.notice || (library.query.trim() ? "找到 " + (library.results.matches || 0) + " 项" : "当前可用 · " + (library.results.matches || 0) + " 项")
            color: Theme.textPrimary; font.pixelSize: 13; font.weight: Font.Medium; wrapMode: Text.Wrap
        }
        GlassButton {
            material: library.material; glyph: "chevron-left"; quiet: true
            Layout.preferredHeight: 28; enabled: library.offset > 0; tip: "上一页"
            onClicked: library.browse(library.offset - 6)
        }
        Text { text: Math.floor(library.offset / 6) + 1 + " / " + Math.max(1,Math.ceil((library.results.matches || 0)/6)); color: Theme.textSecondary; font.pixelSize:12 }
        GlassButton {
            objectName: "universeNext"
            material: library.material; glyph: "chevron-right"; quiet: true
            Layout.preferredHeight: 28; enabled: !!library.results.next_offset; tip: "下一页"
            onClicked: library.browse(library.results.next_offset)
        }
    }
    AppListView {
        id: entries
        objectName: "universeResults"
        visible: !library.detail
        Layout.fillWidth: true; Layout.fillHeight: true
        clip: true; spacing: 6
        model: library.results.tools || []
        delegate: AbstractButton {
            id: item
            required property var modelData
            width: entries.rowWidth; height: 48; hoverEnabled: true
            objectName: "universeItem_" + modelData.tool.slice(3)
            Accessible.name: modelData.tool + " " + modelData.category
            background: Rectangle {
                radius: 11; color: item.hovered || item.visualFocus ? "#334f83c8" : "#13b4d6ff"
                border.color: item.visualFocus ? Theme.focusRing : "#22c3daff"
            }
            contentItem: RowLayout {
                spacing: 10
                Item { Layout.preferredWidth: 1 }
                ColumnLayout {
                    Layout.fillWidth: true; spacing: 2
                    Text { Layout.fillWidth: true; text: item.modelData.tool.slice(3); textFormat: Text.PlainText; elide: Text.ElideRight; color: Theme.textPrimary; font.pixelSize: 13; font.weight: Font.Medium }
                    Text { Layout.fillWidth: true; text: item.modelData.description; textFormat: Text.PlainText; elide: Text.ElideRight; color: Theme.textSecondary; font.pixelSize: 11 }
                }
                Text { text: item.modelData.category; font.pixelSize: 12; color: Theme.auroraTeal }
                Glyph { name: "chevron-right"; width: 14; height: 14 }
                Item { Layout.preferredWidth: 1 }
            }
            onClicked: {
                library.chosen = modelData.tool
                library.detail = library.broker.inspectTool(modelData.tool)
                params.positionViewAtBeginning()
            }
        }
    }
    RowLayout {
        visible: !!library.detail; Layout.fillWidth: true
        GlassButton {
            material: library.material; glyph: "chevron-left"; text: "返回"; quiet: true; Layout.preferredHeight: 32
            onClicked: library.detail = null
        }
        Text {
            Layout.fillWidth: true; color: Theme.textPrimary; font.pixelSize: 14; font.weight: Font.DemiBold
            text: library.detail?.title || "工具参数"; textFormat: Text.PlainText; elide: Text.ElideRight
        }
        Text { text: library.detail?.mode || ""; color: Theme.auroraTeal; font.pixelSize: 12 }
        GlassButton {
            objectName: "useUniverseTool"
            material: library.material; Layout.preferredHeight: 34
            text: "加入输入框"; selected: true; enabled: library.canRun && library.editable && !!library.detail?.title
            tip: "将工具名添加到当前草稿，不会自动发送"
            onClicked: if (library.broker.useTool(library.chosen)) library.picked()
        }
    }
    Text {
        Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.textSecondary; font.pixelSize: 12; textFormat: Text.PlainText
        visible: !!library.detail
        text: library.detail?.error || library.detail?.description || ""
    }
    AppListView {
        id: params
        visible: !!library.detail; Layout.fillHeight: true; Layout.fillWidth: true
        clip: true; spacing: 10
        model: library.detail?.fields || []
        delegate: Column {
            required property var modelData
            width: params.rowWidth; spacing: 4
            Text { color: Theme.textPrimary; font.pixelSize: 13; font.weight: Font.DemiBold; textFormat: Text.PlainText
                text: modelData.key + "   " + modelData.kind + (modelData.required ? "   必填" : "   可选") }
            Text { width: parent.width; color: Theme.textSecondary; font.pixelSize: 12; wrapMode: Text.Wrap; textFormat: Text.PlainText
                text: modelData.description; visible: !!text }
        }
    }
}
