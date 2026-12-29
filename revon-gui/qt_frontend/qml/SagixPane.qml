import QtQuick

Item {
    id: pane
    required property var material
    readonly property var browser: workbench.sagix
    property bool actionsVisible: false
    readonly property real toolbarHeight: actionsVisible ? 92 : 56
    Rectangle { anchors.fill: parent; color: "#141728" }
    SideToolTabs { x: 10; y: 12; material: pane.material; compact: pane.width < (workbench.previewFiles.length ? 458 : 364) }
    Row {
        anchors.right: parent.right; anchors.rightMargin: 9; y: 10; spacing: 4
        GlassButton {
            objectName:"sagixTools"; material:pane.material
            visible:pane.browser.hasUserPanels; selected:pane.actionsVisible
            glyph:"ellipsis"; tip:"下载、扩展与网页预览"
            onClicked:pane.actionsVisible=!pane.actionsVisible
        }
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
    Row {
        x: 9; y: 49; width:parent.width-18; spacing:4; visible:pane.actionsVisible
        Repeater {
            model:[{op:"downloads",name:"下载",hint:"查看下载任务与下载位置"},
                   {op:"extensions",name:"扩展",hint:"管理当前资料的扩展"},
                   {op:"sessionSettings",name:"会话",hint:"会话恢复与标签休眠"},
                   {op:"webPreview",name:"预览",hint:"打开隔离网页预览"}]
            GlassButton {
                required property var modelData
                objectName:"sagix_" + modelData.op; material:pane.material
                width:(parent.width-12)/4; height:32; text:modelData.name; tip:modelData.hint
                enabled:pane.browser.hasUserPanels
                onClicked:pane.browser.openUserPanel(modelData.op)
            }
        }
    }
    Text {
        id: pairing; x: 16; y: pane.toolbarHeight; width: parent.width - 32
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
        anchors.fill: parent; anchors.topMargin: pairing.visible ? pairing.y + pairing.implicitHeight + 10 : pane.toolbarHeight
        Component.onCompleted: pane.browser.mount(embedded)
        onWidthChanged: pane.browser.layout()
        onHeightChanged: pane.browser.layout()
        onYChanged: pane.browser.layout()
    }
}
