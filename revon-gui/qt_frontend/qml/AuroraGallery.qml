import QtQuick
import QtQuick.Controls
import "AuroraCatalog.js" as Catalog

FocusScope {
    id: gallery
    objectName: "auroraGallery"
    required property bool english
    required property bool reduced
    signal dismiss()
    focus: true
    readonly property int inset: width < 900 ? 24 : 34
    readonly property int lang: english ? 1 : 0
    function label(zh, en) { return english ? en : zh }

    property int family: -1
    readonly property var results: Catalog.select(family, query.text)
    readonly property int count: results.length
    readonly property bool overview: family < 0 && !query.text.trim()
    property bool noteOpen: false
    property int current: 0
    readonly property var selected: results[current] || null
    readonly property var group: family >= 0 ? Catalog.families[family] : null
    readonly property var shades: Object.keys(Catalog.spectrum).map(id => Catalog.spectrum[id])
    readonly property var inks: shades.map(shade => shade[2])
    readonly property int capacity: Math.max(1, Math.min(6, Math.floor(width / 174)))
    // Keep the final vista balanced, including when a family has 7 or 8 members.
    readonly property int perPage: Math.max(1, Math.ceil(count / Math.max(1, Math.ceil(count / capacity))))
    readonly property int first: Math.floor(current / perPage) * perPage
    readonly property int shown: overview ? 0 : Math.max(0, Math.min(perPage, count - first))
    readonly property string selectedName: selected ? selected.name : ""
    readonly property color highlight: details.visible && selected ? selected.color : "#87f4dc"
    readonly property string selectedAlias: selected ? selected.alias[lang] : ""
    function filterHue(colorName) {
        family = -1
        query.text = colorName
        browse.forceActiveFocus()
    }

    function chooseFamily(index) {
        family = index
        query.clear()
        current = 0
        noteOpen = false
        browse.forceActiveFocus()
    }
    function showNote(index) {
        current = index
        noteOpen = true
        browse.forceActiveFocus()
    }
    function closeNote() {
        noteOpen = false
        browse.forceActiveFocus()
    }
    function advance(delta) {
        if (count === 0) return
        if (overview && !noteOpen)
            showNote(delta > 0 ? 0 : count - 1)
        else
            current = (current + delta + count) % count
    }
    Keys.onLeftPressed: advance(-1)
    Keys.onRightPressed: advance(1)
    Keys.onEscapePressed: overview && noteOpen ? closeNote() : dismiss()
    Item {
        id: browse
        focus: true
        Accessible.role: Accessible.StaticText
        Accessible.name: details.visible && gallery.selected
            ? gallery.selectedName + "  " + gallery.selectedAlias + "  " + gallery.selected.story[gallery.lang] : hint.text
    }
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Home || event.key === Qt.Key_End) {
            if (count) showNote(event.key === Qt.Key_Home ? 0 : count - 1)
            event.accepted = true
        } else if (event.matches(StandardKey.Find)) {
            query.forceActiveFocus()
            query.selectAll()
            event.accepted = true
        }
    }

    component Action: AbstractButton {
        id: control
        required property string symbol
        width: 36; height: 36
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        Accessible.name: text
        ToolTip.text: text; ToolTip.visible: hovered; ToolTip.delay: 580
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        background: Rectangle {
            radius: height/2
            color: control.down ? "#42ffffff" : control.hovered || control.visualFocus ? "#26ffffff" : "#0cffffff"
            border.color: control.visualFocus ? Theme.focusRing : "#35ffffff"
        }
        contentItem: Item {
            Glyph {
                anchors.centerIn: parent
                width: 18; height: 18; name: control.symbol
                ink: control.hovered ? "#ffffff" : Theme.textBody
            }
        }
        Keys.onReturnPressed: clicked()
    }

    component Mark: Rectangle {
        required property int group
        // The packaged Kimi artwork uses a white K on transparent pixels.
        radius: width/2; color: Catalog.families[group].name === "Kimi" ? "#223657" : "#eff5fb"
        Image {
            objectName: "auroraBrand"
            anchors.centerIn: parent; width: parent.width * 0.72; height: width
            fillMode: Image.PreserveAspectFit; smooth: true; mipmap: true
            source: controller.modelIcon(Catalog.families[parent.group].icon, "")
        }
    }

    AuroraSky {
        id: sky
        objectName: "auroraSky"
        width: parent.width; height: gallery.overview ? divider.y : details.y + 6
        peaks: gallery.overview ? 6 : Math.max(1, gallery.shown)
        form: gallery.group ? gallery.group.form : ""
        tones: gallery.overview ? [] : gallery.results.slice(gallery.first, gallery.first + gallery.shown).map(m => m.color)
        opacity: gallery.count ? 1 : 0.42
    }
    Row {
        id: heading
        x: gallery.inset; y: 23; spacing: 11
        Image { width: 34; height: 34; source: brandUrl; smooth: true; mipmap: true; anchors.verticalCenter: parent.verticalCenter }
        Text {
            text: gallery.label("极光域", "Aurora")
            font.pixelSize: 27; font.weight: Font.DemiBold; font.letterSpacing: gallery.english ? -0.5 : 1
            color: Theme.textPrimary
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            leftPadding: 5; topPadding: 4
            text: gallery.group ? gallery.group.name + "  ·  " + gallery.group.shape[gallery.lang]
                                : gallery.label(Catalog.families.length + " 个家族  ·  " + Catalog.models.length + " 个模型",
                                Catalog.families.length + " families  ·  " + Catalog.models.length + " models")
            font.pixelSize: 13; color: "#acbfd6"
        }
    }
    TextField {
        id: query
        objectName: "auroraSearch"
        anchors.right: closeButton.left; anchors.rightMargin: 14; y: 23
        width: Math.min(248, parent.width * 0.28); height: 36
        leftPadding: 36; rightPadding: clearQuery.visible ? 38 : 12
        placeholderText: gallery.label("搜索原名、极光名或家族", "Model, alias or family")
        placeholderTextColor: Theme.textMuted
        Accessible.name: placeholderText
        color: Theme.textPrimary; font.pixelSize: Theme.labelSize; selectByMouse: true
        background: Rectangle {
            radius: height/2; color: "#101f33"; border.color: query.activeFocus ? gallery.highlight : "#26ffffff"
        }
        Glyph { x: 13; anchors.verticalCenter: parent.verticalCenter; width: 16; height: 16; name: "search" }
        Action {
            id: clearQuery
            visible: query.text.length > 0
            anchors.right: parent.right; anchors.rightMargin: 3; anchors.verticalCenter: parent.verticalCenter
            symbol: "x"; text: gallery.label("清空搜索", "Clear search"); width: 30; height: 30
            onClicked: { query.clear(); query.forceActiveFocus() }
        }
        onTextEdited: gallery.family = -1
        onTextChanged: { gallery.current = 0; gallery.noteOpen = false }
        onAccepted: browse.forceActiveFocus()
        Keys.onDownPressed: gallery.advance(1)
        Keys.onUpPressed: gallery.advance(-1)
    }
    Action {
        id: closeButton; objectName: "auroraClose"
        anchors.right: parent.right; anchors.rightMargin: gallery.inset; y: 23
        symbol: "x"; text: gallery.label("关闭极光域", "Close Aurora")
        onClicked: gallery.dismiss()
    }

    Text {
        objectName: "auroraPhenomenon"
        visible: !!gallery.group
        text: gallery.group ? gallery.group.description[gallery.lang] : ""
        x: gallery.inset; y: 63
        font.pixelSize: 12; color: "#c6d7eb"
    }

    // Keep the group photo in place while a note opens over the lake.
    Item {
        id: portrait
        objectName: "auroraPortrait"
        visible: gallery.overview
        x: gallery.inset; y: compact ? 70 : 82
        width: gallery.width - 2*x
        height: Math.max(0, Math.min(details.y - y - 7, sky.height * (compact ? 0.81 : 0.72) - y))
        readonly property bool compact: gallery.height < 710 || gallery.width < 985
        readonly property int emblemSize: compact ? 17 : 21
        readonly property int gutter: compact ? 6 : 10
        FontMetrics {
            id: measure
            font.pixelSize: portrait.compact ? 12 : 13
            font.weight: Font.DemiBold
        }
        FontMetrics {
            id: aliasMeasure
            font.pixelSize: portrait.compact ? 10 : 11
        }
        readonly property var sizes: Catalog.models.map(m =>
            Math.ceil(Math.max(measure.advanceWidth(m.name), aliasMeasure.advanceWidth(m.alias[gallery.lang])))
            + emblemSize + (compact ? 20 : 29))
        readonly property var places: visible && width > 0 && height > 0
            ? Catalog.arrange(sizes, width, height, gutter, compact ? 38 : 46) : []
        Repeater {
            model: portrait.places.length
            delegate: AbstractButton {
                id: badge
                required property int index
                readonly property var record: Catalog.models[index]
                readonly property var place: portrait.places[index] || {x: 0, y: 0, w: 0, h: 0}
                readonly property bool picked: gallery.noteOpen && gallery.current === index
                objectName: "auroraBadge" + index
                text: record.name
                x: place.x; y: place.y; width: place.w; height: place.h
                hoverEnabled: true; focusPolicy: Qt.ClickFocus
                Accessible.name: text; Accessible.checkable: true; Accessible.checked: picked
                Accessible.description: record.alias[gallery.lang] + "  " + record.story[gallery.lang]
                onClicked: gallery.showNote(index)
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                background: Rectangle {
                    radius: portrait.compact ? 10 : 14
                    color: badge.picked ? badge.record.color : badge.hovered ? "#f1233956" : "#de0a1931"
                    border.color: badge.picked ? "#e4fffd" : badge.hovered ? badge.record.color : "#41bad2eb"
                }
                contentItem: Item {
                    Mark {
                        id: logo
                        anchors.verticalCenter: parent.verticalCenter
                        x: portrait.compact ? 6 : 9
                        group: badge.record.family
                        width: portrait.emblemSize; height: width
                    }
                    Column {
                        x: logo.x + logo.width + (portrait.compact ? 5 : 8)
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: portrait.compact ? 0 : 1
                        Text {
                            objectName: "auroraBadgeLabel"
                            text: badge.text; font: measure.font
                            height: font.pixelSize + 2; verticalAlignment: Text.AlignVCenter
                            color: badge.picked ? "#072334" : "#f3f8ff"
                        }
                        Text {
                            objectName: "auroraBadgeAlias"
                            text: badge.record.alias[gallery.lang]; font: aliasMeasure.font
                            height: font.pixelSize + 2; verticalAlignment: Text.AlignVCenter
                            color: badge.picked ? "#0d2c44" : badge.record.color
                        }
                    }
                }
            }
        }
    }
    Row {
        id: legend
        objectName: "auroraLegend"
        visible: gallery.overview && !gallery.noteOpen
        anchors.horizontalCenter: parent.horizontalCenter
        y: divider.y - (portrait.compact ? 42 : 57)
        spacing: portrait.compact ? 4 : 9
        Text {
            id: hint
            anchors.verticalCenter: parent.verticalCenter
            text: gallery.label("光形代表家族，选颜色找模型", "One form per family. Filter by color")
            rightPadding: 8
            font.pixelSize: 12; color: "#c8dcee"
        }
        Repeater {
            model: gallery.shades
            delegate: AbstractButton {
                id: toneButton
                required property var modelData
                required property int index
                objectName: "auroraHue" + index
                text: modelData[gallery.lang]
                width: Math.ceil(toneName.implicitWidth) + (portrait.compact ? 22 : 32)
                height: 30; hoverEnabled: true; focusPolicy: Qt.StrongFocus
                onClicked: gallery.filterHue(text)
                Keys.onReturnPressed: clicked()
                Accessible.name: gallery.label("筛选", "Show ") + text
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                background: Rectangle {
                    color: toneButton.hovered ? "#19ffffff" : "transparent"
                    border.color: toneButton.visualFocus ? Theme.focusRing : "transparent"
                    radius: 12
                }
                contentItem: Item {
                    Row {
                        anchors.centerIn: parent; spacing: 5
                        Rectangle {
                            width: 9; height: 9; radius: 5
                            anchors.verticalCenter: parent.verticalCenter
                            color: toneButton.modelData[2]
                        }
                        Text {
                            id: toneName; text: toneButton.text
                            color: toneButton.hovered ? toneButton.modelData[2] : "#e0e9f5"
                            font.pixelSize: portrait.compact ? 11 : 12
                        }
                    }
                }
            }
        }
    }

    Repeater {
        model: gallery.shown
        delegate: AbstractButton {
            id: tag
            required property int index
            readonly property int position: gallery.first + index
            readonly property var record: gallery.results[position] || null
            readonly property bool current: gallery.current === position
            readonly property bool lit: hovered || visualFocus || current
            objectName: "auroraPeak" + index
            text: record ? record.name : ""
            x: Math.round(sky.summitX(index) - width/2)
            y: Math.round(sky.summitY(index) - height + 18)
            width: Math.min(sky.step - 6, Math.max(108, name.implicitWidth + 28, tagAlias.implicitWidth + 24)); height: 92
            hoverEnabled: true; focusPolicy: Qt.ClickFocus
            Accessible.name: text; Accessible.checkable: true; Accessible.checked: current
            Accessible.description: record ? record.alias[gallery.lang] : ""
            onClicked: { gallery.current = position; browse.forceActiveFocus() }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
            background: Item {}
            contentItem: Item {
                Rectangle {
                    width: tag.width; height: 46; radius: 15
                    color: tag.current ? "#ee112841" : tag.lit ? "#e217304b" : "#ca0a1931"
                    border.color: tag.current ? gallery.highlight : tag.lit ? Theme.textSecondary : "#30c7e7ff"
                    Text {
                        id: name
                        width: parent.width - 12; anchors.horizontalCenter: parent.horizontalCenter; y: 5
                        text: tag.text; horizontalAlignment: Text.AlignHCenter
                        color: tag.current ? "#bdfff2" : "#f4f9ff"
                        font.pixelSize: 13; font.weight: Font.DemiBold
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: 10
                    }
                    Text {
                        id: tagAlias; objectName: "auroraPeakAlias"
                        width: parent.width - 12; anchors.horizontalCenter: parent.horizontalCenter; y: 24
                        text: tag.record ? tag.record.alias[gallery.lang] : ""
                        color: tag.record ? tag.record.color : gallery.highlight
                        font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter
                    }
                }
                Rectangle {
                    y: 46; width: 1; height: 28; anchors.horizontalCenter: parent.horizontalCenter
                    color: tag.current ? gallery.highlight : "#a3def6ff"
                }
                Rectangle {
                    y: 74-height/2; anchors.horizontalCenter: parent.horizontalCenter
                    width: tag.lit ? 28 : 14; height: width; radius: width/2
                    border.color: tag.lit ? "#d1edfffa" : "#91d1e8ff"
                    color: tag.lit ? "#5071eada" : "#2b90baff"
                    Behavior on width { enabled: !gallery.reduced; NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                    Rectangle {
                        anchors.centerIn: parent; width: tag.lit ? 10 : 6; height: width; radius: width/2
                        color: tag.record ? tag.record.color : "#f1ffff"
                    }
                }
                Rectangle {
                    id: pulse
                    visible: tag.current && !gallery.reduced && gallery.Window.active
                    y: 53; anchors.horizontalCenter: parent.horizontalCenter
                    width: 42; height: 42; radius: 21; border.color: "#c3fff6"; color: "transparent"
                    SequentialAnimation on opacity {
                        running: pulse.visible
                        loops: Animation.Infinite
                        NumberAnimation { from: 0.12; to: 0.55; duration: 1800 }
                        NumberAnimation { to: 0.12; duration: 1800 }
                    }
                }
            }
        }
    }
    Column {
        visible: !gallery.count
        x: (parent.width-width)/2; y: sky.height*0.40; spacing: 14
        AuroraArt {
            scene: "fox"; width: 58; height: 54; ground: "#080e1c"
            anchors.horizontalCenter: parent.horizontalCenter
            visible: sky.height >= 360
        }
        Text { text: gallery.label("没有匹配的模型", "No matching models"); font.pixelSize: 19; color: Theme.textPrimary }
        AbstractButton {
            objectName: "auroraReset"
            width: parent.width; height: 36
            text: gallery.label("查看全部模型", "Show all models")
            background: Rectangle { color: "#1a3646"; radius: 18; border.color: gallery.highlight }
            contentItem: Text { text: parent.text; color: gallery.highlight; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            onClicked: gallery.chooseFamily(-1)
        }
    }

    Item {
        id: details
        objectName: "auroraNote"
        visible: !!gallery.selected && (!gallery.overview || gallery.noteOpen)
        x: gallery.inset; width: parent.width - 2*x
        anchors.bottom: divider.top
        height: gallery.height < 660 ? 95 : 108
        Rectangle {
            visible: gallery.overview
            width: parent.width; height: parent.height - 9
            radius: 18; color: "#f00c1c32"; border.color: "#5475d6db"
        }
        Mark {
            id: emblem; width: 45; height: 45
            group: gallery.selected ? gallery.selected.family : 0
            x: gallery.overview ? 18 : 0; y: gallery.overview ? 18 : 8
        }
        Column {
            x: emblem.x + 60; y: gallery.overview ? (gallery.height < 660 ? 7 : 10) : 3
            width: navigation.x - x - 10; spacing: 3
            Row {
                spacing: 12
                Text {
                    objectName: "auroraModel"
                    text: gallery.selectedName; color: Theme.textPrimary
                    font.pixelSize: gallery.overview ? 18 : 21; font.weight: Font.DemiBold
                }
                Text {
                    objectName: "auroraAlias"
                    text: gallery.selectedAlias; color: gallery.highlight
                    anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 14; font.weight: Font.DemiBold
                }
            }
            Row {
                spacing: 8
                Text {
                    text: gallery.selected ? Catalog.families[gallery.selected.family].name + "  ·" : ""
                    font.pixelSize: 12; color: Theme.textMuted
                }
                Text {
                    objectName: "auroraRole"
                    text: gallery.selected ? Catalog.roles[gallery.selected.role][gallery.lang] : ""
                    font.pixelSize: Theme.captionSize; color: Theme.textMuted
                }
            }
            Text {
                objectName: "auroraStory"
                width: parent.width; text: gallery.selected ? gallery.selected.story[gallery.lang] : ""
                color: Theme.textSecondary; font.pixelSize: gallery.overview ? 13 : Theme.itemSize; wrapMode: Text.Wrap
            }
        }
        Row {
            id: navigation
            anchors.right: parent.right; anchors.rightMargin: gallery.overview ? 14 : 0
            y: gallery.overview ? (details.height-45)/2 : 9; spacing: 9
            Text {
                anchors.verticalCenter: parent.verticalCenter; rightPadding: 6
                text: (gallery.current+1).toString().padStart(2,"0") + "  /  " + gallery.count.toString().padStart(2,"0")
                color: Theme.textSecondary; font.pixelSize: 13; font.letterSpacing: 1
            }
            Action { objectName: "auroraPrevious"; text: gallery.label("上一个模型", "Previous model"); symbol: "chevron-left"; enabled: gallery.count > 1; opacity: enabled ? 1 : 0.4; onClicked: gallery.advance(-1) }
            Action { objectName: "auroraNext"; text: gallery.label("下一个模型", "Next model"); symbol: "chevron-right"; enabled: gallery.count > 1; opacity: enabled ? 1 : 0.4; onClicked: gallery.advance(1) }
            Action {
                objectName: "auroraNoteClose"; visible: gallery.overview
                symbol: "x"; text: gallery.label("收起字条", "Close note")
                onClicked: gallery.closeNote()
            }
        }
    }
    Rectangle {
        id: divider
        x: gallery.inset; width: parent.width - 2*x; height: 1
        anchors.bottom: families.top; color: "#23bbd9ff"
    }
    Row {
        id: families
        x: gallery.inset - 4; width: parent.width - 2*x; height: gallery.height < 660 ? 78 : 94
        anchors.bottom: parent.bottom
        Repeater {
            model: Catalog.families.length + 1
            delegate: AbstractButton {
                id: tab
                required property int index
                readonly property int group: index - 1
                readonly property bool current: gallery.family === group
                objectName: "auroraFamily" + index
                width: families.width / (Catalog.families.length + 1)
                height: parent.height - 14; y: 7
                text: group < 0 ? gallery.label("全部", "All") : Catalog.families[group].name
                readonly property var source: group >= 0 ? Catalog.families[group] : null
                readonly property string shapeName: source ? source.shape[gallery.lang] : gallery.label("全家福", "Portrait")
                Accessible.description: shapeName + (source ? "  " + source.description[gallery.lang] : "")
                hoverEnabled: true; focusPolicy: Qt.StrongFocus
                Accessible.name: text; Accessible.checkable: true; Accessible.checked: current
                onClicked: gallery.chooseFamily(group)
                Keys.onReturnPressed: clicked()
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                background: Rectangle {
                    radius: 12; color: tab.hovered || tab.down ? "#15ffffff" : "transparent"
                    border.color: tab.visualFocus ? Theme.focusRing : "transparent"
                    Rectangle {
                        visible: tab.current; width: 32; height: 2; radius: 1
                        anchors.horizontalCenter: parent.horizontalCenter; y: -8; color: gallery.highlight
                    }
                }
                contentItem: Column {
                    spacing: 1
                    topPadding: (tab.height - 58) / 2
                    AuroraForm {
                        objectName: "auroraForm" + tab.index
                        anchors.horizontalCenter: parent.horizontalCenter
                        form: tab.source ? tab.source.form : "all"; colors: gallery.inks
                    }
                    Text {
                        width: parent.width; text: tab.text; horizontalAlignment: Text.AlignHCenter
                        font.pixelSize: Theme.captionSize; fontSizeMode: Text.HorizontalFit; minimumPixelSize: 10
                        color: tab.current ? gallery.highlight : Theme.textPrimary; font.weight: Font.DemiBold
                    }
                    Text {
                        width: parent.width; text: tab.shapeName; horizontalAlignment: Text.AlignHCenter
                        font.pixelSize: 11; fontSizeMode: Text.HorizontalFit; minimumPixelSize: 9
                        color: tab.hovered ? Theme.textPrimary : Theme.textMuted
                    }
                }
            }
        }
    }
}
