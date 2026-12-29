import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: pane
    required property var material
    objectName: "outputPreview"
    color: "#151b23"
    property int index: 0
    readonly property var files: workbench.previewFiles
    readonly property var file: files[index] || ({name:"", url:"", kind:""})
    property string errorText: ""
    readonly property var modelStage: workbench.modelPreview || null
    readonly property bool canRotate: !!modelStage && !!file.modelDigest &&
                                      (typeof gpuEnabled === "undefined" || gpuEnabled)
    property bool rotating: false
    function closeModel() {
        rotating = false
        if (modelStage) modelStage.close()
    }
    function showModel() {
        if (!canRotate || rotating) return
        errorText = ""
        rotating = true
        modelStage.openAt(index)
    }
    function fallback(message) {
        closeModel()
        errorText = message
    }
    onIndexChanged: { closeModel(); errorText = "" }
    onVisibleChanged: if (!visible && rotating) closeModel()
    Timer {
        interval: 15000
        running: pane.rotating && (!meshLoader.item || !meshLoader.item.ready)
        onTriggered: pane.fallback("三维预览加载超时，已保留四视图。")
    }
    Component.onDestruction: if (rotating && modelStage) modelStage.close()
    Connections {
        target: pane.modelStage
        function onChanged() {
            if (pane.rotating && pane.modelStage.problem) pane.fallback(pane.modelStage.problem)
        }
    }
    Connections {
        target: workbench
        function onPreviewChanged() { pane.rotating = false; pane.index = 0; pane.errorText = "" }
    }
    SideToolTabs { x: 10; y: 14; material: pane.material }
    Row {
        anchors.right: parent.right; anchors.rightMargin: 8; y: 14; spacing: 4
        GlassButton { material: pane.material; glyph: "panels-top-left"; tip: "切换预览宽度"; onClicked: workbench.toggleBrowserWidth() }
        GlassButton { material: pane.material; glyph: "chevron-right"; tip: "收起预览"; onClicked: workbench.toggleBrowser() }
    }
    RowLayout {
        id: header; x: 12; y: 58; width: parent.width - 24; height: 36
        Text {
            Layout.fillWidth: true; elide: Text.ElideMiddle
            text: pane.rotating ? String(pane.file.modelPath || "").split(/[\\/]/).pop() : pane.file.name
            textFormat: Text.PlainText; color: Theme.textPrimary; font.pixelSize: 14
        }
        Text {
            objectName: "previewPixelSize"
            visible: !pane.rotating && !(pane.canRotate && header.width < 460) && pane.file.kind === "image" && image.status === Image.Ready
            text: visible ? image.sourceSize.width + " × " + image.sourceSize.height : ""
            color: Theme.textMuted
        }
        GlassButton {
            id: modelToggle; objectName: "previewModelToggle"
            visible: pane.canRotate; material: pane.material
            text: pane.rotating ? "四视图" : "3D"; glyph: pane.rotating ? "image" : "box"
            compactContent: false; illustrated: true; selected: pane.rotating
            tip: pane.rotating ? "返回四视图" : "旋转查看模型 · 滚轮缩放"
            onClicked: pane.rotating ? pane.closeModel() : pane.showModel()
        }
        GlassButton { visible: pane.files.length > 1; enabled: pane.index > 0; material: pane.material; glyph: "chevron-left"; tip: "上一个文件"; onClicked: pane.index-- }
        Text { visible: pane.files.length > 1; text: (pane.index + 1) + " / " + pane.files.length; color: Theme.textMuted }
        GlassButton { visible: pane.files.length > 1; enabled: pane.index + 1 < pane.files.length; material: pane.material; glyph: "chevron-right"; tip: "下一个文件"; onClicked: pane.index++ }
    }
    Item {
        anchors { top: header.bottom; bottom: parent.bottom; left: parent.left; right: parent.right; margins: 8 }
        AnimatedImage {
            id: image; objectName: "outputPreviewImage"; anchors.fill: parent
            visible: pane.file.kind === "image" && (!meshLoader.item || !meshLoader.item.ready)
            source: pane.file.kind === "image" ? pane.file.url : ""
            fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false
            onStatusChanged: if (status === Image.Error) pane.errorText = "图片未能打开"
        }
        Loader {
            id: meshLoader
            anchors.fill: parent
            active: pane.visible && pane.rotating && pane.canRotate && !!pane.modelStage.url
            source: "MeshPreview.qml"
            asynchronous: true
            onLoaded: {
                item.triangles = pane.file.triangles
                item.assetUrl = pane.modelStage.url
                item.forceActiveFocus()
            }
            onStatusChanged: if (status === Loader.Error) {
                Qt.callLater(function() { pane.fallback("当前运行环境无法载入三维视图。") })
            }
        }
        Connections {
            target: meshLoader.item
            function onFailed(message) { pane.fallback(message) }
        }
        Loader {
            id: mediaPage
            anchors.fill: parent
            source: pane.file.kind === "video" ? "OutputVideo.qml" : ""
            Binding { target: mediaPage.item; property: "fileUrl"; value: pane.file.url; when: !!mediaPage.item }
        }
        Label {
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom
            width: parent.width - 20; padding: 7
            horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
            visible: !!pane.errorText || (pane.rotating && !meshLoader.item)
            text: pane.errorText || "正在核对模型文件…"
            textFormat: Text.PlainText; color: pane.errorText ? "#ffd5a5" : Theme.textPrimary
            background: Rectangle { radius: 9; color: "#ec232b3e" }
        }
    }
}
