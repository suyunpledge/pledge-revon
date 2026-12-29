import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: wardrobe
    required property var pets
    readonly property var options: pets.current.outfits || []
    spacing: 6
    visible: options.length > 1
    Repeater {
        model: wardrobe.options
        delegate: AbstractButton {
            id: choice
            required property var modelData
            readonly property bool winter: modelData.id === "christmas"
            readonly property bool lunar: modelData.id === "lunar"
            readonly property bool tight: width < 130
            readonly property bool selected: wardrobe.pets.current.outfit === modelData.id
            readonly property color accent: lunar ? "#ffce88" : winter ? "#ffe0a7" : "#9fefec"
            objectName: "outfit_" + modelData.id
            text: modelData.name
            Accessible.name: text + (selected ? "，已穿戴" : "，换上这套时装")
            Accessible.role: Accessible.RadioButton
            Accessible.checked: selected
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.preferredHeight: 58
            onClicked: wardrobe.pets.setOutfit(modelData.id)
            background: Rectangle {
                radius: 12
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0; color: choice.lunar ? "#932639" : choice.winter ? "#703344" : "#33466e" }
                    GradientStop { position: 1; color: choice.lunar ? "#471c32" : choice.winter ? "#322334" : "#19273f" }
                }
                border.width: choice.visualFocus ? 2 : 1
                border.color: choice.visualFocus || choice.selected ? choice.accent :
                              choice.hovered ? "#a2b6d9" : "#48536b"
                opacity: choice.down ? .68 : choice.hovered || choice.selected ? 1 : .82
                Rectangle {
                    visible: choice.tight && choice.selected
                    width: 25; height: 3; radius: 1.5
                    anchors.bottom: parent.bottom
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottomMargin: 5
                    color: choice.accent
                }
            }
            contentItem: RowLayout {
                spacing: choice.tight ? 3 : 5
                Item { Layout.preferredWidth: 1 }
                Item {
                    Layout.preferredWidth: choice.tight ? 31 : 40
                    Layout.preferredHeight: width
                    Canvas {
                        width: 126; height: 126
                        scale: parent.width/width; transformOrigin: Item.TopLeft
                        smooth: true
                        readonly property string url: choice.modelData.source
                        function fetch() {
                            if (!available || !url) return
                            if (isImageLoaded(url)) requestPaint()
                            else if (!isImageLoading(url)) loadImage(url)
                        }
                        onAvailableChanged:fetch()
                        onUrlChanged:fetch()
                        onImageLoaded:requestPaint()
                        onPaint: {
                            if (!isImageLoaded(url)) return
                            const c=getContext("2d")
                            c.clearRect(0,0,width,height)
                            c.save()
                            c.beginPath()
                            c.roundedRect(0,0,width,height,24,24)
                            c.clip()
                            c.fillStyle="#dce7fa"
                            c.fillRect(0,0,width,height)
                            if (choice.winter || choice.lunar) c.drawImage(url,185,24,301,301,0,0,width,height)
                            else c.drawImage(url,143,5,164,164,0,0,width,height)
                            c.restore()
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: choice.text
                    color: choice.selected ? "#ffffff" : "#e0e7f6"
                    font.pixelSize: choice.tight ? 12 : 13
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignHCenter
                }
                Rectangle {
                    visible:!choice.tight
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                    radius: 8
                    color: choice.selected ? choice.accent : "transparent"
                    border.color: choice.selected ? choice.accent : "#93a1b9"
                    Text {
                        anchors.centerIn: parent
                        text: choice.selected ? "✓" : ""
                        font.bold: true
                        font.pixelSize: 12
                        color: "#132435"
                    }
                }
                Item { Layout.preferredWidth: choice.tight ? 1 : 3 }
            }
        }
    }
}
