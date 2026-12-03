import QtQuick

Image {
    objectName: "modelFieldIcon"
    required property string modelId
    required property string address
    readonly property real textInset: visible ? x + width + 6 : x
    x: 12; anchors.verticalCenter: parent.verticalCenter
    width: 18; height: 18; fillMode: Image.PreserveAspectFit
    source: modelId.trim() ? controller.modelIcon(modelId, address) : ""
    visible: status === Image.Ready
}
