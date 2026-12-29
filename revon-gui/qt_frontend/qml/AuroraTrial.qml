import QtQuick
import QtQuick.Window
import QtQuick.Controls
import QtQuick.Layouts
import "AuroraMini.js" as Mini
import "ChristmasMini.js" as Christmas
import "LunarActions.js" as Actions

Window {
    id: deck
    objectName:"auroraTrial"
    title:"Revon · Aurora 01"
    flags:Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
    property string selection:""
    readonly property var specials:Actions.available(trialPets.current.lunarActions)
    readonly property bool hasFestival:specials.length>0
    readonly property bool festival:hasFestival && (selection==="" || selection==="festival")
    readonly property var tabsModel: {
        const choices=[]
        if (hasFestival) choices.push(["festival","新春限定"])
        if (hasMini) choices.push(["chibi","Q 版互动"])
        choices.push(["regular","原形动作"])
        return choices
    }
    onHasFestivalChanged:selection=""
    readonly property bool hasMini: Mini.available(trialPets.current.mini)
    readonly property bool winter: !!trialPets.current.mini?.pickup
    readonly property bool lunar: !!trialPets.current.mini?.lunar
    readonly property var reactions: winter ? Christmas.actions : Mini.reactions
    readonly property bool mini: !festival && hasMini && selection!=="regular"
    readonly property bool newYear: mini && lunar
    readonly property int controlsTop: 99 + (closet.options.length>1 ? 70 : 0)
    readonly property int gridTop: controlsTop + (tabsModel.length>1 ? 52 : 0)
    onHeightChanged: if (visible && actor) Qt.callLater(dock)
    width:380; height:gridTop+(festival?304:newYear?341:mini?301:156); color:"transparent"
    visible:true
    function dock() {
        const box=trialPets.workArea(actor.x+actor.width/2,actor.y+actor.height/2)
        const left=actor.x-deck.width-10
        const right=actor.x+actor.width+10
        const above=actor.y-height-6, below=actor.y+actor.height+6
        const across=above>=box.top || below+height<box.bottom
        x=Math.max(box.left+4,Math.min(box.right-width-4,across?actor.x+actor.width/2-width/2:(left>=box.left?left:right)))
        y=across ? (above>=box.top?above:below) : Math.max(box.top+4,Math.min(box.bottom-height-4,actor.y+actor.height-height))
    }
    Component.onCompleted: Qt.callLater(dock)
    PetWindow {
        id: actor; host:deck; previewOnly:true; reduced:false
        pets:trialPets; visible:trialPets.enabled
        onPreviewRequested: {
            if (!isFox) {
                showContextMenu(contentItem,Qt.point(width/2,height/2))
                return
            }
            if (deck.visible) deck.hide()
            else { deck.dock(); deck.show(); deck.raise() }
        }
        onClosing: Qt.quit()
    }
    Connections {
        target:trialPets
        function onChanged() {
            if (!trialPets.enabled) Qt.quit()
            else if (!actor.isFox) deck.hide()
        }
    }
    Shortcut { sequence:"Escape"; enabled: !actor.menuOpen; onActivated: deck.hide() }
    onClosing: Qt.quit()
    TapHandler {
        acceptedButtons: Qt.RightButton
        onTapped: p => actor.showContextMenu(deck.contentItem, p.position)
    }
    Rectangle {
        anchors.fill:parent; radius:22; border.color:"#677392b6"
        gradient:Gradient {
            GradientStop{ position:0; color:deck.lunar ? "#fc432135" : "#fa21304b" }
            GradientStop{ position:1; color:deck.lunar ? "#fc180f22" : "#fa0c1223" }
        }
        MouseArea {
            anchors.left:parent.left; anchors.right:parent.right; height:78
            cursorShape:Qt.SizeAllCursor; onPressed:deck.startSystemMove()
        }
        Text { x:18; y:13; text:deck.lunar ? "✿   REVON   /   梅雪迎春" : "✦   REVON   /   AURORA  01"; color:deck.lunar ? "#fdd79e" : "#8ceee0"; font.pixelSize:12; font.weight:Font.DemiBold; font.letterSpacing:1.3 }
        Text { x:18; y:36; text:"极光雪狐"; font.pixelSize:21; font.weight:Font.DemiBold; color:"#fcfbff" }
        Text {
            x:116;y:44;text:"本机试玩";color:"#b0c4e0";font.pixelSize:12
        }
        ToolButton {
            id: hidePanel
            objectName:"hidePanel"
            anchors.right:parent.right; anchors.rightMargin:10;y:10;width:38;height:36
            background:Rectangle { radius:10;color:hidePanel.hovered?"#22ffffff":"transparent" }
            contentItem:Text { text:"−"; color:"#e2efff"; font.pixelSize:20;verticalAlignment:Text.AlignVCenter;horizontalAlignment:Text.AlignHCenter }
            Accessible.name:"收起面板"; onClicked:deck.hide()
        }
        Text {
            x:18;y:68
            text:deck.festival ? (actor.fox?.festival.lantern ? "再次点提灯按钮即可停止，轻点雪狐也能停下。" :
                  "轻点尾巴送红包，长按拎起还有惊喜。") :
                 deck.lunar ? "连摸四次变小，长按拎起，松手看她着陆。" :
                 deck.winter ? "按住拎起，横向拖动后松手可触发飘落。" :
                 deck.hasMini ? "试着连续摸摸头，点身体收放面板。" :
                 "原形时装 · 滚轮转身，点身体收放面板。"
            color:Theme.textSecondary; font.pixelSize:13
        }
        AuroraWardrobe {
            id: closet
            x:16; y:99; width:parent.width-32; height:58
            pets: trialPets
        }
        Rectangle {
            id: tabs; visible:deck.tabsModel.length>1
            x:16;y:deck.controlsTop;width:parent.width-32;height:40;radius:13;color:"#66081225"
            Row {
                anchors.centerIn:parent
                Repeater {
                    model:deck.tabsModel
                    Button {
                        id: tab
                        required property var modelData
                        readonly property string mode:modelData[0]
                        objectName:mode+"Tab"
                        readonly property bool current:mode===(deck.festival?"festival":deck.mini?"chibi":"regular")
                        width:(tabs.width-6)/deck.tabsModel.length;height:34
                        text:modelData[1]
                        onClicked: {
                            if (deck.festival && actor.fox?.festival.lantern) actor.fox.festival.stop()
                            deck.selection=mode
                        }
                        background: Rectangle {
                            radius:11
                            color:tab.current?(deck.lunar?"#9d3345":"#324974"):tab.hovered?"#18c5dbff":"transparent"
                            border.color:tab.current?(deck.lunar?"#cdb176":"#558adaea"):"transparent"
                        }
                        contentItem: Text {text:tab.text;horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter
                            color:tab.current?"#f0f6ff":"#acbedc";font.pixelSize:13;font.weight:tab.current?Font.DemiBold:Font.Normal}
                    }
                }
            }
        }
        LunarActionGrid {
            visible:deck.festival
            x:17; y:deck.gridTop
            pets:trialPets
            player:actor.fox?.festival || null
            keys:deck.festival ? deck.specials : []
        }
        LunarQGrid {
            objectName:"lunarTrialGrid"
            visible:deck.newYear
            x:16;y:deck.gridTop
            actor:actor.fox?.mini || null
            pets:trialPets
        }
        Grid {
            visible:!deck.festival && !deck.newYear
            x:16;y:deck.gridTop;columns:4; rowSpacing:7;columnSpacing:8
            Repeater {
                model:deck.newYear ? [] : deck.mini ? deck.reactions :
                      [["pat","摸头"],["tail","摇尾"],["turn","转身"],["find","找星星"],
                       ["walk","散步"],["run","小跑"],["jump","起跳"],["sit","坐下"]]
                Button {
                    id: control
                    required property var modelData
                    required property int index
                    readonly property var preview: {
                        if (!deck.mini) return null
                        if (deck.winter && modelData.length===4)
                            return Christmas.preview(modelData,!!trialPets.current.mini?.fall_alt)
                        return null
                    }
                    readonly property var box:preview ? preview.box : Mini.rect(6,Math.min(7,index))
                    objectName:(deck.mini?"try_q_":"try_")+modelData[0]
                    width:81;height:deck.mini?90:40
                    enabled:modelData[0]!=="drift" || deck.lunar || !!trialPets.current.mini?.fall_alt
                    opacity:enabled ? 1 : .45
                    text:modelData[1];onClicked:trialPets.play((deck.mini?"q:":"")+modelData[0])
                    readonly property bool selected:deck.mini ? actor.fox?.mini.key===modelData[0] : actor.fox?.action===modelData[0]
                    background:Rectangle {
                        radius:13; border.width:1
                        border.color:control.selected||control.visualFocus ? (deck.lunar?"#ffd48c":"#91e7df") :
                                     (deck.lunar?"#53414f":"#49627eaa")
                        color:deck.lunar ? (control.down?"#79273c":control.selected?"#8c3341":control.hovered?"#5b2c40":"#14fff6e6") :
                              control.down?"#365e82":control.selected?"#235467":control.hovered?"#364b6b":"#17ffffff"
                    }
                    contentItem: Item {
                        Image {
                            visible:deck.mini
                            anchors.horizontalCenter:parent.horizontalCenter; y:-2
                            width:deck.winter || deck.lunar ? 60 : 52;height:59; fillMode:Image.PreserveAspectFit
                            source:!visible ? "" : control.preview ?
                                trialPets.current.mini[control.preview.name] || "" : trialPets.current.mini?.reactions || ""
                            sourceClipRect:Qt.rect(control.box[0],control.box[1],control.box[2],control.box[3])
                            mipmap:true
                        }
                        Text { text:control.text; color:control.selected?(deck.lunar?"#ffe5b5":"#aafff3"):"#eff5ff"; font.pixelSize:13
                            anchors.horizontalCenter:parent.horizontalCenter; anchors.bottom:parent.bottom
                            anchors.bottomMargin:deck.mini?0:5 }
                    }
                }
            }
        }
        Row {
            x:16;y:deck.gridTop+198;spacing:8;visible:deck.mini && !deck.lunar
            Repeater {
                model:deck.lunar ? [] : [["left","←  向左走"],["lift","拎起 · 挣扎 · 落地"],["right","向右走  →"]]
                Button {
                    id: act;required property int index;required property var modelData
                    objectName:"try_q_"+modelData[0]
                    width:index===1?150:91;height:40
                    text:modelData[1];onClicked:trialPets.play("q:"+modelData[0])
                    readonly property bool selected:actor.fox?.mini.key===modelData[0]
                    background:Rectangle {radius:12; border.color:deck.lunar?(act.selected?"#ffe3ae":"#835562"):act.selected?"#91e7df":"#435776"
                        color:deck.lunar ? (act.selected?"#994037":act.hovered?"#83374d":act.index===1?"#78293b":"#442538") :
                            act.down?"#294875":act.selected?"#1d565e":act.hovered?"#385477":act.index===1?"#2f4567":"#23304a"}
                    contentItem:Text {text:act.text; color:act.selected?"#bafff6":"#ecf2ff"; font.pixelSize:13
                        horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter}
                }
            }
        }
        RowLayout {
            x:15; y:deck.height-54; width:350; height:40
            Switch {
                objectName:"trialRoam"; text:"自动散步";font.pixelSize:12; checked:trialPets.roaming
                palette.windowText:"#d7e5fa"; palette.text:"#d7e5fa"; palette.highlight:"#175e62"
                onToggled:trialPets.setRoaming(checked)
            }
            Item { Layout.fillWidth:true }
            Repeater {
                model:[actor.ambient==="sleep"?"叫醒":"睡觉","结束试玩"]
                Button {
                    id: cmd
                    required property string modelData
                    required property int index
                    objectName:index===0?"try_sleep":"exitTrial"
                    Layout.preferredWidth:index===0?64:82; Layout.preferredHeight:36
                    background:Rectangle { radius:11; color:cmd.hovered?"#26ffffff":"transparent" }
                    contentItem:Text { horizontalAlignment:Text.AlignHCenter; verticalAlignment:Text.AlignVCenter; text:cmd.modelData; color:cmd.index===0?"#b8ccff":"#deeaff"; font.pixelSize:13 }
                    text:modelData
                    onClicked: {
                        if (index===1) Qt.quit()
                        else trialPets.play(actor.ambient==="sleep"?"wake":"sleep")
                    }
                }
            }
        }
    }
}
