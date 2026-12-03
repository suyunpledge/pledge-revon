import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: dialogs
    required property var material
    required property var service
    property bool approvalsPending: false
    onApprovalsPendingChanged: if (service) service.setApprovalsPending(approvalsPending)
    readonly property bool opened: settings.visible || questionCard.visible
    readonly property var current: service.current
    readonly property string questionId: current.id || ""
    function showModes() { service.refresh(); settings.open() }

    Popup {
        id: settings
        objectName: "decisionModePicker"
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(380, parent.width - 32); padding: 20
        modal: true; focus: true
        background: GlassSurface { material: dialogs.material; radius: 20; tint: Theme.overlayCard }
        contentItem: ColumnLayout {
            spacing: 10
            Text { text: "任务决策"; color: Theme.textPrimary; font.pixelSize: 18; font.weight: Font.DemiBold }
            Repeater {
                model: [{key: "auto", label: "自主决策"}, {key: "user", label: "用户决策"}]
                GlassButton {
                    required property var modelData
                    objectName: "decisionMode_" + modelData.key
                    Layout.fillWidth: true
                    material: dialogs.material; leftAligned: true; rail: true
                    text: modelData.label; selected: dialogs.service.mode === modelData.key
                    glyph: selected ? "check" : ""
                    onClicked: if (dialogs.service.setMode(modelData.key)) settings.close()
                }
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.textSecondary
                text: "自主决策优先使用事前规划模型，未设置时使用当前模型。" + (dialogs.service.continueUnanswered ? "用户决策等待五分钟后可自动继续。" : "用户决策会等待你回答。")
            }
            Text {
                visible: text.length > 0; Layout.fillWidth: true; wrapMode: Text.Wrap
                textFormat: Text.PlainText; color: Theme.dangerText; text: dialogs.service.error
            }
        }
    }

    Popup {
        id: questionCard
        objectName: "decisionQuestionCard"
        parent: Overlay.overlay; anchors.centerIn: parent
        width: Math.min(540, parent.width - 32)
        height: Math.min(parent.height - 32, fields.implicitHeight + topPadding + bottomPadding)
        padding: 20; modal: true; focus: true; closePolicy: Popup.NoAutoClose
        readonly property int answerLength: dialogs.service.answerLength(draft.text)
        visible: !!dialogs.questionId && !dialogs.approvalsPending
        background: GlassSurface { material: dialogs.material; radius: 20; tint: Theme.overlayCard }
        contentItem: ColumnLayout {
            id: fields; spacing: 10
            Text { text: "Agent 提问"; color: Theme.textPrimary; font.pixelSize: 20; font.weight: Font.DemiBold }
            Text {
                visible: text.length > 0; Layout.fillWidth: true; elide: Text.ElideRight
                color: Theme.textSecondary; textFormat: Text.PlainText
                text: [dialogs.current.context, dialogs.service.count > 1 ? dialogs.service.count + " 个待回答" : ""].filter(Boolean).join(" · ")
            }
            Text {
                visible: dialogs.service.continueUnanswered; Layout.fillWidth: true; wrapMode: Text.Wrap
                color: Theme.textMuted; text: "五分钟内未回答，Agent 将自行判断并继续。"
            }
            AppScrollView {
                id: questions; Layout.fillHeight: true; Layout.fillWidth: true
                implicitHeight: details.implicitHeight; clip: true; contentWidth: availableWidth
                ColumnLayout {
                    id: details; width: questions.availableWidth; spacing: 8
                    Text {
                        objectName: "decisionQuestionText"; Layout.fillWidth: true; wrapMode: Text.Wrap
                        textFormat: Text.PlainText; color: Theme.textPrimary; font.pixelSize: 16
                        text: dialogs.current.question || ""
                    }
                    Repeater {
                        model: dialogs.current.options || []
                        RadioButton {
                            id: option
                            required property string modelData
                            required property int index
                            objectName: "decisionOption" + index; Layout.fillWidth: true
                            text: modelData
                            checked: draft.text === modelData
                            contentItem: Text {
                                leftPadding: option.indicator.width + option.spacing
                                text: option.text; wrapMode: Text.Wrap; textFormat: Text.PlainText
                                verticalAlignment: Text.AlignVCenter; color: Theme.textPrimary
                            }
                            onClicked: draft.text = modelData
                        }
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 76; color: Theme.bgBase; radius: 10
                border.color: draft.editor.activeFocus ? Theme.focusRing : Theme.divider
                ComposerText {
                    id: draft; anchors.fill: parent; anchors.margins: 8; editorName: "decisionAnswerText"
                    placeholder: "输入你的回答"; submitOnEnter: false; tabNavigates: true
                }
            }
            Text {
                visible: questionCard.answerLength > 4000
                text: "回答最多 4000 字"; color: Theme.dangerText; font.pixelSize: Theme.captionSize
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                GlassButton {
                    objectName: "cancelDecision"; material: dialogs.material; text: "取消此任务"
                    onClicked: dialogs.service.cancel(dialogs.questionId)
                }
                GlassButton {
                    objectName: "sendDecisionAnswer"; material: dialogs.material; text: "提交回答"; primary: true
                    enabled: !draft.editor.inputMethodComposing && questionCard.answerLength > 0 && questionCard.answerLength <= 4000
                    onClicked: dialogs.service.answer(dialogs.questionId, draft.text)
                }
            }
        }
    }
    onQuestionIdChanged: if (draft) {
        draft.text = ""
        if (questions.contentItem) questions.contentItem.contentY = 0
    }
}
