import QtQuick
import QtQuick.Controls

AbstractButton {
    id: control
    required property var material
    property string glyph: ""
    property bool illustrated: false
    property bool compactContent: width > 0 && width < 80
    property bool selected: false
    property bool primary: false
    // Hero action in the aurora gradient (at most one or two per screen).
    property bool brand: false
    // List rows: left-aligned content and an indicator rail when selected.
    property bool leftAligned: false
    property bool rail: false
    property bool quiet: false
    // Toolbars supply a shared glass surface. Inlay their controls into it.
    property bool sharedIndicator: false
    property bool embedded: sharedIndicator
    property bool flat: false
    // Destructive/irreversible choice: danger-coloured text so it never reads as the default.
    property bool danger: false
    property string tip: ""
    property real maximumTextWidth: -1
    property bool wrapLabel: false
    property real cornerRadius: 12
    property color ink: brand ? "#ffffff" : primary ? Theme.accentInk : danger ? Theme.dangerText : selected || hovered ? Theme.textPrimary : Theme.textBody
    property color glyphInk: brand || primary || danger ? ink : selected ? Theme.activeIcon : hovered ? Theme.textPrimary : Theme.iconInk
    implicitHeight: wrapLabel ? Math.max(36, contentRow.implicitHeight + 12) : 36
    implicitWidth: Math.max(36, content.implicitWidth + (embedded ? 18 : 24))
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    opacity: enabled ? 1 : 0.46
    scale: down && !material.reduced && !flat ? 0.985 : 1.0
    Behavior on scale {
        enabled: !control.material.reduced
        NumberAnimation { duration: 100; easing.type: Easing.OutCubic }
    }
    Accessible.name: text || tip
    Accessible.role: Accessible.Button
    Accessible.selected: selected
    ToolTip.visible: hovered && tip.length > 0
    ToolTip.text: tip
    ToolTip.delay: 650
    background: Item {
    Loader {
        anchors.fill: parent
        active: !control.brand && !control.embedded
        visible: !control.quiet || control.hovered || control.selected || control.primary || control.visualFocus
        sourceComponent: GlassSurface {
            material: control.material
            flat: control.flat
            radius: control.cornerRadius
            tint: control.flat ? "#25292f" : control.primary ? Theme.accentTint : control.selected ? Theme.selectedTint : Theme.glassTint
            emphasis: control.primary ? 1.15 : control.selected ? 1 : control.visualFocus ? 0.65 : 0
            hoverAmount: control.hovered || control.down ? 1 : 0

            pointer: hover.point.position
        }
    }
    Rectangle {
        readonly property bool highlighted: control.selected && !control.sharedIndicator
        anchors.fill: parent
        visible: control.embedded
        radius: control.cornerRadius
        color: highlighted ? "#3c689c" : "#dceaff"
        opacity: control.down ? 0.34 : highlighted ? 0.46 : control.hovered ? 0.14 : control.quiet ? 0 : 0.075
        border.width: (!control.quiet || control.hovered || highlighted) ? 1 : 0
        border.color: highlighted ? "#8ac2ff" : control.hovered ? "#42ffffff" : "#24ffffff"
        Behavior on opacity {
            enabled: control.embedded && !control.material.reduced
            NumberAnimation { duration: 130; easing.type: Easing.OutCubic }
        }
    }
    // Subtle overhead specular sheen on embedded Liquid Glass inlays.
    Rectangle {
        anchors.fill: parent; anchors.margins: 1
        visible: control.embedded && (!control.quiet || control.hovered || (control.selected && !control.sharedIndicator))
        radius: Math.max(0, control.cornerRadius - 1)
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#22ffffff" }
            GradientStop { position: 0.45; color: "#00ffffff" }
        }
    }
    // Primary actions get a solid fill on top of the glass so they win the
    // preattentive contest against every tinted secondary control.
    Rectangle {
        objectName: "primaryFill"
        anchors.fill: parent
        visible: control.primary && !control.brand && !control.flat
        radius: control.cornerRadius
        color: control.hovered || control.down ? Theme.primaryFillHover : Theme.primaryFill
        border.color: Theme.primaryBorder; border.width: 1
        opacity: 0.94
        Rectangle {
            anchors.fill: parent; anchors.margins: 1
            radius: Math.max(0, parent.radius - 1)
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#38ffffff" }
                GradientStop { position: 0.5; color: "#00ffffff" }
            }
        }
    }
    // Brand fill: refined oceanic aurora Liquid Glass with subtle specular depth.
    Rectangle {
        objectName: "brandGlow"
        visible: control.brand && control.enabled
        anchors.fill: parent; anchors.margins: -2
        radius: control.cornerRadius + 2
        color: "transparent"; border.color: Theme.brandGlow; border.width: 1.5
        opacity: control.hovered ? 0.65 : 0.28
        Behavior on opacity {
            enabled: !control.material.reduced
            NumberAnimation { duration: 160; easing.type: Easing.OutCubic }
        }
    }
    Rectangle {
        objectName: "brandFill"
        anchors.fill: parent
        visible: control.brand
        radius: control.cornerRadius
        border.color: Theme.brandBorder; border.width: 1
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: control.hovered || control.down ? Theme.brandStartHover : Theme.brandStart }
            GradientStop { position: 1; color: control.hovered || control.down ? Theme.brandEndHover : Theme.brandEnd }
        }
        Rectangle {
            anchors.fill: parent; anchors.margins: 1
            radius: Math.max(0, parent.radius - 1)
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#3cffffff" }
                GradientStop { position: 0.42; color: "#08ffffff" }
                GradientStop { position: 1.0; color: "#1406101e" }
            }
        }
    }
    // Selected list row: a short aurora rail on the leading edge.
    Rectangle {
        objectName: "selectionRail"
        visible: control.rail && control.selected
        x: 3; width: 3; height: Math.min(20, parent.height - 14); radius: 1.5
        anchors.verticalCenter: parent.verticalCenter
        color: Theme.indicator
    }
    // Keyboard focus ring (WCAG 2.4.7): drawn outside the control so it shows on any tint.
    Rectangle {
        objectName: "focusRing"
        visible: control.visualFocus
        anchors.fill: parent; anchors.margins: -3
        radius: control.cornerRadius + 3
        color: "transparent"
        border.color: Theme.focusRing; border.width: Theme.focusRingWidth
    }
    }
    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    contentItem: Item {
        id: content
        readonly property bool hasIcon: control.glyph.length > 0 || control.icon.source.toString().length > 0
        readonly property bool compact: control.compactContent && control.text.length > 0 && hasIcon
        implicitWidth: contentRow.implicitWidth
        implicitHeight: 18
        Row {
        id: contentRow
        anchors.verticalCenter: parent.verticalCenter
        x: control.leftAligned ? 8 : (parent.width - width) / 2
        spacing: control.text.length > 0 && content.hasIcon ? (content.compact ? 4 : 8) : 0
        Image {
            id: brandIcon
            objectName: "glassButtonIcon"
            visible: status === Image.Ready
            width: content.compact ? 14 : 18; height: width
            anchors.verticalCenter: parent.verticalCenter
            source: control.icon.source
            sourceSize: Qt.size(Math.ceil(width * Screen.devicePixelRatio), Math.ceil(height * Screen.devicePixelRatio))
            fillMode: Image.PreserveAspectFit
        }
        Glyph {
            visible: !brandIcon.visible && control.glyph.length > 0
            width: visible ? (content.compact ? 15 : control.illustrated ? 20 : 18) : 0; height: width
            anchors.verticalCenter: parent.verticalCenter
            name: control.glyph; ink: control.glyphInk
            illustrated: control.illustrated
            emphasized: control.selected || control.primary || control.brand || (control.illustrated && control.hovered)
        }
        Text {
            objectName: "glassButtonLabel"
            text: control.text
            width: control.maximumTextWidth < 0 ? implicitWidth : Math.min(implicitWidth, control.maximumTextWidth)
            wrapMode: control.wrapLabel ? Text.WrapAnywhere : Text.NoWrap
            elide: control.wrapLabel ? Text.ElideNone : Text.ElideRight
            textFormat: Text.PlainText
            color: control.ink
            font.pixelSize: content.compact ? Theme.captionSize : control.brand ? Theme.itemSize : Theme.labelSize
            font.weight: control.brand || control.sharedIndicator && control.selected ? Font.DemiBold : Font.Normal
            anchors.verticalCenter: parent.verticalCenter
        }
        }
    }
    Keys.onReturnPressed: clicked()
}
