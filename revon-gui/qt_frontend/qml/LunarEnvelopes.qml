import QtQuick
import "LunarActions.js" as Actions

// The notes separate from the cuff. Their clock follows the gesture,
// even when the fox is lifted higher or the pointer has been released.
Item {
    id: notes
    objectName:"lunarEnvelopes"
    required property real elapsed
    property real detachLimit: 1e6
    property real fade: 1
    property real unit: 148/380
    property bool still:false
    property real sourceX:0
    property real sourceY:0
    readonly property real time:still ? 830 : elapsed
    visible:time>=Actions.reveal && detachLimit>=Actions.reveal && fade>0
    opacity:fade
    Repeater {
        model:2
        delegate:Item {
            id: note
            required property int index
            readonly property real born:index ? 719 : Actions.reveal
            readonly property real t:Math.max(0,(notes.time-(index ? born : Actions.release))/(index ? 288 : 370))
            readonly property real u:Math.min(1,t)
            readonly property real bounced:Math.max(0,Math.min(1,(t-1)*3))
            readonly property real settled:Actions.smoothStep((t-.86)/.25)
            readonly property real flip:index ? -1 : 1
            readonly property real emerge:Actions.smoothStep((notes.time-born)/(index ? 54 : 87))
            visible:notes.time>=born && notes.detachLimit>=born
            x:notes.sourceX*(1-u)+notes.unit*(flip*((index ? 47 : 56)*(1-u)+34*Math.sin(Math.PI*u)+68*u))
            y:notes.sourceY*(1-u)+notes.unit*((index ? -165 : -115)*(1-u*u)-15*u*u-42*bounced*(1-bounced)-13*(1-emerge))
            transform: Scale {xScale:notes.unit; yScale:notes.unit*(1-.52*note.settled)*(.43+.57*note.emerge)}
            LunarNote { rotation:note.flip*(-26+103*note.u+11*note.bounced) }
        }
    }
}
