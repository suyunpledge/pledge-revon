import QtQuick

Item {
    id: pane
    required property var material
    readonly property var browser: workbench.sagix
    Rectangle { anchors.fill: parent; color: "#141728" }
    SideToolTabs { x: 10; y: 12; material: pane.material }
    Row {
        anchors.right: parent.right; anchors.rightMargin: 9; y: 10; spacing: 4
        GlassButton {
            objectName: "browserExpand"; material: pane.material
            glyph: workbench.browserExpanded ? "panel-left" : "panels-top-left"
            tip: workbench.browserExpanded ? "恢复侧栏宽度" : "展开 Sagix"
            onClicked: workbench.toggleBrowserWidth()
        }
        GlassButton {
            objectName: "browserCollapse"; material: pane.material
            glyph: "chevron-right"; tip: "收起侧栏并暂停网页操作"
            onClicked: workbench.toggleBrowser()
        }
    }
    Text {
        id: pairing; x: 16; y: 51; width: parent.width - 32
        visible: text.length > 0
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        text: pane.browser.pairCode.length ? "配对码  " + pane.browser.pairCode + "   ·   勾选标签并授权" : pane.browser.notice
        font.pixelSize: 13; font.bold: true; color: "#e9d8ff"
    }
    Text {
        anchors.centerIn: parent; text: "正在启动 Sagix…"; color: "#ccc5ee"
        visible: !pane.browser.nativeWindow
    }
    Item {
        id: embedded; objectName: "workBrowser"
        anchors.fill: parent; anchors.topMargin: pairing.visible ? pairing.y + pairing.implicitHeight + 10 : 56
        Component.onCompleted: pane.browser.mount(embedded)
        onWidthChanged: pane.browser.layout()
        onHeightChanged: pane.browser.layout()
        onYChanged: pane.browser.layout()
    }
}
