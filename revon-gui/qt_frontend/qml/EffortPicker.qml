import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// 保留基础档位，按当前模型追加超高与极限，末档仍是任务沉思。
// 模型不支持分档时只剩「默认」与「沉思」，并说明原因。
Popup {
    id: picker
    objectName: "effortPicker"
    required property var material
    required property var service
    required property string modelTitle
    required property url modelIcon
    readonly property var levels: ["off", "low", "medium", "high", "xhigh", "max", "contemplate"]
        .filter(level => (level !== "xhigh" && level !== "max") || allowed.indexOf(level) >= 0)
    readonly property var labels: ({off: "默认", low: "轻量", medium: "标准", high: "深入", xhigh: "超高", max: "极限", contemplate: "沉思"})
    readonly property var notes: ({
        off: "不发送思考参数，由模型自行决定。",
        low: "响应更快，适合简单问答与改写。",
        medium: "速度与深度均衡，适合日常任务。",
        high: "更充分地推理，适合复杂代码与规划。",
        xhigh: "使用 xhigh 推理，适合复杂工程与多步分析。",
        max: "使用 max 推理，耗时和套餐消耗可能增加。",
        contemplate: "使用深入档或可用的较低档位，先进行多轮任务推敲，再动手。"
    })
    readonly property var allowed: service.reasoningLevels
    readonly property string current: service.effectiveReasoning
    readonly property bool usable: !service.busy
    focus: true
    popupType: Popup.Item
    margins: 12; padding: 18
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    background: GlassSurface { material: picker.material; radius: 20; emphasis: 0.4 }

    function nearestAllowed(index) {
        let best = picker.allowed[0], gap = 99
        for (let i = 0; i < picker.allowed.length; ++i) {
            const d = Math.abs(picker.levels.indexOf(picker.allowed[i]) - index)
            if (d < gap) { gap = d; best = picker.allowed[i] }
        }
        return best
    }
    function choose(level) {
        if (!picker.usable || picker.allowed.indexOf(level) < 0) return
        picker.service.setReasoning(level)
    }

    contentItem: Column {
        spacing: 12
        RowLayout {
            width: parent.width; spacing: 8
            Glyph { name: "gauge"; ink: Theme.accent; Layout.preferredWidth: 17; Layout.preferredHeight: 17 }
            Text { text: "思考强度"; color: Theme.textPrimary; font.pixelSize: 15; font.weight: Font.DemiBold }
            Item { Layout.fillWidth: true }
            Image {
                objectName: "effortModelIcon"
                source: picker.modelIcon; visible: status === Image.Ready
                Layout.preferredWidth: 17; Layout.preferredHeight: 17; fillMode: Image.PreserveAspectFit
                sourceSize: Qt.size(Math.ceil(17 * Screen.devicePixelRatio), Math.ceil(17 * Screen.devicePixelRatio))
            }
            Text {
                objectName: "effortModelTitle"
                Layout.maximumWidth: Math.max(64, parent.width - 136); elide: Text.ElideMiddle
                text: picker.modelTitle; textFormat: Text.PlainText; color: Theme.textMuted; font.pixelSize: 12
                ToolTip.visible: truncated && hover.hovered; ToolTip.delay: 650; ToolTip.text: text
                HoverHandler { id: hover }
            }
        }
        GlassSlider {
            id: track
            objectName: "effortSlider"
            width: parent.width; height: 44
            prominent: true
            from: 0; to: picker.levels.length - 1; stepSize: 1; snapMode: Slider.SnapAlways
            enabled: picker.usable
            material: picker.material
            stops: picker.levels.map(level => picker.allowed.indexOf(level) >= 0)
            Binding {
                target: track; property: "value"; value: picker.levels.indexOf(picker.current)
                when: !track.pressed; restoreMode: Binding.RestoreNone
            }
            function moveAllowed(direction) {
                for (let i = picker.levels.indexOf(picker.current) + direction;
                     i >= 0 && i < picker.levels.length; i += direction) {
                    if (picker.allowed.indexOf(picker.levels[i]) >= 0) {
                        picker.choose(picker.levels[i])
                        break
                    }
                }
            }
            Keys.onRightPressed: moveAllowed(mirrored ? -1 : 1)
            Keys.onLeftPressed: moveAllowed(mirrored ? 1 : -1)
            onMoved: {
                const level = picker.nearestAllowed(Math.round(value))
                if (level !== picker.service.reasoning) picker.service.setReasoning(level)
            }
            Accessible.name: "思考强度"
        }
        Item {
            objectName: "effortLabels"
            width: parent.width; height: 20
            Repeater {
                model: picker.levels
                Text {
                    required property string modelData
                    required property int index
                    readonly property bool ok: picker.allowed.indexOf(modelData) >= 0
                    readonly property real fraction: index / (picker.levels.length - 1)
                    readonly property real center: track.centerAt(track.mirrored ? 1 - fraction : fraction)
                    width: Math.min(parent.width / picker.levels.length, 2 * center, 2 * (parent.width - center))
                    x: center - width / 2; height: parent.height
                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                    text: picker.labels[modelData]
                    color: picker.current === modelData ? (modelData === "contemplate" ? Theme.ember : Theme.textPrimary) : ok ? Theme.textSecondary : Theme.textDim
                    font.pixelSize: 12; font.weight: picker.current === modelData ? Font.DemiBold : Font.Normal
                    font.strikeout: !ok && picker.service.reasoningSupported
                    TapHandler { enabled: parent.ok && picker.usable; onTapped: picker.choose(parent.modelData) }
                    HoverHandler { enabled: parent.ok && picker.usable; cursorShape: Qt.PointingHandCursor }
                }
            }
        }
        Text {
            width: parent.width; wrapMode: Text.Wrap
            text: picker.notes[picker.current] || ""
            color: Theme.textSecondary; font.pixelSize: 12
        }
        Text {
            objectName: "effortHint"
            width: parent.width; wrapMode: Text.Wrap
            visible: text.length > 0
            text: picker.service.reasoningSupported
                  ? (picker.service.reasoning !== picker.current
                     ? "所选「" + picker.labels[picker.service.reasoning] + "」此模型不支持，将按「" + picker.labels[picker.current] + "」发送。" + " " + picker.service.reasoningHint
                     : picker.service.reasoningHint)
                  : picker.service.reasoningHint + (picker.current === "contemplate" ? "「沉思」仍会开启任务沉思。" : "")
            color: picker.service.reasoningSupported ? Theme.textMuted : Theme.warningText; font.pixelSize: 11
        }
    }
}
