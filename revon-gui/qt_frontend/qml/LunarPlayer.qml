import QtQuick
import "LunarActions.js" as Actions
import "LunarWalk.js" as Walk

// One owner for the seasonal timeline. The last gold pose remains a still
// image until wake-up. There is no animation driver on a sleeping desktop.
Item {
    id: player
    objectName:"lunarPlayer"
    required property var owner
    readonly property var boards:owner.pet.info.lunarActions || ({})
    readonly property bool playing:owner.action==="festival"
    readonly property bool sleeping:owner.lunar && owner.resting && !!boards.gold
    readonly property string actionKey:sleeping ? "gold" : playing ? requested : ""
    readonly property bool small:actionKey==="lantern" || actionKey==="drop"
    property real entrance:0
    property real returning:1
    property bool shownSmall:false
    readonly property bool preparing:small && owner.animate && entrance<88
    readonly property bool showing:!!actionKey && !preparing && !!art.item?.ready && owner.awake
    // Compress the original figure while the drawing is being decoded.
    // The two silhouettes have different head-to-body ratios. Match their
    // visual centre as well as their boots when handing off to the other.
    readonly property real compression:!owner.animate || owner.mini.active ? 0 :
        small ? Actions.smoothStep(entrance/88) :
        !owner.active && !owner.locked ? 1-Actions.smoothStep(returning) : 0
    readonly property real normalX:1-.230*compression
    readonly property real normalY:1-.336*compression
    readonly property int cell: !actionKey ? 0 : sleeping ? 7 : !owner.animate ?
        Actions.clips[actionKey].preview : Actions.indexAt(actionKey,elapsed)
    readonly property bool lantern:playing && actionKey==="lantern"
    property string requested:""
    property real elapsed:0
    property int loops:0
    property bool manual:false
    property int direction:-1
    property real startX:0
    property real distance:0
    property real remainder:0

    function supports(key) {
        return !!boards[key] && !!Actions.clips[key]
    }
    function begin(key,explicit) {
        if (!supports(key) || !owner.awake || owner.pet.held) return
        owner.interrupt()
        owner.pet.ambient="idle"
        owner.pet.chatter=""
        elapsed=0
        loops=0
        remainder=0
        requested=key
        manual=!!explicit
        if (key==="lantern" && owner.animate) {
            const area=owner.pet.area()
            startX=owner.pet.x
            const left=startX-area.left
            const right=area.right-owner.pet.width-startX
            direction=left>=196 || left>=right ? -1 : 1
            distance=Math.max(0,Math.min(196,direction<0 ? left : right))
            owner.pet.ambient="walk"
        }
        owner.action="festival"
    }

    function stop() {
        if (playing) owner.interrupt()
    }

    function touch(x,y) {
        const head=Actions.head(actionKey,cell)
        if (actionKey==="drop" && owner.animate)
            head[1]=(Actions.dropEyeHeight[cell]*Actions.clips.drop.height/
                     Actions.clips.drop.sourceHeight)+Actions.freeLift(elapsed)
        const facing=lantern && owner.animate ?
            (loops%4<2 ? -direction : direction)*Walk.turn((loops%2)*2*Walk.pace+elapsed) : 1
        const dx=x-width*.5-remainder-head[0]*facing
        return Math.abs(dx)<head[2] && Math.abs(y-(height-4-head[1]))<head[2]+4
    }
    function travel() {
        const x=startX+direction*distance*Walk.progress(loops,elapsed)
        owner.pet.x=Math.round(x)
        remainder=x-owner.pet.x
    }
    function advance(delta) {
        if (!playing || !owner.animate) return
        if (!showing) {
            if (preparing) entrance=Math.min(88,entrance+Math.max(0,Math.min(delta,33)))
            return
        }
        const period=Actions.duration(actionKey)
        // Read the authoritative Qt frame clock, including a dropped display
        // frame. Each drawing still receives one paint before advancing.
        const boundary=Actions.clips[actionKey].ends[cell]
        elapsed=Math.min(elapsed+Math.max(0,Math.min(delta,100)),boundary+32)
        if (elapsed>=period) {
            if (!lantern) {
                finish()
                return
            }
            elapsed-=period
            loops++
            if (!manual && loops>=4) {
                owner.pet.x=startX
                finish()
                return
            }
        }
        if (lantern) travel()
    }
    function finish() {
        if (!playing) return
        // A manually requested sleep may start during the previous task's
        // brief mood flash. A new task still interrupts through taskChanged().
        if (actionKey==="gold" && (manual || !owner.mood)) owner.pet.ambient="sleep"
        owner.interrupt()
    }
    onShowingChanged: if (showing && small && owner.animate) shownSmall=true
    onActionKeyChanged: {
        entrance=0
        elapsed=0
        remainder=0
        settle.stop()
        returning=1
        if (!actionKey && shownSmall && owner.animate && !owner.locked) settle.restart()
        shownSmall=false
    }
    NumberAnimation {
        id:settle
        target:player; property:"returning"; from:0; to:1; duration:132
    }
    onBoardsChanged: if (playing && !supports(requested)) stop()
    Connections {
        target:player.owner
        // Do not resume a reduced-motion preview as a moving loop. In
        // particular, that preview never chose a route or a starting point.
        function onAnimateChanged() {
            player.stop()
            settle.stop()
            player.returning=1
        }
    }
    FrameAnimation {
        objectName:"lunarClock"
        running:player.playing && (player.showing || player.preparing) && player.owner.animate
        onTriggered:player.advance(frameTime*1000)
    }
    Timer {
        interval:1200
        running:player.playing && player.showing && !player.owner.animate
        onTriggered:player.finish()
    }
    Timer {
        interval:3000
        running:player.playing && !player.showing
        onTriggered:player.stop()
    }
    Loader {
        id:art
        x:player.showing ? player.width/2+player.remainder : -player.width
        y:player.height-4
        active:!!player.actionKey && player.owner.awake
        sourceComponent:LunarStrip {
            boards:player.owner.pet.info.lunarSheets || ({})
            loop:player.loops
            direction:player.direction
            distance:player.distance
            objectName:"lunarSheet"
            actionKey:player.actionKey || "bow"
            source:player.boards[actionKey] || ""
            frame:player.cell
            elapsed:player.elapsed
            still:player.sleeping || !player.owner.animate
            onFailedChanged: if (failed) player.stop()
        }
    }
}
