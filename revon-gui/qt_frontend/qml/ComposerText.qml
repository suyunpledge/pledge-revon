import QtQuick
import QtQuick.Controls

Flickable {
    id: field
    property alias editor: input
    property alias text: input.text
    property string placeholder: ""
    property string suggestion: ""
    readonly property bool suggesting: suggestion.length > 0 && !input.length && !input.inputMethodComposing && !input.readOnly
    signal dismissSuggestion()
    property string editorName: ""
    property bool submitOnEnter: true
    property bool horizontalScroll: false
    property bool tabNavigates: submitOnEnter
    property var attachOnPaste: null
    property var pasteImage: null
    property string pasteWorkspace: ""
    signal submit()

    function handlePaste() {
        if (!attachOnPaste || input.readOnly) return false
        if (pasteImage && pasteImage()) return true
        const data = controller.clipboardPayload(workbench.desktopPrefs.attachPastedPaths, pasteWorkspace)
        if (data.paths && attachOnPaste(data.paths)) return true
        if (data.text === undefined) return false
        const start = input.selectionStart
        input.remove(start, input.selectionEnd)
        input.insert(start, data.text)
        return true
    }
    // Keyboard and the context menu share the same paste behavior in task inputs.
    Component {
        id: taskEditMenu
        Menu {
            MenuItem { text: qsTr("撤销"); enabled: input.canUndo; onTriggered: input.undo() }
            MenuItem { text: qsTr("重做"); enabled: input.canRedo; onTriggered: input.redo() }
            MenuSeparator {}
            MenuItem { text: qsTr("剪切"); enabled: !!input.selectedText; onTriggered: input.cut() }
            MenuItem { text: qsTr("复制"); enabled: !!input.selectedText; onTriggered: input.copy() }
            MenuItem { objectName: "composerPaste"; text: qsTr("粘贴"); onTriggered: if (!field.handlePaste()) input.paste() }
            MenuSeparator {}
            MenuItem { text: qsTr("全选"); enabled: input.length > 0; onTriggered: input.selectAll() }
        }
    }
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    contentWidth: horizontalScroll ? Math.max(width, input.contentWidth + input.rightPadding) : width
    contentHeight: input.height
    ScrollBar.vertical: AppScrollBar {}
    ScrollBar.horizontal: AppScrollBar { policy: field.horizontalScroll ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }

    // Resize and scroll can move the cursor without changing its local rect.
    readonly property point sceneOrigin: {
        for (let item = input; item; item = item.parent) {
            const geometry = [item.x, item.y, item.width, item.height]
        }
        return input.mapToItem(null, 0, 0)
    }
    function refreshInputMethod() {
        const win = field.Window.window
        if (input.activeFocus && input.visible && win && win.active)
            controller.syncInputMethod(input.mapToItem(null, 0, 0), input.width, input.height)
    }
    function scrollToRect(rect) {
        const viewportHeight = height - (ScrollBar.horizontal.visible ? ScrollBar.horizontal.height : 0)
        const viewportWidth = width - input.rightPadding
        if (rect.y < contentY)
            contentY = rect.y
        else if (rect.y + rect.height > contentY + viewportHeight)
            contentY = rect.y + rect.height - viewportHeight
        if (horizontalScroll && rect.x < contentX)
            contentX = rect.x
        else if (horizontalScroll && rect.x + rect.width > contentX + viewportWidth)
            contentX = rect.x + rect.width - viewportWidth
    }
    function revealPosition(position) {
        scrollToRect(input.positionToRectangle(position))
    }
    onSceneOriginChanged: Qt.callLater(refreshInputMethod)
    Connections {
        target: field.Window.window
        function onXChanged() { Qt.callLater(field.refreshInputMethod) }
        function onYChanged() { Qt.callLater(field.refreshInputMethod) }
        function onVisibilityChanged() { Qt.callLater(field.refreshInputMethod) }
        function onActiveChanged() { Qt.callLater(field.refreshInputMethod) }
    }

    TextArea {
        id: input
        objectName: field.editorName
        placeholderText: field.suggesting ? "" : field.placeholder
        width: field.width
        height: Math.max(field.height, implicitHeight)
        color: "#edf0f4"; placeholderTextColor: "#97a2b0"
        font.pixelSize: 15
        wrapMode: field.horizontalScroll ? TextEdit.NoWrap : TextEdit.Wrap; selectByMouse: true
        leftPadding: 0; rightPadding: field.ScrollBar.vertical.implicitWidth; topPadding: 4
        bottomPadding: 4 + (field.ScrollBar.horizontal.visible ? field.ScrollBar.horizontal.height : 0)
        background: null
        selectionColor: "#526477"; selectedTextColor: "white"
        onActiveFocusChanged: Qt.callLater(field.refreshInputMethod)
        onInputMethodComposingChanged: if (inputMethodComposing) field.dismissSuggestion()
        Text {
            objectName: field.editorName + "Suggestion"
            visible: field.suggesting
            anchors.left: parent.left; anchors.leftMargin: input.leftPadding + 1
            anchors.top: parent.top; anchors.topMargin: input.topPadding
            anchors.right: tabHint.left; anchors.rightMargin: 8
            text: field.suggestion; textFormat: Text.PlainText
            font: input.font; color: "#a6b4c9"; opacity: 0.78
            wrapMode: Text.Wrap; maximumLineCount: Math.max(1, Math.floor((field.height - 8) / 21))
            elide: Text.ElideRight
        }
        Rectangle {
            id: tabHint
            visible: field.suggesting
            anchors.right: parent.right; anchors.rightMargin: input.rightPadding
            anchors.top: parent.top; anchors.topMargin: input.topPadding
            width: 34; height: 19; radius: 5
            color: "#152a9bda"; border.color: "#508ca8c2"
            Text { anchors.centerIn: parent; text: "Tab"; font.pixelSize: 11; color: "#bdcce0" }
        }
        onCursorRectangleChanged: {
            field.scrollToRect(cursorRectangle)
            Qt.callLater(field.refreshInputMethod)
        }
        Component.onCompleted: if (field.attachOnPaste) input.ContextMenu.menu = taskEditMenu.createObject(input)
        Keys.onPressed: event => {
            if (event.matches(StandardKey.Paste) && field.handlePaste()) event.accepted = true
        }
        function enter(event) {
            if (!field.submitOnEnter || inputMethodComposing || (event.modifiers & Qt.ShiftModifier)) {
                event.accepted = false
            } else {
                field.submit()
                event.accepted = true
            }
        }
        Keys.onReturnPressed: event => enter(event)
        Keys.onEnterPressed: event => enter(event)
        // Chat composers are single-purpose prompts: Tab must leave the field so
        // keyboard users can reach the model/effort/send controls (no focus trap).
        // Code/document editors (submitOnEnter: false) keep literal tabs.
        function moveFocus(event, forward) {
            if (!field.tabNavigates || inputMethodComposing) {
                event.accepted = false
                return
            }
            const next = input.nextItemInFocusChain(forward)
            if (next && next !== input) next.forceActiveFocus(forward ? Qt.TabFocusReason : Qt.BacktabFocusReason)
            event.accepted = true
        }
        Keys.onTabPressed: event => {
            if (!field.suggesting || event.modifiers !== Qt.NoModifier) {
                moveFocus(event, true)
                return
            }
            const value = field.suggestion
            input.insert(0, value)
            input.cursorPosition = input.length
            field.dismissSuggestion()
            event.accepted = true
        }
        Keys.onEscapePressed: event => {
            event.accepted = field.suggesting
            if (event.accepted) field.dismissSuggestion()
        }
        Keys.onBacktabPressed: event => moveFocus(event, false)
    }
}
