import QtQuick
import QtQuick.Layouts

Rectangle {
    id: banner
    required property string title
    required property string detail
    required property string illustration
    property int headline: 24
    property bool compact: width < 425
    property bool showArt: width >= 315
    readonly property color ground: illustration === "aurora" ? "#030723" : "#0c1241"
    implicitHeight: Math.max(labels.implicitHeight + (compact ? 24 : 36), showArt ? (compact ? 90 : 122) : 70)
    radius: 16
    border.color: "#46506895"
    gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: "#222a53" }
        GradientStop { position: .68; color: banner.ground }
    }

    Column {
        id: labels
        anchors.left: parent.left
        anchors.leftMargin: banner.compact ? 15 : 21
        anchors.right: banner.showArt ? art.left : parent.right
        anchors.rightMargin: banner.showArt ? 6 : 16
        anchors.verticalCenter: parent.verticalCenter
        spacing: 7
        Text {
            width: parent.width
            text: banner.title
            color: "#f6f6ff"
            font.pixelSize: banner.compact ? Math.min(banner.headline, 19) : banner.headline
            font.weight: Font.DemiBold
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Text {
            width: parent.width
            text: banner.detail
            color: "#c2cde5"
            font.pixelSize: banner.compact ? 12 : 13
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
    }

    AuroraArt {
        id: art
        anchors.right: banner.right
        anchors.rightMargin: banner.compact ? 6 : 15
        anchors.verticalCenter: parent.verticalCenter
        visible: banner.showArt
        width: banner.compact ? 87 : 138
        height: Math.min(banner.height - 6, banner.compact ? 83 : 116)
        ground: banner.ground
        scene: banner.illustration
    }
}
