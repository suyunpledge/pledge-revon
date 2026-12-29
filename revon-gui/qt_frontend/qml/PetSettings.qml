import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "AuroraMini.js" as Mini
import "LunarActions.js" as Actions

// 桌面宠物设置：显示 / 隐藏、选择宠物、改名、打开自定义宠物包文件夹。
Popup {
    id: settings
    objectName: "petSettings"
    required property var material
    required property var pets
    padding: 22; modal: true; focus: true
    Overlay.modal: Rectangle { color: "#6605080d" }
    background: GlassSurface { material: settings.material; radius: 22; tint: "#ef19232d" }
    onAboutToShow: { pets.reload(); nameField.text = pets.current.name || ""; feedback = "" }
    property string feedback: ""

    FolderDialog {
        id: folderPicker
        objectName: "petFolderPicker"
        property bool replace: false
        title: replace ? "选择图片文件夹，替换当前宠物的形象" : "选择图片文件夹，导入为新宠物"
        onAccepted: {
            const error = settings.pets.importFolder(selectedFolder, replace)
            settings.feedback = error ? "" : "已导入：" + settings.pets.current.name
            nameField.text = settings.pets.current.name
        }
    }

    Popup {
        id:chibiMenu
        objectName:"lunarQMenu"
        parent:Overlay.overlay
        anchors.centerIn:parent
        padding:16
        width:380;height:356
        modal:true;focus:true
        closePolicy:Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background:Rectangle {
            radius:19;border.color:"#a67762"
            gradient:Gradient {
                GradientStop {position:0;color:"#492034"}
                GradientStop {position:1;color:"#200f24"}
            }
        }
        contentItem:Item {
            Text {
                text:"梅雪迎春  ·  Q 版互动"
                anchors.left:parent.left;anchors.top:parent.top;anchors.topMargin:4
                color:"#ffe2a4";font.pixelSize:17;font.weight:Font.DemiBold
            }
            ToolButton {
                objectName:"closeLunarQMenu"
                anchors.right:parent.right;anchors.top:parent.top
                width:31;height:31
                Accessible.name:"关闭动作集"
                onClicked:chibiMenu.close()
                background:Rectangle {radius:9;color:parent.hovered ? "#774254" : "#4a2537"}
                contentItem:Text {text:"×";color:"#fcdccb";font.pixelSize:21
                    horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter}
            }
            LunarQGrid {
                id:collection
                visible:chibiMenu.visible
                prefix:"petQ_"
                y:45
                pets:settings.pets
            }
        }
    }
    onClosed:chibiMenu.close()
    readonly property var specials:Actions.available(pets.current.lunarActions)
    readonly property bool snow: !!pets.current.motion?.idle
    contentItem: AppScrollView {
        id: scroll
        contentWidth: availableWidth
        implicitHeight: content.implicitHeight
        clip: true
        ColumnLayout {
        id: content; width: scroll.availableWidth - 3
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Text { text: "桌面宠物"; color: Theme.textPrimary; font.pixelSize: 19; font.weight: Font.DemiBold; Layout.fillWidth: true }
            Switch {
                id: shown
                objectName: "petEnabled"
                checked: settings.pets.enabled
                onToggled: settings.pets.setEnabled(checked)
                Accessible.name: "显示桌面宠物"
            }
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.textSecondary; font.pixelSize: 12
            text: settings.snow ?
                "试着连续摸摸头。点身体聊天，滚轮转身，拖动可拎起。" :
                "单击聊天，拖动可移动，右键查看更多选项。宠物会跟随 Revon 的任务状态变化。"
        }
        GridView {
            id: grid
            ScrollBar.vertical: AppScrollBar {}
            objectName: "petGrid"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(2, Math.ceil(count / 3)) * cellHeight
            cellWidth: Math.max(1, Math.floor((width - ScrollBar.vertical.implicitWidth) / 3)); cellHeight: 124
            clip: true; interactive: contentHeight > height
            model: settings.pets.packs
            delegate: AbstractButton {
                id: tile
                objectName: "petChoice_"+modelData.id
                required property var modelData
                readonly property bool current: modelData.id === settings.pets.currentId
                width: grid.cellWidth - 8; height: grid.cellHeight - 8
                hoverEnabled: true; focusPolicy: Qt.StrongFocus
                Accessible.name: modelData.name + (current ? "（当前）" : "")
                onClicked: { settings.pets.select(modelData.id); nameField.text = settings.pets.current.name }
                background: Rectangle {
                    radius: 14
                    color: tile.current ? "#35397fba" : tile.hovered ? "#22ffffff" : "#14ffffff"
                    border.width: tile.current || tile.visualFocus ? 1 : 0
                    border.color: tile.current ? "#8ceae3" : "#55ffffff"
                    Text {
                        visible: tile.current; anchors.right:parent.right; anchors.top:parent.top
                        anchors.margins:8; text:"✓"; color:"#a6fff0"; font.pixelSize:14
                    }
                }
                contentItem: Item {
                    Item {
                        id: thumb
                        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 8 }
                        width: tile.modelData.motion ? 61 : 72; height: tile.modelData.motion ? 81 : 72; clip: true
                        Loader {
                            active: !!tile.modelData.outfitSource
                            width:thumb.width*2; height:thumb.height*2
                            sourceComponent: tile.modelData.outfit==="lunar" ? lunarThumb : winterThumb
                            Component {
                                id: lunarThumb
                                AuroraLunar { actor:null; texture:tile.modelData.outfitSource || "" }
                            }
                            Component {
                                id: winterThumb
                                AuroraChristmas { actor:null; texture:tile.modelData.outfitSource || "" }
                            }
                        }
                        Image {
                            visible: !tile.modelData.outfitSource
                            source: visible && tile.modelData.kind !== "animated" ? tile.modelData.preview : ""
                            width: thumb.width * tile.modelData.columns
                            x: tile.modelData.motion ? -4 : 0
                            height: thumb.height * Math.ceil(tile.modelData.frames / tile.modelData.columns)
                            sourceSize: Qt.size(width, height)
                            cache: true
                        }
                        AnimatedImage {
                            anchors.fill: parent; playing: false; fillMode: Image.PreserveAspectFit
                            source: tile.modelData.kind === "animated" ? tile.modelData.preview : ""
                        }
                    }
                    Text {
                        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 6 }
                        width: parent.width - 8; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight
                        text: tile.modelData.name + (tile.modelData.custom ? " · 自定义" : !tile.modelData.builtin ? " · 宠物包" : "")
                        color: Theme.textPrimary; font.pixelSize: 12
                    }
                }
            }
        }
        AuroraWardrobe {
            pets: settings.pets
            Layout.fillWidth: true
        }
        Rectangle {
            Layout.fillWidth:true
            visible:settings.snow
            implicitHeight: (Mini.available(settings.pets.current.mini) ? 135 : 92) +
                            (settings.pets.enabled && settings.specials.length ? 41 : 0)
            color:"#60233651"; border.color:"#536787aa"; radius:14
            ColumnLayout {
                anchors.fill:parent; anchors.leftMargin:12; anchors.rightMargin:12
                anchors.topMargin:6; anchors.bottomMargin:10; spacing:4
                RowLayout {
                    Layout.fillWidth:true
                    Text {
                        text:"雪狐动作"; font.weight:Font.DemiBold; font.pixelSize:14; color:Theme.textPrimary
                        Layout.fillWidth:true
                    }
                    Text { text:"自动散步"; font.pixelSize:12; color:Theme.textSecondary }
                    Switch {
                        id:roam; objectName:"petRoaming"; Accessible.name:"雪狐自动散步"
                        checked:settings.pets.roaming; onToggled:settings.pets.setRoaming(checked)
                    }
                }
                RowLayout {
                    visible:settings.pets.enabled
                    Layout.fillWidth:true; spacing:5
                    Repeater {
                        model:[["pat","摸头"],["turn","转身"],["run","小跑"],["sit","坐下"],["sleep","睡觉"]]
                        GlassButton {
                            required property var modelData
                            objectName:"petPlay_"+modelData[0]; material:settings.material
                            Layout.preferredWidth:1; Layout.fillWidth:true; Layout.preferredHeight:36
                            text:modelData[1]; onClicked:settings.pets.play(modelData[0])
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth:true;spacing:5
                    visible:settings.pets.enabled && settings.specials.length>0
                    Repeater {
                        model:settings.specials
                        GlassButton {
                            required property string modelData
                            objectName:"petFestival_"+modelData
                            material:settings.material
                            Layout.preferredWidth:1; Layout.fillWidth:true; Layout.preferredHeight:34
                            text:({bow:"拜年",gift:"送红包",lantern:"提灯",startle:"惊跳",gold:"元宝",drop:"掉红包"})[modelData]
                            Accessible.name:Actions.title(modelData)
                            onClicked:settings.pets.play(modelData)
                        }
                    }
                }
                RowLayout {
                    visible:Mini.available(settings.pets.current.mini)
                    Layout.fillWidth:true; spacing:6
                    Text {text:"互动时变成 Q 版";font.pixelSize:13;color:Theme.textSecondary}
                    Switch {
                        objectName:"petChibi"; Accessible.name:"互动时变成 Q 版"
                        checked:settings.pets.chibi; onToggled:settings.pets.setChibi(checked)
                    }
                    Item {Layout.fillWidth:true}
                    GlassButton {
                        objectName:"petQActions"
                        visible:!!settings.pets.current.mini?.lunar
                        enabled:settings.pets.enabled
                        material:settings.material
                        text:"Q 版动作集";Layout.preferredHeight:34
                        onClicked:chibiMenu.open()
                    }
                    GlassButton {
                        material:settings.material;objectName:"petPlay_qPat";text:settings.pets.current.mini?.lunar ? "摸头" : "贴贴"
                        enabled:settings.pets.enabled;Layout.preferredHeight:34
                        onClicked:settings.pets.play("q:pat")
                    }
                    GlassButton {
                        material:settings.material;objectName:"petPlay_qLift";text:"拎起试玩"
                        enabled:settings.pets.enabled;Layout.preferredHeight:34
                        onClicked:settings.pets.play("q:lift")
                    }
                }
                GlassButton {
                    objectName:"petShowAurora"; visible:!settings.pets.enabled; material:settings.material
                    Layout.fillWidth:true; Layout.preferredHeight:36
                    text:"在桌面显示雪狐"; primary:true; onClicked: settings.pets.setEnabled(true)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            Text { text: "名字"; color: Theme.textSecondary; font.pixelSize: 13 }
            TextField {
                id: nameField
                objectName: "petName"
                Layout.fillWidth: true; maximumLength: 24; selectByMouse: true
                placeholderText: "给当前宠物起个名字"
                color: Theme.textPrimary; placeholderTextColor: Theme.textMuted; leftPadding: 10
                background: GlassSurface { material: settings.material; radius: 10; emphasis: nameField.activeFocus ? 0.8 : 0 }
                onEditingFinished: settings.pets.rename(settings.pets.currentId, text)
            }
        }
        Text {
            Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.textMuted; font.pixelSize: 12
            text: "支持导入表情图文件夹，或用角色全身图搭配 expressions 表情目录。原图将复制到本机宠物包。"
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            GlassButton {
                objectName: "petImportNew"; material: settings.material; text: "导入图片文件夹…"; glyph: "plus"
                onClicked: { folderPicker.replace = false; folderPicker.open() }
            }
            GlassButton {
                objectName: "petImportReplace"; material: settings.material; text: "用图片替换当前形象…"; glyph: "image"
                onClicked: { folderPicker.replace = true; folderPicker.open() }
            }
        }
        Text {
            visible: !!settings.feedback
            Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText
            text: settings.feedback; color: Theme.textSecondary; font.pixelSize: 12
        }
        Text {
            objectName: "petError"
            visible: !!settings.pets.error
            Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText
            text: settings.pets.error; color: Theme.dangerText; font.pixelSize: 12
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 8
            GlassButton { material: settings.material; text: "打开宠物包文件夹"; glyph: "folder"; onClicked: Qt.openUrlExternally(settings.pets.packFolder()) }
            GlassButton { material: settings.material; text: "重新载入"; onClicked: settings.pets.reload() }
            Item { Layout.fillWidth: true }
            GlassButton { material: settings.material; text: "完成"; onClicked: settings.close() }
        }
    }
    }
}
