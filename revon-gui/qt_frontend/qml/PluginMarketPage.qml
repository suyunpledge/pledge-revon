import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: market
    objectName: "page_tools"
    required property var material
    PageSnapshot { id: source; pageKey: "tools" }
    readonly property var catalog: source.data
    property string section: "all"
    property bool managing: false
    property bool showResult: false
    component MarketField: TextField {
        id: field
        height: 36
        color: Theme.textPrimary; placeholderTextColor: Theme.textMuted; selectByMouse: true
        font.pixelSize: Theme.labelSize
        leftPadding: 12; rightPadding: 12
        Accessible.name: placeholderText
        background: GlassSurface {
            material: market.material; radius: 12; tint: "#1c223042"
            emphasis: field.activeFocus ? 0.65 : 0
        }
    }
    readonly property string resultText: catalog.result || ""
    onResultTextChanged: showResult = !!resultText
    function invoke(key, id = "") {
        workbench.pageAction("tools", key, JSON.stringify({id: id, path: directory.text, capabilities: capabilities.text}))
        if (key === "inspect" || managing) showResult = true
    }
    readonly property var matchingRows: {
        const query = search.text.trim().toLowerCase()
        return (catalog.rows || []).filter(row => {
            const seat = row.id.startsWith("seat:")
            return (section === "seats" ? seat : !seat &&
                    (section === "all" || (section === "installed" ? row.installed : row.state === "available"))) &&
                   (!query || [row.id, row.title, row.subtitle].join(" ").toLowerCase().includes(query))
        })
    }

    GlassSurface {
        anchors.fill: parent
        material: market.material
        radius: 20
        tint: "#201e2b3c"
        emphasis: 0.14
    }

    ColumnLayout {
        anchors.fill: parent; anchors.margins: 20; spacing: 12
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            Text { text: "插件市场"; color: Theme.textPrimary; font.pixelSize: 20; font.weight: Font.DemiBold }
            Item { Layout.fillWidth: true }
            GlassButton { material: market.material; glyph: "refresh-cw"; text: "刷新在线目录"; enabled: !workbench.busy; onClicked: market.invoke("sync") }
            GlassButton { material: market.material; glyph: "sliders-horizontal"; text: "管理"; selected: market.managing; onClicked: market.managing = !market.managing }
        }
        Item {
            Layout.fillWidth: true; Layout.preferredHeight: 38
            MarketField {
                id: search; objectName: "marketSearch"; anchors.fill: parent
                leftPadding: 36
                placeholderText: "搜索插件名称、功能或标识"
            }
            Glyph {
                x: 12; anchors.verticalCenter: parent.verticalCenter
                name: "search"; illustrated: true; emphasized: search.activeFocus
                width: 16; height: 16
            }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            Repeater {
                model: [{key:"all", label:"全部插件"}, {key:"installed", label:"已安装"},
                        {key:"available", label:"可安装"}, {key:"seats", label:"运行席位"}]
                GlassButton {
                    required property var modelData
                    material: market.material; text: modelData.label; height: 34; cornerRadius: 11
                    selected: market.section === modelData.key; quiet: !selected
                    onClicked: market.section = modelData.key
                }
            }
            Item { Layout.fillWidth: true }
            Text { text: market.matchingRows.length + " 项"; color: Theme.textMuted; font.pixelSize: Theme.captionSize }
        }
        Item {
            visible: market.managing; Layout.fillWidth: true
            Layout.preferredHeight: manageCol.implicitHeight + 24
            GlassSurface { anchors.fill: parent; material: market.material; radius: 14; tint: "#26223146" }
            ColumnLayout {
                id: manageCol; anchors.fill: parent; anchors.margins: 12; spacing: 8
                Text { Layout.fillWidth: true; text: market.catalog.hint || ""; color: Theme.textMuted; wrapMode: Text.Wrap; font.pixelSize: Theme.captionSize }
                RowLayout {
                    Layout.fillWidth: true; spacing: 8
                    MarketField { id: directory; Layout.fillWidth: true; placeholderText: "本地插件目录" }
                    GlassButton { material: market.material; text: "导入插件"; primary: true; enabled: !!directory.text.trim() && !workbench.busy; onClicked: market.invoke("installDir") }
                }
                MarketField { id: capabilities; Layout.fillWidth: true; placeholderText: "授权能力，用逗号分隔（留空使用全部声明能力）" }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Repeater {
                        model: (market.catalog.actions || []).filter(a => !["filter","installDir","sync"].includes(a.key))
                        GlassButton { required property var modelData; material: market.material; height: 32; text: modelData.label; enabled: !workbench.busy; onClicked: market.invoke(modelData.key) }
                    }
                }
            }
        }
        ListView {
            id: list; objectName: "marketList"; Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            reuseItems: true; cacheBuffer: 80; spacing: 8
            model: market.matchingRows
            ScrollBar.vertical: AppScrollBar {}
            delegate: Item {
                id: entry; objectName: "marketEntry"; required property var modelData
                width: Math.max(0, list.width - 14); height: details.implicitHeight + 24
                GlassSurface {
                    anchors.fill: parent
                    material: market.material
                    radius: 14
                    tint: "#24243448"
                    hoverAmount: entryHover.hovered ? 1 : 0
                    pointer: entryHover.point.position
                }
                HoverHandler { id: entryHover }
                ColumnLayout {
                    id: details; x: 14; y: 12; width: Math.max(1, parent.width - 28); spacing: 6
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Text { Layout.fillWidth: true; text: entry.modelData.title; textFormat: Text.PlainText; color: Theme.textPrimary; elide: Text.ElideRight; font.pixelSize: Theme.itemSize; font.weight: Font.DemiBold }
                        Rectangle {
                            visible: !!entry.modelData.installed
                            radius: 999; color: "#286fd69e"; border.color: "#586fd69e"; border.width: 1
                            implicitWidth: badgeText.implicitWidth + 14; implicitHeight: 22
                            Text { id: badgeText; anchors.centerIn: parent; text: "已安装"; color: Theme.successText; font.pixelSize: 11; font.weight: Font.Medium }
                        }
                    }
                    Text { Layout.fillWidth: true; text: entry.modelData.subtitle; textFormat: Text.PlainText; elide: Text.ElideRight; color: Theme.textSecondary; font.pixelSize: Theme.captionSize }
                    Flow {
                        Layout.fillWidth: true; spacing: 8
                        Repeater {
                            model: entry.modelData.actions
                            GlassButton {
                                required property var modelData
                                material: market.material; height: 32; cornerRadius: 10
                                text: modelData.label; enabled: !workbench.busy
                                onClicked: market.invoke(modelData.key, entry.modelData.id)
                            }
                        }
                    }
                }
            }
            Label {
                anchors.centerIn: parent; visible: list.count === 0
                text: search.text ? "没有匹配的插件，试试其他关键词" : "当前分类暂无条目"
                color: Theme.textSecondary
            }
        }
        RowLayout {
            Layout.fillWidth: true; visible: !!market.resultText; spacing: 8
            Text { text: "操作结果"; color: Theme.textSecondary; font.pixelSize: Theme.captionSize; Layout.fillWidth: true }
            GlassButton { material: market.material; height: 30; quiet: true; text: market.showResult ? "收起" : "展开"; onClicked: market.showResult = !market.showResult }
        }
        AppScrollView {
            Layout.fillWidth: true; Layout.preferredHeight: Math.min(140, market.height * 0.22)
            visible: !!market.resultText && market.showResult; clip: true
            TextArea {
                text: market.resultText; readOnly: true; selectByMouse: true; color: Theme.textSecondary; font.pixelSize: Theme.captionSize
                background: Rectangle { color: Theme.bgBase; radius: 10; border.color: Theme.divider; border.width: 1 }
                textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap
            }
        }
    }
}
