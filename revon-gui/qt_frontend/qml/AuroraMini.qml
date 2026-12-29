import QtQuick
import "AuroraMini.js" as Mini
import "ChristmasMini.js" as Christmas
import "LunarActions.js" as Actions
import "LunarMini.js" as Lunar

// One clock owns the whole pop, whether initiated from a gesture or the demo.
// User input preempts a held loop. No queued timeout can replay a released grab.
Item {
    id: mini
    objectName:"auroraMini"
    required property var owner
    readonly property var win:owner.pet
    readonly property bool available: Mini.available(win.info.mini)
    readonly property bool winter: !!win.info.mini?.pickup
    readonly property bool lunar: !!win.info.mini?.lunar
    readonly property bool seasonal: winter || lunar
    readonly property bool redPackets: lunar && !!win.info.lunarActions?.drop &&
        (realGrab || key==="lift") && !quick
    property bool withPackets:false
    readonly property bool tossing:withPackets && phase==="pickup" && ms<Actions.duration("drop")
    readonly property string lunarClip:lunar ? Lunar.present(key,win.info.lunarSheets) : ""
    readonly property bool lunarReaction:lunar && Lunar.special(key)
    readonly property real lunarBend:lunar && !quick && active ?
        Lunar.flex(phase,frame,ms,lunarClip,fallSeconds) : 0
    readonly property bool hasDrift: lunar || (winter && !!win.info.mini?.fall_alt)
    // D3D builds the mesh pipeline at first draw. Submit one offscreen
    // frame with the initial costume instead of stalling the first pop.
    property int warmFrames: 0
    readonly property bool warming: winter && owner.awake && !quick && warmFrames<2 &&
                                    !active && GraphicsInfo.api===GraphicsInfo.Direct3D11
    FrameAnimation {
        running:mini.warming
        onTriggered:mini.warmFrames++
    }
    property real detachLimit:1e6
    readonly property real shrinkMs:lunar ? 192 : 145
    readonly property real paperTime:Math.max(0,timeAlive-shrinkMs)
    property real pullX: 0
    property real drift: 0
    property real fallSeconds: 0
    property real waitingForPose:0
    property real impact:1
    property real walkRemainder: 0
    readonly property bool dropPreview: seasonal && (key==="fall" || key==="drift")
    readonly property real kneeTravel: winter && phase==="land" ? Christmas.kneeTravel(frame,ms) : 0
    readonly property int reactionTick: winter && phase==="reaction" ? Math.floor(ms/105) : 0
    readonly property var tile: winter && active ?
        Christmas.frame(group,frame,key,reactionTick,drift!==0 && hasDrift) : null
    readonly property bool active:phase!==""
    readonly property bool quick:win.reduced
    readonly property bool canChain: !realGrab && (lunarReaction || !!Mini.beats[key]) && (phase==="shrink" || phase==="reaction")
    readonly property bool compact: active && phase!=="shrink" && (phase!=="restore" || ms<100)
                                   && (!seasonal || !!body.item?.ready)
    property string key:""
    property var fromPose:null
    property string phase:""
    property real ms:0
    property real timeAlive:0
    property int group:2
    property int frame:0
    property real lift:0
    property real lateral:0
    property real tilt:0
    property real squash:0
    property real push:0
    property real peak:0
    property real velocityY:0
    property real fromX:0
    property real toX:0
    property bool released:false
    property bool realGrab:false
    property bool loopSeen:false
    property var bones:Mini.rig()
    property vector4d angles:Qt.vector4d(0,0,0,0)
    property real tip:0
    property real poof:1
    property bool reverse:false
    readonly property real baseScale: {
        if (phase==="shrink") {
            if (lunar) {
                if (ms<65) return 1-.040*Mini.smooth(ms/65)
                return .96-.400*Mini.smooth((ms-65)/(shrinkMs-65))
            }
            if (ms<85) return 1-.072*Mini.smooth(ms/85)
            return .928-.30*Mini.smooth((ms-85)/60)
        }
        if (phase==="restore" && ms>=100) {
            const t=(ms-100)/1000
            if (lunar) return 1-.516*Math.exp(-17*t)*(Math.cos(22*t)+.60*Math.sin(22*t))
            return 1-.34*Math.exp(-15*t)*Math.cos(25*t)
        }
        return 1
    }
    readonly property real normalX: {
        if (lunar && phase==="shrink") return ms<65 ? 1+.05*Mini.smooth(ms/65) :
            1.05-.393*Mini.smooth((ms-65)/(shrinkMs-65))
        if (lunar && phase==="restore" && ms>=100)
            return baseScale+.104*(1-Mini.smooth((ms-100)/109))
        return phase==="shrink" && ms<85 ? 1+.05*Mini.smooth(ms/85) : baseScale
    }
    readonly property real normalY:baseScale
    // The miniature has a shorter leg line. A small hop lets her eyes
    // and shoulder line meet the taller pose without stretching the face.
    readonly property real hop: {
        if (!lunar || quick || !compact) return 0
        if (phase==="restore") return 11*Mini.smooth(ms/100)
        if (key!=="lift" && key!=="pickup") return 0
        return 8*(1-Mini.smooth(paperTime/165))
    }

    function contactRegion(x,y) {
        // Convert back to the miniature's foot-relative space after lift,
        // pop scale, drag tilt and horizontal follow-through.
        const p=anchor.mapFromItem(owner,x,y)
        const offset=group<2 ? (group===0?-1:1)*(lunar?12:20) : 0
        const crouched=lunar && (group===5 || lunarClip==="land") && frame===2
        const top=crouched ? -108 : !lunar && group===5 && (frame===2 || frame===3) ? -88 : -151
        // Taper the cheeks to the chin. A rectangular hit area can cover
        // the top of the tail for one frame as the pop eases past 86%.
        const belowEar=p.y-top
        const cheek=51-17*Mini.smooth((belowEar-62)/23)
        if (Math.abs(p.x-offset)<=cheek && belowEar>=0 && belowEar<=85) return "pat"
        // The tail fans out past the hips and rises beside the hair.
        return Math.abs(p.x)>32 && (p.y>top+85 || y>=height*.50) ? "tail" : "turn"
    }
    function cancel() {
        still.stop()
        phase=""
        fromPose=null
        key=""
        ms=0; timeAlive=0
        lift=0; lateral=0; tilt=0; squash=0
        push=0; peak=0; velocityY=0
        pullX=0; drift=0; fallSeconds=0; walkRemainder=0; waitingForPose=0
        released=false; realGrab=false; loopSeen=false
        detachLimit=1e6; impact=1; withPackets=false
        poof=1; reverse=false
        angles=Qt.vector4d(0,0,0,0);tip=0
    }
    function retarget(name) {
        if (!canChain || !(Mini.beats[name] || (lunar && Lunar.special(name)))) return false
        key=name
        if (phase==="reaction") {
            ms=0
            frame=lunar ? 0 : Mini.reactionIndex(key,0)
            lift=0
            bones[2].velocity+=3
        }
        return true
    }
    function start(name, grab, pose) {
        const dropAction=seasonal && (name==="fall" || (name==="drift" && hasDrift))
        if (!available || !(Mini.has(name) || dropAction || (lunar && Lunar.special(name))) || !owner.awake) return false
        cancel()
        key=name
        realGrab=!!grab
        bones=Mini.rig()
        // Select the first drawing before the pop to give Qt a full beat
        // to prepare the texture. Clear any index from the previous action.
        frame=0
        if (name==="left" || name==="right") group=name==="left" ? 0 : 1
        else if (lunarReaction) group=6
        else if (Mini.beats[name]) {
            group=6
            frame=Mini.reactionIndex(name,0)
        }
        else group=2
        if (name==="drift") drift=1
        if (quick) {
            phase="still"
            if (lunarReaction) {group=6;frame=Lunar.representatives[lunarClip] || 0}
            else if (Mini.beats[name]) {group=6;frame=Mini.beats[name][1][0]}
            else if (name==="left" || name==="right") {group=name==="left"?0:1;frame=1}
            else if (dropAction) {group=4;frame=4}
            else {group=2;frame=5}
            if (!realGrab) still.restart()
            return true
        }
        fromPose=pose||null
        phase="shrink"
        return true
    }
    function change(next, extra) {
        phase=next
        fromPose=null
        ms=Math.max(0,extra||0)
        if (next==="pickup") {
            group=2;frame=0
        } else if (next==="struggle") {
            group=3;frame=0;loopSeen=true
        } else if (next==="fall") {
            group=4;frame=0
            peak=Math.max(lunar ? 0 : 5,lift)
            velocityY=Mini.clamp(velocityY,-30,30)
            // Positive root of peak + v*t - 176*t². All nine airborne
            // drawings follow the actual time to contact, even for a low drop.
            const speed=Math.sqrt(velocityY*velocityY+704*peak)
            fallSeconds=(velocityY+speed)/352
            if (lunar) {
                // A just-touched boot must not jump upwards on release.
                // Ease shallow drops over nine ticks without inventing height.
                fallSeconds=Math.max(.31,fallSeconds)
                velocityY=Math.max(-peak/fallSeconds,velocityY)
                impact=Mini.clamp(speed/252,.12,1)
            }
        } else if (next==="land") {
            group=5;frame=0;lift=0
            bones[2].velocity=3.5*impact
            bones[3].velocity=-2*impact
        } else if (next==="reaction") {
            group=6;frame=lunar ? 0 : Mini.reactionIndex(key,ms)
        } else if (next==="walk") {
            group=key==="left"?0:1;frame=0
            const a=win.area()
            fromX=win.x
            toX=Mini.clamp(fromX+(group===0?-1:1)*212,a.left,a.right-win.width)
        }
    }
    function drop() {
        if (!active || !realGrab) return
        released=true
        detachLimit=phase==="pickup" ? ms : phase==="shrink" ? 0 : 1e6
        if (hasDrift && Math.abs(pullX)>=18) drift=Math.sign(pullX)
        if (quick) { cancel();return }
        if (phase==="shrink") return
        if (phase==="pickup" || phase==="struggle") {
            // Arm frame 0 immediately, even if release arrives between two
            // render ticks; integrate from the first air frame on the next tick.
            change("fall")
        }
    }
    function tug(dx,dy,dt) {
        if (!active || !realGrab || quick || released) return
        pullX+=dx
        const step=Math.max(.010,Math.min(.1,dt))
        push=Mini.clamp(push*.30+dx/step*.00045,-.42,.42)
        velocityY=Mini.clamp(velocityY*.25-dy/step*.03,-30,30)
    }
    function finish() {
        walkRemainder=0
        change("restore")
        reverse=true
        lift=0
        poof=0
    }
    function tick(seconds) {
        if (!active || quick) return
        // Clamp a long resume gap. A window hidden for seconds must not warp
        // across monitors or integrate a very large impulse on the next frame.
        if (lunar && phase!=="shrink" && phase!=="restore" && !body.item?.current) {
            // Do not spend the next sheet's first beat on PNG decoding.
            waitingForPose+=Math.min(.05,Math.max(0,seconds))
            if (waitingForPose>.8 || body.item?.failed) cancel()
            return
        }
        waitingForPose=0
        // A shallow release can be shorter than nine slow display ticks.
        // Limit the integration step so even an intervening drag event
        // cannot consume the initial pose or advance over a drawing.
        const maxStep=lunar && phase==="fall" ? Math.min(.05,fallSeconds/10) : .05
        const dt=Math.min(maxStep, Math.max(0,seconds))
        const diff=dt*1000
        ms+=diff
        timeAlive+=diff
        poof=Math.min(1,poof+dt/.46)
        if (phase==="shrink") {
            poof=ms<65?1:(ms-65)/460
            if (ms<shrinkMs) return
            // Avoid a blank hand-off on cold startup or slow storage.
            if (seasonal && !body.item?.ready) {
                if (ms>900) cancel()
                return
            }
            withPackets=redPackets && !released
            const extra=Math.min(50,ms-shrinkMs)
            if (lunar) timeAlive=shrinkMs+extra
            if (key==="left" || key==="right") change("walk",extra)
            else if (key==="lift" || key==="pickup" || dropPreview) change("pickup",extra)
            else change("reaction",extra)
            bones[2].velocity=5
            bones[3].velocity=-2
        }
        const t=ms/1000
        const sine=Math.sin
        const pi=Math.PI
        let waist=0, head=0, ear=0, tail=0
        let squashValue=0
        if (phase==="pickup") {
            const span=lunar && withPackets ? 1340 : 810
            if (lunar) {
                frame=Actions.indexAt("drop",ms*(withPackets ? 1 : Actions.duration("drop")/span))
                // When the feet leave the floor keep moving through the
                // grip. The two notes have independent, floor-relative paths.
                lift=withPackets ? Actions.packetLift(ms)+62*Mini.smooth((ms-815)/525) :
                                   91*Mini.smooth((ms-260)/510)
            } else {
                frame=Mini.cell(2,Math.min(809,ms))
                lift=91*Mini.smooth((ms-170)/590)
            }
            waist=-.025*sine(t*9)
            head=.04*sine(t*7)
            if (released || (dropPreview && ms>=span)) change("fall")
            else if (ms>=span) change("struggle",ms-span)
        } else if (phase==="struggle") {
            // On a long hold retract the extended foot before kicking again.
            const period=lunar ? Lunar.duration("kick") : 810
            const half=Math.floor(ms/period)
            const within=ms%period
            frame=lunar ? Lunar.oneOf("kick",half%2 ? period-within : within) : Mini.cell(3,ms)
            const k=ms/period*2*pi
            lift=91+3*sine(k*2)
            waist=.064*sine(k)
            head=.057*sine(k-1.2)
            ear=.06*sine(k*2)
            tail=.095*sine(k-.7)
            if (released || (!realGrab && ms>=period*2)) change("fall")
        } else if (phase==="fall") {
            const u=Math.min(1,t/fallSeconds)
            frame=seasonal ? Math.min(8,Math.floor(u*9)) : Math.min(8,Math.floor(ms/80))
            lift=lunar ? (1-u)*(peak+(peak+velocityY*fallSeconds)*u) :
                           peak+velocityY*t-176*t*t
            const breeze=drift*Math.pow(sine(Math.PI*u),2)
            waist=.04*sine(7*t)+.043*breeze
            head=-.05-.045*breeze
            ear=.04*breeze
            tail=-.07+.11*breeze
            if (lunar ? u>=1 : lift<=0) change("land",lunar ? ms-fallSeconds*1000 : 0)
        } else if (phase==="land") {
            if (lunar) {
                frame=Lunar.oneOf("land",ms)
                lift=Lunar.landing(ms,impact)
                squashValue=impact*(-.034*Math.exp(-Math.pow((ms-120)/66,2))+
                                     .018*Math.sin(pi*Mini.smooth((ms-250)/262)))
                waist=.015*sine(12*t);head=-.016*sine(13*t)
                if (ms>=Lunar.duration("land")) finish()
            } else {
                frame=Mini.cell(5,Math.min(809,ms))
                const u=Mini.clamp((ms-240)/346,0,1)
                lift=4*u*(1-u)*22
                squashValue=-.070*Math.exp(-Math.pow((ms-183)/54,2))+.035*sine(2*pi*u)
                waist=.035*sine(12*t);head=-.04*sine(13*t)
                if (ms>=810) finish()
            }
        } else if (phase==="walk") {
            frame=lunar ? Math.floor(ms/105)%8 : winter ? Christmas.walkingFrame(group,ms) : Mini.cell(group,ms)
            const span=lunar ? 1680 : 1600
            const u=Math.min(1,ms/span)
            const k=ms*pi/200
            const x=fromX+(toX-fromX)*u
            win.x=Math.round(x)
            walkRemainder=seasonal ? x-win.x : 0
            lift=lunar || (winter && body.item?.gpu) ? 0 : (winter ? 1 : 2.8)*(1-Math.cos(k))
            waist=.026*sine(k);head=-.036*sine(k-.4)
            tail=.10*sine(k*.5)
            if (ms>=span) {owner.roamOrigin=win.x;finish()}
        } else if (lunar && phase==="reaction") {
            const clip=lunarClip
            const next=Lunar.oneOf(clip,ms)
            if (next!==frame && (clip==="pat" || clip==="jump")) bones[2].velocity+=.75
            frame=next
            lift=Lunar.liftFor(clip,ms)
            const wave=Math.sin(t*2*pi*1000/Lunar.duration(clip))
            const bounce=clip==="jump" || clip==="kick" || clip==="land"
            waist=clip==="sway" ? .038*wave : -.009*wave
            head=.023*wave
            if (key==="hug") {
                const dip=Math.sin(Math.PI*ms/Lunar.duration(clip))
                waist=.017*wave
                head=.073*wave
                squashValue=-.096*dip*dip
            }
            ear=.036*sine(t*8)
            tail=(key==="tickle" ? .164 : .081)*sine(t*5.5)
            squashValue+=bounce ? .012*sine(t*13) : .008*wave
            if (ms>=Lunar.duration(clip)) finish()
        } else if (phase==="reaction") {
            const script=Mini.beats[key]
            const prev=frame
            frame=Mini.reactionIndex(key,ms)
            if (frame!==prev) bones[2].velocity+=frame===6?4.5:2
            const amp=Math.min(1,ms/155)
            switch (frame) {
            case 0: head=-.08*sine(5*t); ear=.08*sine(15*t);tail=.12*sine(8*t);break
            case 1: waist=.045*sine(6*t);head=.087*sine(6*t-.5);ear=.084*sine(17*t)
                    squashValue=-.048*Math.pow(sine(6*t),2);tail=.16*sine(7*t);break
            case 2: waist=.045;head=.12;ear=.065*sine(18*t);tail=.125*sine(9*t);break
            case 3: lift=20*Math.pow(Math.max(0,sine((t-.18)*13)),2)
                    head=.09*sine(13*t);waist=.05*sine(10*t);ear=.06*sine(20*t);break
            case 4: head=-.05;ear=.11*sine(25*t);lift=amp*Math.max(0,10*sine(9*t));break
            case 5: waist=-.037;head=-.11*amp;tail=.12*sine(8*t);break
            case 6: waist=.066*sine(33*t);head=.038*sine(35*t);ear=.12*sine(25*t)
                    lift=5*Math.abs(sine(t*16));tail=.17*sine(17*t);break
            case 7: waist=.022*sine(15*t);head=-.079+.038*sine(12*t)
                    tail=.04*sine(5*t);squashValue=-.032*Math.pow(sine(8*t),2);break
            }
            if (ms>=script[script.length-1][1]) finish()
        } else if (phase==="restore" && ms>=405) {cancel();return}
        push*=Math.exp(-8*dt)
        if (phase!=="fall") velocityY*=Math.exp(-7*dt)
        const swinging=phase==="pickup" || phase==="struggle" || phase==="fall"
        const target=swinging ? (push+.052*sine(timeAlive*.009))*
                    (lunar && phase==="fall" ? 1-Mini.smooth(ms/(1000*fallSeconds)) : 1) : 0
        Mini.advance(bones,waist-target*.23,head,tail+target*.52,ear,dt)
        tilt+=(target-tilt)*(1-Math.exp(-13*dt))
        // The arc is local to the drawing. Never move the saved drop point.
        const sail=phase==="fall" && drift!==0 ?
                   15*impact*drift*Math.pow(sine(Math.PI*ms/(fallSeconds*1000)),2) : 0
        lateral+=((sail-tilt*52)-lateral)*(1-Math.exp(-16*dt))
        squash=squashValue
        angles=Qt.vector4d(bones[0].angle,bones[1].angle,bones[2].angle,bones[3].angle)
        tip=bones[4].angle
    }

    readonly property real popScale: {
        if (quick) return 1
        if (phase==="restore") return 1-(lunar ? .07 : .21)*Mini.smooth(ms/100)
        const t=Math.max(0,(timeAlive-shrinkMs)/1000)
        const spring=lunar && (key==="lift" || key==="pickup") ? .118 : .205
        return 1-spring*Math.exp(-14*t)*Math.cos(30*t)
    }
    FrameAnimation {
        objectName:"miniClock"
        running:mini.active && !mini.quick && mini.owner.awake
        onTriggered:mini.tick(frameTime)
    }
    Timer {id:still;interval:1080;onTriggered:mini.cancel()}
    onLunarChanged: if (active) cancel()
    onWinterChanged: if (active) cancel()
    onAvailableChanged: if (!available && active) cancel()
    onQuickChanged: if (active) cancel()
    Item {
        id:anchor
        x:mini.warming ? -mini.width : mini.width*.5+mini.lateral+mini.walkRemainder
        y:mini.height-4-mini.lift-mini.hop
        visible:mini.compact || mini.warming
        transform:[
            Scale {
                xScale:mini.popScale*(1-mini.squash*.72)
                yScale:mini.popScale*(1+mini.squash)*(body.item?.gpu ? 1 : 1-mini.kneeTravel*.7)
            },
            Rotation { origin.y: -98; angle:mini.tilt*57.29578 }
        ]
        Loader {
            id:body
            objectName:"miniSkinLoader"
            active:mini.available && mini.owner.awake && (!mini.seasonal || mini.active || mini.warming)
            sourceComponent:mini.lunar ? lunarBody : standardBody
        }
        Component {
            id:lunarBody
            AuroraLunarMini {
                motion:mini
            }
        }
        Component {
            id:standardBody
            AuroraMiniSprite {
                objectName:"miniSkin"
                textures:mini.win.info.mini || ({})
                holiday:mini.tile
                realGrab:mini.realGrab
                contact:mini.winter && mini.phase==="walk" && mini.group<2 && mini.frame<8 ?
                    Christmas.footPlant(mini.group,mini.frame,mini.ms,Math.abs(mini.toX-mini.fromX)) :
                    Qt.vector4d(0,0,mini.kneeTravel,0)
                nextSheet: {
                    if (!mini.winter || !mini.active) return ""
                    if (mini.phase==="fall") return "land"
                    if (mini.phase==="struggle" || mini.dropPreview)
                        return mini.hasDrift && (mini.drift!==0 || Math.abs(mini.pullX)>=18) ? "fall_alt" : "fall"
                    if (mini.group===2) return "struggle"
                    if (mini.group===6 && mini.tile && mini.tile.name==="pickup")
                        return mini.key==="huff" || mini.key==="tickle" ? "struggle" : "land"
                    return ""
                }
                group:mini.group;cell:mini.frame
                joint:mini.angles;tipAngle:mini.tip
                rotation:gpu?0:mini.angles.x*38
            }
        }
    }
    Loader {
        // The normal-size gift and the chibi catch are separate actions.
        active:mini.lunar && mini.key==="surprise" && mini.compact
        x:mini.width*.5+mini.lateral
        y:mini.height-4-mini.lift
        sourceComponent:Item {
            readonly property real arrived:mini.quick ? 1 : Mini.smooth(mini.ms/370)
            transform: [
                Translate {x:28*(1-arrived);y:-63-55*(1-arrived)},
                Scale {xScale:mini.popScale;yScale:mini.popScale}
            ]
            LunarNote {
                rotation:-22*(1-parent.arrived)
                scale:.47
            }
        }
    }
    Loader {
        active:mini.withPackets && mini.active && mini.detachLimit>=Actions.reveal && mini.paperTime>=Actions.reveal-55 &&
               mini.phase!=="restore" && (mini.phase!=="land" || mini.ms<305)
        x:mini.width*.5
        y:mini.height-4
        sourceComponent:LunarEnvelopes {
            elapsed:mini.paperTime
            detachLimit:mini.detachLimit
            fade:mini.phase==="land" ? 1-Mini.smooth((mini.ms-50)/245) : 1
            sourceX:mini.lateral
        }
    }
    Loader {
        active:mini.seasonal && !mini.quick && (mini.phase==="shrink" || mini.phase==="reaction") &&
               (mini.key==="pat" || (mini.winter && mini.key==="hug") || (mini.lunar && mini.key==="cheek"))
        visible:mini.phase==="reaction"
        x:mini.width/2-82; y:mini.height-160-mini.lift
        width:164; height:150
        sourceComponent:AuroraHearts {
            elapsed:mini.ms-100
            side:1
        }
    }
    Loader {
        anchors.fill:parent
        readonly property bool spray:mini.seasonal && mini.phase==="land" && mini.ms>=75 && mini.ms<460
        active:mini.active && !mini.quick && (mini.poof<1 || spray)
        sourceComponent:mini.lunar ? petals : mini.winter ? snow : regular
        Component {
            id:petals
            LunarBloom {
                ground:mini.phase==="land"
                progress:ground ? (mini.ms-75)/385 : mini.poof
                returning:mini.reverse
            }
        }
        Component {
            id:regular
            AuroraPuff { progress:mini.poof; returning:mini.reverse }
        }
        Component {
            id:snow
            ChristmasBurst {
                ground:mini.phase==="land"
                progress:ground ? (mini.ms-75)/385 : mini.poof
                returning:mini.reverse
            }
        }
    }
}
