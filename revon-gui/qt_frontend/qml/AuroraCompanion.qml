import QtQuick
import QtQuick.Window
import "AuroraMotion.js" as Motion
import "AuroraFrames.js" as Frames
import "AuroraRig.js" as Rig
import "AuroraKinetics.js" as K

// Isolated movement channel. All requests are resolved against one state:
// manual manipulation > chat > explicit reaction > task mood > idle.
Item {
    id: fox
    objectName: "auroraCompanion"
    required property var pet
    readonly property bool dressed: !!pet.info.outfitSource
    readonly property bool winter: dressed && pet.info.outfit==="christmas"
    readonly property bool lunar: dressed && pet.info.outfit==="lunar"
    readonly property bool awake: visible && pet.live
    readonly property bool animate: awake && !pet.reduced
    readonly property bool locked: pet.held || pet.chatOpen || pet.interacting
    readonly property string mood: pet.pets.mood
    readonly property bool resting: pet.ambient === "sleep"
    property alias mini: little
    property alias festival: seasonal
    readonly property bool morph: little.available && pet.pets.chibi
    readonly property bool active: action !== "" || little.active
    readonly property bool travelling: animate && (action === "walk" || action === "run")
    readonly property string gesture: animate && action && sequence[index] ? sequence[index][3] || "" : ""
    readonly property bool usingRig: (travelling || !!gesture) && !little.active
    readonly property bool articulated: usingRig && (dressed || stride.ready)
    property var response: K.springs()
    property real patSide: 1
    property int patLevel: 0
    property real gripAngle: 0
    property real gripSpeed: 0
    property real legSwing: 0
    readonly property bool carrying: animate && pet.held && !little.active && !pet.chatOpen
    readonly property real yaw: {
        if (!animate || action!=="turn" || sheet!=="views") return 0
        const end=index===sequence.length-1
        const t=index===0 ? .5*cellPhase : end ? .5*(cellPhase-1) : cellPhase-.5
        return t*Math.PI/4
    }
    property vector4d bones: Qt.vector4d(0,0,0,0)
    property vector4d inertia: Qt.vector4d(0,0,0,0)
    property real actionMs: 0
    property real cellMs: 0
    property real remainder: 0
    property var path: K.plan(174,false)
    property var skeleton: null
    readonly property int heading: (travelling && endX < startX) || gesture==="standLeft" ? -1 : 1
    readonly property real cellDuration: sequence[index] ? sequence[index][2] : 0
    readonly property real cellPhase: Math.min(1,cellMs/Math.max(1,cellDuration))
    readonly property bool stillFrame: !animate || action==="inspect" || cellDuration>2000
    property string action: ""
    property var sequence: []
    property int index: 0
    property int direction: 0
    property int targetDirection: 0
    property bool nearby: false
    property int idleBeat: 0
    property real travelFraction: 0
    property real roamOrigin: NaN
    property real startX: 0
    property real endX: 0
    property int nextSign: -1
    property bool running: false
    property bool automatic: false
    property real lift: 0
    property bool initialized: false
    readonly property var travelPose: Frames.gait(endX>startX?1:-1, Math.abs(endX-startX)*travelFraction,running)
    readonly property var current: {
        if (little.active) return little.phase==="shrink" && little.fromPose ? little.fromPose : ["idle",0]
        if (pet.held) return ["leap",2]
        if (articulated) return ["views",heading>0?2:6]
        if (travelling) return [travelPose.sheet,travelPose.index]
        if (active && sequence[index]) return sequence[index]
        if (resting) return ["poses",7]
        if (!pet.chatOpen && mood==="think") return ["poses",5]
        if (!pet.chatOpen && mood==="worried") return ["views",7]
        if (direction) return ["views",direction]
        return ["idle",0]
    }
    readonly property string sheet: current[0]
    readonly property int frameIndex: current[1]
    readonly property real rise: pet.held ? 4 : articulated && skeleton ? skeleton.lift :
                                 travelling ? travelPose.lift : lift
    readonly property bool sitting: sheet==="leap" && (frameIndex===4 || frameIndex===5)
    readonly property bool snoozing: sheet==="poses" && frameIndex===7

    function pull(dx,seconds) {
        if (!carrying) return
        const speed=dx/K.clamp(seconds,.008,.10)
        gripSpeed=K.clamp(gripSpeed*.51+speed*.0029,-2.45,2.45)
    }
    onCarryingChanged: if (!carrying) { gripSpeed=0; gripAngle=0 }
    function swing(dt) {
        // Damped pendulum with substeps; angle stays within the clear edge of the window.
        const n=Math.max(1,Math.ceil(dt*120)), h=dt/n
        let v=gripSpeed, a=gripAngle
        for (let j=0;j<n;j++) {
            v-=(184*Math.sin(a)+10*v)*h
            a=K.clamp(a+v*h,-.135,.135)
        }
        if (Math.abs(a)<.0005 && Math.abs(v)<.005) { v=0; a=0 }
        gripSpeed=v;gripAngle=a
    }
    function follow(dt) {
        if (!awake || !animate || little.active || articulated || action==="tail") return
        const side = sheet==="pat_laugh" ? [-1,0,1,1,1,0,-1,-1][frameIndex] :
                     Frames.isPat(sheet) ? -1 : sheet==="idle" ? (frameIndex===6?1:-1) : sheet==="views" ? (frameIndex>=4?1:-1) : 0
        const sign = action==="pat" ? patSide : action==="depart" ? (endX>startX?1:-1) : frameIndex>=4?-1:1
        const y=K.secondary(response,dt,action,actionMs,cellPhase,sign,patLevel)
        const r=response.rot
        const factor=sheet==="poses"||sheet==="leap" ? .28 : 1
        const seated=sitting && frameIndex===5
        legSwing=seated ? .081*Math.sin(response.time*4.04) : 0
        bones=Qt.vector4d(r[0]*factor,r[1]*factor,r[2]*factor,
                          seated ? .045*Math.sin(response.time*3.0) : r[3])
        inertia=Qt.vector4d(y*factor,seated?1:side,r[4]*.56,r[5]*factor)
    }
    function resetBones() {
        response=K.springs()
        legSwing=0
        bones=Qt.vector4d(0,0,0,0)
        inertia=Qt.vector4d(0,0,0,0)
    }
    function interrupt() {
        if (little.active) little.cancel()
        exposure.stop()
        stars.stop()
        patLevel=0
        actionMs=0
        cellMs=0
        remainder=0
        skeleton=null
        turnClock.stop()
        lift = 0
        index = 0
        action = ""
        sequence = []
        direction = 0
        targetDirection = 0
        nearby = false
        if (pet.ambient === "walk") pet.ambient = "idle"
    }
    function attend() {
        interrupt()
        pet.ambient = "idle"
        pet.chatter = ""
        if (awake && !locked && !mood) sleepClock.restart()
    }
    function inspect(step) {
        if (locked || !awake || !step) return
        const angle=action==="inspect" ? frameIndex : direction
        attend()
        sequence=[Motion.view((angle+(step>0?1:7))%8,1900)]
        action="inspect"
        expose()
    }
    function miniAction(name, grab) {
        if (!little.available || !awake || pet.chatOpen || (pet.held && !grab)) return false
        if (!grab && little.retarget(name)) return true
        attend()
        return little.start(name,grab)
    }
    function ask(name) {
        if (!awake || pet.held) return
        if (pet.chatOpen) pet.chatOpen = false
        if (name==="sleep" && seasonal.supports("gold")) {
            seasonal.begin("gold",true)
            return
        }
        if (seasonal.supports(name)) {
            if (name==="lantern" && seasonal.lantern) seasonal.stop()
            else seasonal.begin(name,true)
            return
        }
        if (name.indexOf("q:")===0) { miniAction(name.slice(2),false); return }
        attend()
        if (name==="walk" || name==="run") stroll(name==="run",false)
        else if (name==="sleep") play("drowse")
        else play(name)
    }
    function play(name) {
        if (!awake || pet.held || (pet.chatOpen && name!=="pat")) return
        if (lunar) {
            const key=({greet:"bow",drowse:"gold",alert:"startle"})[name]
            if (key && seasonal.supports(key)) {
                seasonal.begin(key,false)
                return
            }
        }
        interrupt()
        const clip=Motion.clip(name,!animate)
        if (!clip.length) return
        if (name==="tail") resetBones()
        if (name==="pat") patLevel=1
        sequence=clip
        action=name
        expose()
        if (animate && (name==="find" || name==="greet")) stars.restart()
    }
    function expose() {
        if (!sequence[index]) return
        if (action==="drowse" && index===sequence.length-1 && !mood && !locked) {
            pet.ambient="sleep"
            interrupt()
            return
        }
        // Hold long, motionless cells without a frame callback.
        if (stillFrame) {
            exposure.interval=cellDuration
            exposure.restart()
        } else if (gesture) {
            skeleton=K.gesture(gesture,0,0)
        }
    }
    function advance() {
        cellMs=0
        lift=0
        if (index+1 < sequence.length) {
            index++
            expose()
            return
        }
        if (action==="depart") {
            if (locked || mood || !animate) { interrupt(); return }
            sequence=[]
            index=0
            actionMs=0
            travelFraction=0
            skeleton=K.gait(path,0)
            action=running?"run":"walk"
            pet.ambient="walk"
            return
        }
        interrupt()
    }
    function tick(seconds) {
        if (!awake || !animate || !action || little.active || stillFrame) return
        const step = Math.min(.05,Math.max(0,seconds))*1000
        actionMs+=step
        if (travelling) {
            const pose=K.gait(path,actionMs)
            const x=startX+heading*pose.distance
            travelFraction=pose.distance/path.span
            if (pet.x!==Math.round(x)) pet.x=Math.round(x)
            // The OS positions top-level windows on integral coordinates.
            // Keep the remainder on the drawing so the foot stays planted.
            remainder=x-pet.x
            skeleton=pose
            if (actionMs>=path.ms) {
                if (!automatic) roamOrigin=pet.x
                const side=heading>0?1:7
                interrupt()
                sequence=[Motion.view(side===1?2:6,74),Motion.view(side,110),Motion.idle(0,160)]
                action="arrive"
                expose()
            }
            return
        }
        cellMs+=step
        if (cellMs>=cellDuration) {
            const over=cellMs-cellDuration
            advance()
            if (!action || travelling || stillFrame) return
            cellMs=over
        }
        if (gesture) {
            if ((gesture==="jump" || gesture==="takeoff") && cellMs>=K.liftOff && cellMs-step<K.liftOff)
                stars.restart()
            skeleton=K.gesture(gesture,cellMs,cellPhase)
            if (!dressed && !stride.ready) lift=skeleton.lift
        } else if (action==="sit") {
            lift=K.seatHeight(frameIndex,cellPhase)
        }
    }
    function stroll(fast, auto) {
        if (!awake || pet.held || pet.chatOpen || resting || mood || (auto && (locked || !pet.pets.roaming))) return
        if (!animate) { play(fast?"run":"walk"); return }
        interrupt()
        automatic=auto
        running=fast
        const area=pet.area()
        const lo=area.left, hi=area.right-pet.width
        // Keep natural wandering close to the user's last drop. A manual
        // excursion chooses a side with sufficient room on the same monitor.
        const span=fast?345:174
        if (!auto || !isFinite(roamOrigin) || Math.abs(roamOrigin-pet.x)>245)
            roamOrigin=pet.x
        const left=auto?Math.max(lo,roamOrigin-245):lo
        const right=auto?Math.min(hi,roamOrigin+245):hi
        startX=pet.x
        endX=Motion.route(startX,left,right,span,nextSign)
        if (Math.abs(endX-startX)<42 || startX<left || startX>right) return
        path=K.plan(Math.abs(endX-startX),fast)
        const sign=endX>startX?1:-1
        nextSign=-sign
        sequence=[Motion.view(sign===1?1:7,fast?64:93),Motion.view(sign===1?2:6,fast?50:72)]
        action="depart"
        expose()
    }
    function aim(bearing) {
        nearby=bearing>=0
        targetDirection=Math.max(0,bearing)
        if (targetDirection!==direction && !turnClock.running) {
            direction=Frames.toward(direction,targetDirection)
            if (direction!==targetDirection) turnClock.restart()
        }
    }
    function taskChanged() {
        if (!initialized || !awake || locked || little.active) return
        if (mood) attend()
        if (mood==="happy") play("jump")
        else if (mood==="worried") play("alert")
    }
    function lookAt(x,y) {
        if (!animate || locked || active || resting || mood) return
        const dx=x-width*.5
        aim(Math.abs(dx)<width*.13?0:dx>0?1:7)
    }
    function contactRegion(x,y) {
        if (little.compact) return little.contactRegion(x,y)
        if (seasonal.showing && !resting) return seasonal.touch(x,y) ? "pat" : "turn"
        const head=Rig.head(sheet,frameIndex,width,height,rise,articulated?skeleton:null,heading)
        if (dressed && snoozing) {
            head[0]=width*.5-5
            head[1]=height-135
            head[3]=32
        }
        if (Math.abs(x-head[0])<=head[2] && Math.abs(y-head[1])<=head[3]) return "pat"
        if (y>height*.50 && Math.abs(x-width*.5)>width*.13) return "tail"
        return "turn"
    }
    function pat(x,count) {
        if (!awake || pet.held) return
        if (little.active && little.retarget(count===3?"joy":"pat")) return
        patSide=x<width*.5-1 ? -1 : 1
        if (count>=4 && morph) {
            // Shrink the pose being petted, without flashing the idle sprite.
            const from=[sheet,frameIndex]
            attend()
            little.start("pat",false,from)
            return
        }
        const level=Math.min(3,count||1)
        if (action!=="pat" || level===1) play("pat")
        if (level<=patLevel) return
        // Promote in place. The previous pose timer can otherwise cut a new
        // reduced-motion hold short or schedule a stale frame after the tap.
        exposure.stop()
        patLevel=level
        index=0
        actionMs=0
        cellMs=0
        sequence=Motion.petting(level,!animate,pet.info.motion)
        expose()
    }

    // One display-synchronised clock for locomotion and active gestures.
    FrameAnimation {
        id: motionClock
        objectName:"auroraMotionClock"
        running: fox.awake && !little.active && !seasonal.playing && ((!!fox.action && !fox.stillFrame) ||
                 (fox.carrying && (fox.gripSpeed!==0 || fox.gripAngle!==0)))
        onTriggered: {
            if (fox.carrying) { fox.swing(Math.min(.05,frameTime)); return }
            fox.tick(frameTime)
            fox.follow(Math.min(.05,frameTime))
        }
    }
    // Idle breathing is subpixel and infrequent. No continuous animation
    // driver while asleep, hidden, held, in chat or in reduced-motion mode.
    Timer {
        objectName: "auroraBreath"
        interval: fox.sitting ? 33 : 60
        repeat: true
        running: fox.animate && !fox.locked && !fox.resting && !little.active && !motionClock.running && !seasonal.playing
        onTriggered: fox.follow(interval/1000)
    }
    Timer {
        id: exposure
        objectName: "auroraExposure"
        onTriggered: fox.advance()
    }
    Timer {
        id: turnClock; interval:95; repeat:true
        onTriggered: {
            fox.direction=Frames.toward(fox.direction,fox.targetDirection)
            if (fox.direction===fox.targetDirection) stop()
        }
    }
    Timer {
        objectName: "auroraLook"
        interval:165; repeat:true
        running: fox.animate && !fox.locked && !fox.resting && !fox.active && !fox.mood
        onTriggered: {
            const x=fox.pet.x+fox.pet.width/2
            const y=fox.pet.y+fox.pet.bubbleSpace+fox.height*.31
            fox.aim(fox.pet.pets.attention(x,y,fox.width))
        }
    }
    Timer {
        id: idleClock
        interval: 2550; repeat:true
        running: fox.animate && !fox.locked && !fox.resting && !fox.active && !fox.mood
        onTriggered: {
            interval=2400+Math.random()*2300
            fox.idleBeat++
            if (fox.direction) return
            if (fox.idleBeat%5===0) fox.play("tail")
            else fox.play(fox.idleBeat%3===0?"ears":"blink")
        }
    }
    Timer {
        objectName: "auroraRoam"
        interval: 14300 + Math.random()*8000; repeat:true
        running: fox.animate && fox.pet.pets.roaming && !fox.locked && !fox.resting && !fox.mood
        onTriggered: {
            // A blink or an ear flick may overlap a planned walk. Defer briefly
            // instead of losing the whole opportunity and waiting another 30s.
            if (fox.nearby) { interval=4700; return }
            if (fox.active) { interval=1250; return }
            interval=17900+Math.random()*14000
            if (fox.lunar && seasonal.supports("lantern") && Math.random()<.5)
                seasonal.begin("lantern",false)
            else fox.stroll(Math.random()<.22,true)
        }
    }
    // Ambient motion does not count as user activity or prevent sleep.
    Timer {
        id: sleepClock; objectName: "auroraSleep"
        interval:120000
        running: fox.awake && !fox.locked && !fox.resting && !fox.mood
        onTriggered: {
            if (little.active || seasonal.playing) restart()
            else if (fox.awake && !fox.locked && !fox.mood) fox.play("drowse")
        }
    }
    Connections {
        target: fox.pet.pets
        function onPlayRequested(name) { fox.ask(name) }
        function onChanged() {
            if (little.active && little.realGrab && !fox.morph) little.cancel()
            if (seasonal.lantern && !seasonal.manual && !fox.pet.pets.roaming) seasonal.stop()
            if (fox.automatic && !fox.pet.pets.roaming && (fox.travelling || fox.action==="depart")) fox.interrupt()
        }
    }
    function greetWhenReady() {
        if (!initialized || !awake || active || locked || resting) return
        if (mood) taskChanged()
        else if (animate) play("greet")
    }
    onAwakeChanged: {
        if (!initialized) return
        if (!awake) interrupt()
        else Qt.callLater(greetWhenReady)
    }
    onAnimateChanged: if (!animate && initialized) { interrupt(); resetBones() }
    onMoodChanged: taskChanged()
    Component.onCompleted: {
        initialized=true
        Qt.callLater(greetWhenReady)
    }

    // A slim seat is drawn behind the hands; it disappears with the sitting pose.
    Rectangle {
        width:174; height:5; radius:2.5
        anchors.horizontalCenter:parent.horizontalCenter
        y:fox.height-4-89
        visible:fox.sitting
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position:0; color:"#00467f88" }
            GradientStop { position:.18; color:"#e39af4ed" }
            GradientStop { position:.64; color:"#edd2ceff" }
            GradientStop { position:1; color:"#008b87fa" }
        }
    }
    Loader {
        id: costume
        width:fox.width*2; height:(fox.height+44)*2; y:-44
        active:fox.dressed
        visible:!little.compact && !seasonal.showing
        // The costume canvas is drawn at 2x with a top-left scale. Its
        // displayed boot line is in the same place as the classic sprite.
        transform: Scale {
            origin.x:fox.width/2
            origin.y:fox.height+40
            xScale:little.normalX*seasonal.normalX
            yScale:little.normalY*seasonal.normalY
        }
        sourceComponent:fox.lunar ? lunarRig : winterRig
        Component {
            id: lunarRig
            AuroraLunar { actor:fox; texture:fox.pet.info.outfitSource || "" }
        }
        Component {
            id: winterRig
            AuroraChristmas { actor:fox; texture:fox.pet.info.outfitSource || "" }
        }
    }
    AuroraWag {
        id: brush
        anchors.fill:parent
        atlasUrls:spriteBody.atlasUrls
        phase:visible ? fox.cellPhase : 0
        visible:!fox.dressed && fox.action==="tail" && fox.animate && !little.active
    }
    AuroraSprite {
        id: spriteBody
        objectName:"auroraSprite"; atlasUrls:fox.dressed ? ({}) : fox.pet.info.motion || ({})
        width:parent.width; height:parent.height; y:-fox.rise
        sheet:fox.sheet; cell:fox.frameIndex
        touchLevel:fox.patLevel
        visible: !fox.dressed && !little.compact && !fox.articulated && !(brush.visible && brush.ready)
        joints: fox.bones
        follow: fox.inertia
        dynamics: Qt.vector4d(fox.sitting ? fox.legSwing : 0,fox.gripAngle,
                              fox.yaw*Math.sin(cell*Math.PI/4),fox.yaw*Math.cos(cell*Math.PI/4))
        transform: [
            Rotation {
                origin.x:fox.width/2;origin.y:fox.carrying?30:fox.height-4
                angle:spriteBody.accelerated ? 0 : fox.bones.x*33+fox.gripAngle*57.29578
            },
            Scale {
                origin.x:fox.width/2;origin.y:fox.height-4
                xScale:little.normalX;yScale:little.normalY
            }
        ]
    }
    AuroraStride {
        id: stride
        x:0; y:-44; height:parent.height+44; width:parent.width
        atlas:fox.dressed ? "" : fox.pet.info.motion?.steps || ""
        facing:fox.heading
        subpixel:fox.remainder
        pose:!fox.dressed && fox.articulated ? fox.skeleton : null
        visible:!fox.dressed && fox.usingRig
    }
    LunarPlayer {
        id:seasonal
        anchors.fill:parent
        owner:fox
    }
    AuroraMini {
        id: little
        anchors.fill:parent
        owner:fox
    }
    Loader {
        anchors.fill:parent
        active:fox.animate && fox.action==="pat" && (fox.dressed || fox.patLevel<3) && !little.active
        sourceComponent:AuroraHearts {
            elapsed:fox.actionMs
            side:fox.patSide
        }
    }
    Item {
        id: sparks
        property real t:0
        anchors.fill: parent
        visible:stars.running && fox.animate
        Repeater {
            model: 4
            Text {
                required property int index
                readonly property real u: Math.max(0,Math.min(1,sparks.t*1.42-index*.115))
                x:fox.width/2+(index%2?1:-1)*(51+u*34)-width/2
                y:45+(index%3)*20-u*46
                text:"✦"; color:index%2?"#86fff0":"#ffda95"
                style:Text.Outline; styleColor:"#5a435781"; font.pixelSize:index%2?18:14
                opacity: Math.sin(Math.PI*u); scale:.74+.36*opacity
            }
        }
        NumberAnimation { id:stars; target:sparks; property:"t"; from:0; to:1; duration:940 }
    }
}
