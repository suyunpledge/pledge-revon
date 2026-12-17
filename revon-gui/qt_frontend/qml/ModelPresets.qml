import QtQuick
import QtQuick.Layouts

Flow {
    id: presets
    required property var material
    required property var choices
    required property string current
    signal picked(string modelId)
    Layout.fillWidth: true
    Layout.preferredWidth: 1
    Layout.preferredHeight: implicitHeight
    visible: choices.length > 0
    spacing: 6
    Repeater {
        model: presets.choices
        GlassButton {
            required property string modelData
            objectName: "modelPreset_" + modelData
            text: modelData
            material: presets.material
            height: 32
            selected: presets.current === modelData
            primary: selected
            Accessible.checkable: true
            Accessible.checked: selected
            onClicked: presets.picked(modelData)
        }
    }
}
