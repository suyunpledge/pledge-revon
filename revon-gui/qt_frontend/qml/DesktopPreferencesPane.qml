import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Column {
    id: pane
    required property var service
    property bool english: false
    spacing: 2
    function trLabel(zh, en) { return english ? en : zh }
    Text {
        text: pane.trLabel("桌面与任务", "Desktop and tasks")
        color: Theme.textMuted; font.pixelSize: Theme.captionSize; font.weight: Font.DemiBold
        bottomPadding: 4
    }
    Repeater {
        model: [
            ["startAtLogin", "power", "登录时启动 Revon", "Launch Revon at sign-in", "登录 Windows 后最小化启动。", "Start minimized after signing in to Windows."],
            ["showToolCalls", "workflow", "显示工具调用", "Show tool calls", "在任务消息中查看执行过程和工具结果。", "Show tool progress and results in the conversation."],
            ["promptSuggestions", "sparkles", "下一句建议", "Prompt suggestions", "回复后额外请求一次当前模型，消耗模型额度。按 Tab 填入，不会自动发送。", "Uses one extra request to the current model after a reply. Tab inserts the suggestion without sending."],
            ["attachPastedPaths", "clipboard-paste", "粘贴路径转为附件", "Attach pasted paths", "将粘贴的本地文件引用添加为附件。", "Attach local files when pasting paths or file references."],
            ["notifications", "bell", "系统通知", "Desktop notifications", "任务结束或失败时通知。", "Notify when a task finishes or fails."],
            ["continueUnanswered", "message-circle-question", "无人回答时自动继续", "Continue unanswered questions", "普通问题等待五分钟后以空答案继续。权限审批仍须确认。", "Continue with an empty answer after five minutes. Permission prompts still require approval."],
            ["keepAwake", "coffee", "使用或运行任务时保持唤醒", "Stay awake during use or tasks", "前台使用或任务运行时阻止空闲休眠。手动锁屏后任务继续，系统策略仍生效。", "Prevent idle sleep during use or tasks. Tasks can continue on the lock screen, subject to system policy."]
        ]
        delegate: Item {
            id: row
            required property var modelData
            readonly property string key: modelData[0]
            width: pane.width
            implicitHeight: Math.max(48, labels.implicitHeight + 14)
            height: implicitHeight
            Glyph {
                x: 2; anchors.verticalCenter: parent.verticalCenter
                width: 18; height: 18; name: row.modelData[1]
                ink: toggle.enabled && toggle.checked ? Theme.accent : Theme.textSecondary
            }
            Column {
                id: labels
                anchors.left: parent.left; anchors.leftMargin: 30
                anchors.right: toggle.left; anchors.rightMargin: 8
                anchors.verticalCenter: parent.verticalCenter; spacing: 3
                Text {
                    id: title; width: parent.width; wrapMode: Text.Wrap
                    text: pane.trLabel(row.modelData[2], row.modelData[3]); color: Theme.textPrimary
                    font.pixelSize: 14; font.weight: Font.Medium
                }
                Text {
                    id: detail; width: parent.width; wrapMode: Text.Wrap
                    text: toggle.enabled ? pane.trLabel(row.modelData[4], row.modelData[5])
                                         : pane.trLabel("当前环境不可用", "Unavailable in this environment")
                    color: Theme.textMuted; font.pixelSize: Theme.captionSize
                }
            }
            Switch {
                id: toggle; objectName: "desktopPref_" + row.key
                anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                checked: pane.service[row.key]
                implicitWidth: 48; implicitHeight: 40
                indicator: Rectangle {
                    width: 36; height: 20; radius: 10; anchors.centerIn: parent
                    color: toggle.checked ? Theme.primaryFill : Theme.solidSurface
                    border.width: toggle.visualFocus ? 2 : 1
                    border.color: toggle.visualFocus ? Theme.focusRing : toggle.checked ? Theme.primaryBorder : Theme.solidBorder
                    opacity: toggle.enabled ? 1 : 0.5
                    Rectangle {
                        x: toggle.checked ? 18 : 3; y: 3; width: 14; height: 14; radius: 7
                        color: toggle.checked ? Theme.accentInk : Theme.textMuted
                    }
                }
                enabled: pane.service.available(row.key) || checked
                Accessible.name: title.text; Accessible.description: detail.text
                onClicked: {
                    pane.service.setOption(row.key, checked)
                    checked = Qt.binding(function() { return pane.service[row.key] })
                }
            }
            Rectangle { anchors.bottom: parent.bottom; x: 30; width: parent.width - 30; height: 1; color: Theme.divider }
        }
    }
    Text {
        width: parent.width; visible: text.length > 0; text: pane.service.error
        color: Theme.warningText; wrapMode: Text.Wrap; font.pixelSize: Theme.captionSize
    }
}
