import QtQuick
import QtQuick.Controls.FluentWinUI3 as WinUI
import "LunarActions.js" as Actions

PetFlyout {
    id: contextMenu
    objectName: "petMenu"
    readonly property bool trial: owner.previewOnly
    readonly property bool hasHost: !trial || fox
    readonly property bool fox: owner.isFox
    readonly property bool mini: fox && !!owner.fox && owner.fox.mini.available
    readonly property var acts: owner.acts
    readonly property bool hasActions: fox || !!(acts.pat || acts.belly || acts.tail || acts.feed || acts.celebrate)
    width: 244

    component Rule: WinUI.MenuSeparator {
        property bool offered: true
        visible: offered
        height: offered ? 9 : 0
        verticalPadding: 4
    }

    function showAt(anchor, point) {
        const pos = anchor.mapToGlobal(point.x,point.y)
        const area = owner.pets.workArea(Math.round(pos.x),Math.round(pos.y))
        const x0 = area.left - leftInset + 2, y0 = area.top - topInset + 2
        heightLimit = area.bottom - y0 + bottomInset - 2
        const h = Math.min(heightLimit,rowsHeight())
        const x1 = area.right + rightInset - width - 2
        const y1 = area.bottom + bottomInset - h - 2
        const x = Math.max(x0, Math.min(x1, pos.x > x1 ? pos.x-width : pos.x))
        const y = Math.max(y0, Math.min(y1, pos.y > y1 ? pos.y-h : pos.y))
        const local = anchor.mapFromGlobal(x, y)
        contextMenu.popup(anchor,local.x,local.y)
    }

    PetCommand {
        objectName: "petCmdHost"
        offered: contextMenu.hasHost
        symbol: contextMenu.trial ? (contextMenu.owner.host.visible ? "\uE8A0" : "\uE89F") : "\uE8A7"
        text: contextMenu.trial ? (contextMenu.owner.host.visible ? "收起动作面板" : "显示动作面板") : "打开 Revon"
        onTriggered: contextMenu.owner.activateHost()
    }
    PetCommand {
        objectName: "petCmdChat"
        offered: !contextMenu.trial && !!contextMenu.owner.petChat
        symbol: "\uE8F2"
        text: contextMenu.owner.chatOpen ? "收起聊天" : "聊两句"
        onTriggered: contextMenu.owner.toggleChat()
    }
    Rule { offered: contextMenu.hasHost && contextMenu.hasActions }
    PetFlyout {
        owner: contextMenu.owner
        itemId: "petCmdInteract"
        offered: !contextMenu.fox && contextMenu.hasActions
        title: "互动"
        symbol: "\uE76E"
        PetCommand { reserveIcon:false; offered: !!contextMenu.acts.pat; text: "摸摸头"; onTriggered: contextMenu.owner.triggerAction("pat") }
        PetCommand { reserveIcon:false; offered: !!contextMenu.acts.belly; text: "挠挠肚皮"; onTriggered: contextMenu.owner.triggerAction("belly") }
        PetCommand { reserveIcon:false; offered: !!contextMenu.acts.tail; text: "拍拍尾巴"; onTriggered: contextMenu.owner.triggerAction("tail") }
        PetCommand { reserveIcon:false; offered: !!contextMenu.acts.feed; text: "投喂小鱼干"; onTriggered: contextMenu.owner.triggerAction("feed") }
        PetCommand { reserveIcon:false; offered: !!contextMenu.acts.celebrate; text: "庆祝一下"; onTriggered: contextMenu.owner.triggerAction("celebrate") }
    }
    PetFlyout {
        id: outfits
        owner: contextMenu.owner
        itemId: "petCmdOutfit"
        title: "切换时装"
        symbol: "\uE790"
        offered: (contextMenu.owner.info.outfits || []).length > 1
        Instantiator {
            model: contextMenu.owner.info.outfits || []
            delegate: PetCommand {
                required property var modelData
                objectName: "petWear_" + modelData.id
                text: modelData.name
                option: true
                checked: modelData.id === contextMenu.owner.info.outfit
                onTriggered: Qt.callLater(contextMenu.owner.pets.setOutfit,modelData.id)
            }
            onObjectAdded: (index, object) => outfits.insertItem(index, object)
            onObjectRemoved: (index, object) => outfits.removeItem(object)
        }
    }
    PetFlyout {
        id: festival
        owner: contextMenu.owner
        itemId: "petCmdFestival"
        title: "新春限定"
        symbol: "\uE7C1"
        readonly property var keys: Actions.available(owner.info.lunarActions)
        offered:keys.length>0
        Instantiator {
            model: festival.keys
            delegate: PetCommand {
                required property string modelData
                objectName:"petFestival_"+modelData
                reserveIcon:false
                text:Actions.title(modelData)
                onTriggered:Qt.callLater(contextMenu.owner.triggerAction,modelData)
            }
            onObjectAdded:(index,item)=>festival.insertItem(index,item)
            onObjectRemoved:(index,item)=>festival.removeItem(item)
        }
    }
    PetFlyout {
        owner: contextMenu.owner
        itemId: "petCmdFox"
        title: "雪狐动作"
        symbol: "\uE768"
        offered: contextMenu.fox
        PetCommand { reserveIcon:false; objectName:"petCmdPat"; text:"摸摸头"; onTriggered: contextMenu.owner.triggerAction("pat") }
        PetCommand { reserveIcon:false; text:"摇尾巴"; onTriggered: contextMenu.owner.triggerAction("tail") }
        PetCommand { reserveIcon:false; text:"转一圈"; onTriggered: contextMenu.owner.triggerAction("turn") }
        PetCommand { reserveIcon:false; text:"走几步"; onTriggered: Qt.callLater(contextMenu.owner.triggerAction,"walk") }
        PetCommand { reserveIcon:false; text:"小跑"; onTriggered: Qt.callLater(contextMenu.owner.triggerAction,"run") }
        PetCommand { reserveIcon:false; text:"跳起来"; onTriggered: contextMenu.owner.triggerAction("jump") }
        PetCommand { reserveIcon:false; text:"坐一会儿"; onTriggered: contextMenu.owner.triggerAction("sit") }
        PetCommand { reserveIcon:false; text:"找星星"; onTriggered: contextMenu.owner.triggerAction("find") }
        Rule {}
        PetCommand {
            reserveIcon:false
            text:contextMenu.owner.ambient==="sleep" ? "叫醒" : "蜷起来睡觉"
            onTriggered:contextMenu.owner.triggerAction(contextMenu.owner.ambient==="sleep" ? "wake":"sleep")
        }
    }
    PetFlyout {
        owner: contextMenu.owner
        itemId: "petCmdMini"
        id:miniMenu
        readonly property var newYear:owner.info.lunarSheets || ({})
        heightLimit:{
            if (!owner || !newYear.pickup) return 382
            const area=owner.area()
            return Math.max(150,Math.min(570,area.bottom-area.top-52))
        }
        title: "Q 版互动"
        symbol: "\uE899"
        offered: contextMenu.mini
        PetCommand { reserveIcon:false; objectName:"petCmdBaiNian"; offered:!!contextMenu.owner.info.mini?.lunar
                     text:"拜年"; onTriggered: contextMenu.owner.triggerAction("q:hug") }
        PetCommand { reserveIcon:false; objectName:"petCmdHongBao"; offered:!!contextMenu.owner.info.mini?.lunar
                     text:"接福"; onTriggered: contextMenu.owner.triggerAction("q:surprise") }
        PetCommand { reserveIcon:false; objectName:"petCmdBlink"; offered:!!miniMenu.newYear.blink
                     text:"呼吸眨眼"; onTriggered:contextMenu.owner.triggerAction("q:blink") }
        PetCommand { reserveIcon:false; objectName:"petCmdCheek"; offered:!!miniMenu.newYear.cheek
                     text:"托腮笑"; onTriggered:contextMenu.owner.triggerAction("q:cheek") }
        PetCommand { reserveIcon:false; objectName:"petCmdQPat"; text:"摸摸头"; onTriggered: contextMenu.owner.triggerAction("q:pat") }
        PetCommand { reserveIcon:false; text:miniMenu.newYear.sway ? "摇摆" : "碰尾巴"
                     onTriggered:contextMenu.owner.triggerAction(miniMenu.newYear.sway ? "q:sway" : "q:tickle") }
        PetCommand { reserveIcon:false; text:miniMenu.newYear.jump ? "新春跳" : "开心欢呼"
                     onTriggered:contextMenu.owner.triggerAction("q:joy") }
        PetCommand { reserveIcon:false; objectName:"petCmdKick"; offered:!!miniMenu.newYear.kick
                     text:"空中连踢"; onTriggered:contextMenu.owner.triggerAction("q:kick") }
        PetCommand { reserveIcon:false; objectName:"petCmdLand"; offered:!!miniMenu.newYear.land
                     text:"落地回弹"; onTriggered:contextMenu.owner.triggerAction("q:land") }
        Rule {}
        PetCommand { reserveIcon:false; text:"向左走"; onTriggered: contextMenu.owner.triggerAction("q:left") }
        PetCommand { reserveIcon:false; text:"向右走"; onTriggered: contextMenu.owner.triggerAction("q:right") }
        PetCommand { reserveIcon:false; objectName:"petCmdFall"; offered:!!contextMenu.owner.info.mini?.fall || !!contextMenu.owner.info.mini?.lunar
                     text:"直落回弹"; onTriggered:contextMenu.owner.triggerAction("q:fall") }
        PetCommand { reserveIcon:false; objectName:"petCmdDrift"; offered:!!contextMenu.owner.info.mini?.fall_alt || !!contextMenu.owner.info.mini?.lunar
                     text:"飘落回弹"; onTriggered:contextMenu.owner.triggerAction("q:drift") }
        PetCommand { reserveIcon:false; text:miniMenu.newYear.pickup ? "拎起、连踢和落地" : "演示拎起和落地"; onTriggered: contextMenu.owner.triggerAction("q:lift") }
    }
    Rule { offered: contextMenu.fox }
    PetCommand {
        objectName: "petCmdChibi"
        offered: contextMenu.mini
        symbol: "\uE8B1"
        text: "互动时变成 Q 版"
        option:true
        checked:contextMenu.owner.pets.chibi
        onTriggered: Qt.callLater(contextMenu.owner.pets.setChibi, !contextMenu.owner.pets.chibi)
    }
    PetCommand {
        objectName: "petCmdRoam"
        offered:contextMenu.fox
        symbol: "\uE805"
        text: "自动散步"
        option:true
        checked:contextMenu.owner.pets.roaming
        onTriggered: Qt.callLater(contextMenu.owner.pets.setRoaming, !contextMenu.owner.pets.roaming)
    }
    Rule { offered: contextMenu.hasActions || contextMenu.hasHost }
    PetFlyout {
        id: choices
        owner: contextMenu.owner
        itemId: "petCmdSwitch"
        title: "切换桌宠"
        symbol: "\uE8AB"
        Instantiator {
            model: contextMenu.owner.pets.packs
            delegate: PetCommand {
                required property var modelData
                objectName:"petCmdPick_"+modelData.id
                text:modelData.name
                option:true
                checked:modelData.id===contextMenu.owner.pets.currentId
                onTriggered: Qt.callLater(contextMenu.owner.pets.select, modelData.id)
            }
            onObjectAdded: (index,object) => choices.insertItem(index,object)
            onObjectRemoved: (index,object) => choices.removeItem(object)
        }
    }
    PetCommand {
        objectName: "petCmdSettings"
        offered:!contextMenu.trial
        text:"桌宠设置…"
        symbol:"\uE713"
        onTriggered: { contextMenu.owner.activateHost(); contextMenu.owner.settingsRequested() }
    }
    Rule {}
    PetCommand {
        objectName:"petCmdClose"
        text: contextMenu.trial ? "关闭试玩" : "关闭桌宠"
        symbol:"\uE711"
        hint:"Alt+F4"
        onTriggered:contextMenu.owner.closeCompanion()
    }
}
