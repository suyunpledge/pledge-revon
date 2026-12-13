import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

Popup {
    id: panel
    objectName: "skillsDialog"
    required property var material
    required property var service
    signal managePlugins()
    property string inspected: ""
    readonly property var detail: service.rows.find(row => row.id === inspected) || null
    width: parent ? Math.min(620, parent.width - 32) : 620
    height: parent ? Math.min(540, parent.height - 32) : 540
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.round((parent.height - height) / 2) : 0
    padding: 18; modal: true; focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: "#7705080d" }
    background: GlassSurface { material: panel.material; radius: 20; tint: "#ee192530" }
    onAboutToShow: {
        service.refresh()
        showSkill(service.activeId || (service.rows.length ? service.rows[0].id : ""))
    }
    function showSkill(key) {
        inspected = key
        if (detail && detail.available) service.preview(key)
    }
    FileDialog {
        id: picker; title: "导入技能说明"; fileMode: FileDialog.OpenFile
        nameFilters: ["技能说明 (SKILL.md)"]
        onAccepted: { panel.inspected = ""; panel.service.importFile(selectedFile) }
    }
    contentItem: ColumnLayout {
        spacing: 9
        RowLayout {
            Layout.fillWidth: true
            Text { Layout.fillWidth: true; text: "技能"; font.pixelSize: 20; font.weight: Font.DemiBold; color: Theme.textPrimary }
            GlassButton { material: panel.material; glyph: "plus"; text: "导入 SKILL.md"; onClicked: picker.open() }
            GlassButton { material: panel.material; glyph: "x"; tip: "关闭"; onClicked: panel.close() }
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.textSecondary; font.pixelSize: 12
            text: "所选技能用于此工作区后续的 Chat、Work 和 Code 任务。"
        }
        AppListView {
            id: list; objectName: "skillList"; Layout.fillWidth: true
            Layout.preferredHeight: Math.min(174, Math.max(54, contentHeight))
            clip: true; spacing: 3; model: panel.service.rows
            delegate: GlassRow {
                required property var modelData
                material: panel.material; width: list.rowWidth; height: 40
                glyph: "book-open"; illustrated: true; text: modelData.name; checked: panel.inspected === modelData.id
                status: panel.service.activeId === modelData.id ? "已选择" : modelData.source
                actionGlyph: panel.service.activeId === modelData.id ? "check" : "chevron-right"
                onClicked: panel.showSkill(modelData.id)
            }
            Text {
                visible: list.count === 0; text: "还没有技能，可导入一份 SKILL.md。"
                color: Theme.textMuted; font.pixelSize: 12; anchors.centerIn: parent
            }
        }
        Text {
            Layout.fillWidth: true; visible: !!panel.detail; textFormat: Text.PlainText
            text: panel.detail ? panel.detail.summary : ""; color: Theme.textPrimary
            wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
        }
        ScrollView {
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            TextArea {
                objectName: "skillInstructions"; readOnly: true; selectByMouse: true; wrapMode: TextEdit.Wrap
                textFormat: TextEdit.PlainText; color: Theme.textSecondary; font.pixelSize: 13
                text: !panel.detail ? "" : panel.detail.available ? panel.service.body :
                    "此技能尚未启用或缺少当前工作区的授权。插件可在插件市场管理，个人能力库沿用 Revon CLI 的信任设置。"
            }
        }
        Text {
            visible: !!panel.service.notice; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText
            text: panel.service.notice; color: Theme.textSecondary; font.pixelSize: 12
        }
        RowLayout {
            Layout.fillWidth: true
            GlassButton { material: panel.material; glyph: "blocks"; illustrated: true; text: "插件市场"; quiet: true; onClicked: panel.managePlugins() }
            Item { Layout.fillWidth: true }
            GlassButton {
                material: panel.material; text: "清除选择"; quiet: true; enabled: !!panel.service.activeId
                onClicked: { if (panel.service.select("")) panel.close() }
            }
            GlassButton {
                objectName: "selectSkill"; material: panel.material; glyph: "check"; text: "使用技能"; primary: true
                enabled: !!panel.detail && panel.detail.available
                onClicked: { if (panel.service.select(panel.inspected)) panel.close() }
            }
        }
    }
}
