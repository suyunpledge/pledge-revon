import QtQuick
import "LunarMini.js" as Lunar
import "LunarActions.js" as Actions
import "LunarWalk.js" as Walk

// Festival playback and user gestures share exactly the same atlas poses.
// The lamp and the two envelopes are independent costume props.
Item {
    id:doll
    objectName:walking ? "lunarWalker" : "lunarThrow"
    required property var strip
    readonly property bool walking:strip.actionKey==="lantern"
    readonly property int cell:strip.frame
    readonly property real ms:strip.still ? 350 : strip.elapsed
    readonly property real travel:(strip.loop%2)*2*Walk.pace+ms
    readonly property real turn:!walking || strip.still ? 1 : Walk.turn(travel)
    readonly property int side:strip.still ? -1 : (strip.loop%4<2 ? strip.direction : -strip.direction)
    readonly property string profile:side<0 ? "left" : "right"
    readonly property string front:strip.boards.blink ? "blink" : "pickup"
    readonly property bool facing:walking && turn<.33
    readonly property bool filled:body.ready
    readonly property bool failed:body.failed
    readonly property real span:walking ? strip.distance/4 : 0
    scale:(strip.fitHeight || 148)/148
    LunarSprite {
        id:body
        boards:doll.strip.boards
        pose:doll.facing ? Lunar.pose(doll.front,0) :
             Lunar.pose(doll.walking ? doll.profile : "pickup",doll.cell)
        preload:doll.walking && !doll.strip.still ? ["left","right",doll.front] : []
        y:doll.walking ? 0 : doll.strip.still ? -25 : -Actions.freeLift(doll.ms)
        joints:doll.strip.still ? Qt.vector4d(0,0,0,0) : doll.walking ?
               Walk.joints(doll.ms,doll.turn) :
               Qt.vector4d(.011*Math.sin(doll.ms*.007),-.018*Math.sin(doll.ms*.008),
                            .026*Math.sin(doll.ms*.018),.075*Math.sin(doll.ms*.007))
        tip:doll.strip.still ? 0 : .055*Math.sin(doll.ms*.009-.62)
        contact:!doll.strip.still && doll.walking && !doll.facing && drawing?.sheet===doll.profile ?
                Walk.contact(drawing,doll.ms,doll.span,standing) : Qt.vector4d(0,0,0,0)
        rotation:gpu || doll.strip.still ? 0 : joints.x*35
    }
    Loader {
        active:doll.walking && body.ready
        sourceComponent:LunarRabbit {
            side:doll.side
            heading:doll.turn*doll.side
            facing:doll.facing
            wrist:Walk.wrist(doll.profile,doll.cell,doll.ms)
            elapsed:doll.ms
            reversing:doll.travel<Walk.leg*.5 ? -side : side
            still:doll.strip.still
        }
    }
    Loader {
        active:!doll.walking && body.ready && (doll.strip.still || doll.ms>=Actions.reveal-55)
        sourceComponent:LunarEnvelopes {
            elapsed:doll.ms
            still:doll.strip.still
            fade:still ? 1 : 1-Actions.smoothStep((elapsed-1010)/130)
        }
    }
}
