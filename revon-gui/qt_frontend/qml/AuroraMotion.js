// Named atlases and nonuniform exposure times (ms). Never cycle left and
// right-facing gait cells in the same stride. Holds are intentionally longer
// than the closing and reopening drawings of a blink.
.pragma library
function idle(i, ms) { return ["idle", i, ms] }
function view(i, ms) { return ["views", i, ms] }
// A fourth field opts in to skeletal motion between illustrated poses.
// The atlas frame remains the fallback while the rig texture is loading.
function jump(i, ms, motion) { return ["leap", i, ms, motion || ""] }
function pose(i, ms) { return ["poses", i, ms] }
const blink = [idle(1,65),idle(2,105),idle(1,60),idle(3,160)]
const perk = [idle(4,145),idle(5,150),idle(6,180),idle(5,115),idle(4,130),idle(7,260)]
const scripts = {
    blink: blink, ears: perk,
    greet: [view(1,230), idle(3,180),idle(2,250),idle(7,240)].concat(perk),
    pat: [idle(1,85),idle(2,810),idle(1,85),idle(3,160)],
    tail: [idle(0,1960)],
    turn: [view(0,85),view(1,120),view(2,95),view(3,87),view(4,115),view(5,90),view(6,92),view(7,125),view(0,174)],
    jump: [view(1,96),jump(1,1174,"jump"),view(1,109),idle(3,120)],
    sit: [view(1,90),jump(1,460,"takeoff"),jump(2,136),jump(3,138),
          jump(4,288),jump(5,4400),jump(4,154),jump(0,328,"standLeft"),view(7,120),idle(0,140)],
    find: [view(1,112),jump(0,238,"lower"),pose(5,1430),jump(0,238,"stand"),view(1,95),idle(2,144)],
    drowse: [idle(1,325),idle(2,265),view(1,96),jump(0,240,"lower"),pose(7,200)],
    wake: [jump(0,295,"stand"),view(1,92),idle(2,128),idle(1,100),idle(0,180)].concat(perk),
    land: [jump(0,365,"land"),view(1,104),idle(4,124),idle(0,155)],
    alert: [view(7,270),idle(4,170),idle(3,330)]
}
// A reduced-motion reaction is one settled pose. There is no automatic travel.
const still = {
    turn:view(1,1150), jump:jump(2,1150), sit:jump(5,3450), pat:idle(2,1050),
    find:pose(5,1900), tail:idle(6,1150), greet:idle(4,1050),
    land:jump(0,580), walk:view(2,900), run:view(6,900), drowse:pose(7,10)
}
function clip(name, reduced) {
    if (reduced) return still[name] ? [still[name]] : []
    return scripts[name] || []
}
// Double tap: ears relax, hands rise. The third tap picks up the pace,
// then lets each of the illustrated tilted smiles land on its own beat.
function posesOf(sheet, times) {
    return times.map(function(ms,i) { return [sheet,i,ms] })
}
const cuddle = posesOf("pat_soft", [69,116,194,99,89,117,275,199])
    .concat([["pat_soft",6,108],["pat_soft",5,96],["pat_soft",4,98],["pat_soft",0,112]])
const thrilled = posesOf("pat_cheer", [54,70,87,60,66,79,115,72])
    .concat(posesOf("pat_laugh", [85,92,209,90,94,98,228,162]))
    .concat([["pat_cheer",7,88],["pat_cheer",6,91],["pat_cheer",5,88],
             ["pat_cheer",4,91],["pat_cheer",0,111]])
function petting(level, reduced, sheets) {
    if (level>=3 && sheets.pat_cheer && sheets.pat_laugh)
        return reduced ? [["pat_laugh",2,1480]] : thrilled
    if (level>=2 && sheets.pat_soft)
        return reduced ? [["pat_soft",6,1250]] : cuddle
    return clip("pat",reduced)
}
function route(origin, left, right, distance, sign) {
    const room = Math.max(0,right-left)
    if (!room) return left
    const pos = Math.max(left,Math.min(origin,right))
    if (sign>0 && right-pos<Math.min(distance,pos-left)) sign=-1
    else if (sign<0 && pos-left<Math.min(distance,right-pos)) sign=1
    return Math.max(left,Math.min(pos+distance*sign,right))
}
