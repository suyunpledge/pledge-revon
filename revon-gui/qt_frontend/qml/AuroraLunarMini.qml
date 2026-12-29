import QtQuick
import "LunarMini.js" as Lunar
import "LunarWalk.js" as Walk

// The sprite is anchored at the soles, so switching from grasp to kick,
// flight and landing keeps the release position even on fractional DPI.
LunarSprite {
    id:skin
    objectName:"lunarMiniSkin"
    required property var motion
    boards:motion.win.info.lunarSheets || ({})
    pose:Lunar.at(motion)
    preload:Lunar.warm(motion)
    readonly property bool walking:motion.phase==="walk"
    readonly property real stride:Math.abs(motion.toX-motion.fromX)/4
    readonly property real clock:motion.ms%840
    joints:motion.quick ? Qt.vector4d(0,0,0,0) :
           walking ? Walk.joints(clock,1) : motion.angles
    tip:motion.quick || motion.group===4 ? 0 : motion.tip
    contact:walking && drawing && (drawing.sheet==="left" || drawing.sheet==="right") ?
            Walk.contact(drawing,clock,stride,standing) :
            Qt.vector4d(0,0,motion.lunarBend,motion.quick ? 0 :
                Lunar.plume(motion.phase,motion.ms,motion.lunarClip,motion.fallSeconds))
    rotation:gpu || motion.quick ? 0 : joints.x*31
}
