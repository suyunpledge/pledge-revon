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
    Connections {
        target: workbench
        function onPreviewChanged() { pane.index = 0; pane.errorText = "" }
    }
    SideToolTabs { x: 10; y: 14; material: pane.material }
    Row {
        anchors.right: parent.right; anchors.rightMargin: 8; y: 14; spacing: 4
        GlassButton { material: pane.material; glyph: "panels-top-left"; tip: "切换预览宽度"; onClicked: workbench.toggleBrowserWidth() }
        GlassButton { material: pane.material; glyph: "chevron-right"; tip: "收起预览"; onClicked: workbench.toggleBrowser() }
    }
    RowLayout {
        id: header; x: 12; y: 58; width: parent.width - 24; height: 36
        Text { Layout.fillWidth: true; elide: Text.ElideMiddle; text: pane.file.name; color: Theme.textPrimary; font.pixelSize: 14 }
        Text {
            objectName: "previewPixelSize"
            visible: pane.file.kind === "image" && image.status === Image.Ready
            text: visible ? image.sourceSize.width + " × " + image.sourceSize.height : ""
            color: Theme.textMuted
        }
        GlassButton { visible: pane.files.length > 1; enabled: pane.index > 0; material: pane.material; glyph: "chevron-left"; tip: "上一个文件"; onClicked: pane.index-- }
        Text { visible: pane.files.length > 1; text: (pane.index + 1) + " / " + pane.files.length; color: Theme.textMuted }
        GlassButton { visible: pane.files.length > 1; enabled: pane.index + 1 < pane.files.length; material: pane.material; glyph: "chevron-right"; tip: "下一个文件"; onClicked: pane.index++ }
    }
    Item {
        anchors { top: header.bottom; bottom: parent.bottom; left: parent.left; right: parent.right; margins: 8 }
        AnimatedImage {
            id: image; objectName: "outputPreviewImage"; anchors.fill: parent
            visible: pane.file.kind === "image"; source: visible ? pane.file.url : ""
            fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false
            onStatusChanged: if (status === Image.Error) pane.errorText = "图片未能打开"
        }
        Loader {
            id: mediaPage
            anchors.fill: parent
            source: pane.file.kind === "video" ? "OutputVideo.qml" : ""
            Binding { target: mediaPage.item; property: "fileUrl"; value: pane.file.url; when: !!mediaPage.item }
        }
        Label { anchors.centerIn: parent; width: parent.width - 20; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; visible: !!pane.errorText; text: pane.errorText; color: "#d79980" }
    }
}
