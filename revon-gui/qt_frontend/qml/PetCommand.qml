import QtQuick
import QtQuick.Controls.FluentWinUI3 as WinUI

// Use the Windows menu grid also for submenu launchers and checkable commands.
WinUI.MenuItem {
    id: row
    property string symbol: ""
    property string hint: ""
    property bool offered: true
    property bool reserveIcon: true
    // The controller owns the setting. Reading it directly keeps a check in
    // sync after either the action panel or this menu changes it.
    property bool option: false
    Accessible.checkable: option
    Accessible.checked: checked

    visible: offered
    enabled: offered
    height: offered ? 36 : 0
    implicitHeight: height
    implicitWidth: 218
    horizontalPadding: 12
    verticalPadding: 0
    hoverEnabled: true
    indicator: null
    arrow: null
    Accessible.name: text
    readonly property bool highContrast: Application.styleHints.accessibility.contrastPreference === Qt.HighContrast
    readonly property bool dark: Application.styleHints.colorScheme === Qt.Dark
    readonly property color ink: highContrast ? (highlighted ? palette.highlightedText : palette.text)
                                             : (dark ? "#ffffff" : "#1a1a1a")
    readonly property color secondary: highContrast ? ink : (dark ? "#cacaca" : "#606060")

    component Icon: Text {
        anchors.verticalCenter: parent.verticalCenter
        font.family: "Segoe Fluent Icons"
        font.pixelSize: 16
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        color: row.ink
        width: 18
    }
    contentItem: Item {
        opacity: row.enabled ? (row.down && !row.highContrast ? 0.72 : 1) : 0.5
        Icon {
            id: leading
            anchors.left: parent.left
            width: row.reserveIcon ? 18 : 0
            text: row.symbol || (row.option && row.checked ? "\uE73E" : "")
        }
        Text {
            anchors.left: leading.right
            anchors.leftMargin: row.reserveIcon ? 11 : 0
            anchors.right: end.left
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            text: row.text
            textFormat: Text.PlainText
            font: row.font
            color: row.ink
            elide: Text.ElideRight
        }
        Item {
            id: end
            anchors.right: parent.right
            height: parent.height
            width: row.subMenu || (row.option && row.symbol) ? 18 : shortcutLabel.implicitWidth
            Icon {
                visible: !!text
                text: row.subMenu ? "\uE76C" : row.option && row.symbol && row.checked ? "\uE73E" : ""
                font.pixelSize: row.subMenu ? 12 : 15
            }
            Text {
                id: shortcutLabel
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                text: row.hint
                color:row.secondary
                font.family: "Segoe UI"
                font.pixelSize: 13
            }
        }
    }
    background: Rectangle {
        radius: 4
        color: !row.highlighted && !row.hovered ? "transparent"
             : row.highContrast ? row.palette.highlight
             : row.dark ? (row.down ? "#18ffffff" : "#10ffffff")
                        : (row.down ? "#10000000" : "#0b000000")
        border.width: row.visualFocus ? 1 : 0
        border.color: row.ink
    }
}
