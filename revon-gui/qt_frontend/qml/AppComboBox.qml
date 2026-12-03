import QtQuick
import QtQuick.Controls

ComboBox {
    id: control
    // Key icons by the selection value so identical visible labels can use distinct routes.
    property var iconSources: ({})
    property real textInset: padding + (mirrored && indicator && indicator.visible ? indicator.width + spacing : 0)
    readonly property string currentIcon: iconFor(valueRole ? currentValue : currentText)
    function indexIcons(rows, keyFor, iconFor) {
        const icons = Object.create(null)
        for (const row of rows) {
            const url = iconFor(row)
            if (url) icons[keyFor(row)] = url
        }
        return icons
    }
    function iconFor(key) {
        return key != null && iconSources && Object.prototype.hasOwnProperty.call(iconSources, key)
            ? String(iconSources[key] || "") : ""
    }
    function iconAt(index) {
        return index >= 0 ? iconFor(valueRole ? valueAt(index) : textAt(index)) : ""
    }
    leftPadding: currentIcon ? badge.x + badge.width + 6 : textInset
    Image {
        id: badge
        objectName: "comboModelIcon"
        x: Math.max(10, control.textInset)
        anchors.verticalCenter: parent.verticalCenter
        width: 18; height: 18
        source: control.currentIcon; visible: status === Image.Ready
        fillMode: Image.PreserveAspectFit
    }
    delegate: ItemDelegate {
        required property int index
        width: ListView.view.width
        text: control.textAt(index)
        icon.source: control.iconAt(index)
        icon.width: 18; icon.height: 18; icon.color: "transparent"
        palette.text: control.palette.text
        palette.highlightedText: control.palette.highlightedText
        font.weight: control.currentIndex === index ? Font.DemiBold : Font.Normal
        highlighted: control.highlightedIndex === index
        hoverEnabled: control.hoverEnabled
    }
    popup.contentItem: ListView {
        clip: true
        implicitHeight: contentHeight
        model: control.delegateModel
        currentIndex: control.highlightedIndex
        highlightMoveDuration: 0
        ScrollBar.vertical: AppScrollBar {}
    }
}
