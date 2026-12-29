// Both boards are immutable. Coordinates are measured in source pixels.
// Keep the printed frame labels out of the texture regions. Anchor the chest
// over a common contact line instead of centring the moving tail's silhouette.
.pragma library
const groups = ["left", "right", "pickup", "struggle", "fall", "land"]
const frameMs = [100, 100, 90, 90, 80, 90]
const reactions = [
    ["surprise","惊喜"], ["pat","摸头"], ["wink","眨眼"], ["joy","欢呼"],
    ["startle","吓一跳"], ["huff","抱臂"], ["protest","炸毛"], ["hug","抱尾"]
]
const reactionRect = [
    [  9,   4,392,506,231,499], [395,   6,770,506,601,499],
    [780,   5,1151,506,989,499], [1156, 8,1535,506,1359,499],
    [ 11, 511,382,1015,230,1004], [390,512,737,1017,593,1004],
    [738, 511,1148,1018,967,1004], [1155,512,1533,1017,1356,1004]
]
// Frame index and exclusive end time. A held drawing can still move on
// its skeleton. Each beat has an accent, a readable hold and a settle.
const beats = {
    surprise: [[4,155],[0,1050],[2,1400]],
    pat:      [[0,145],[1,1200],[2,1570]],
    wink:     [[0,165],[2,1080],[0,1370]],
    joy:      [[2,195],[3,1150],[1,1540]],
    startle:  [[0,120],[4,930],[7,1450]],
    huff:     [[4,165],[5,1240],[2,1560]],
    protest:  [[5,210],[6,1170],[5,1620]],
    hug:      [[4,220],[7,1300],[1,1790]],
    tickle:   [[4,120],[5,470],[6,880],[7,1430],[1,1850]]
}
const keys = Object.keys(beats).concat(["left","right","lift","pickup"])
function available(sheets) {
    return !!sheets && (!!sheets.lunar || !!sheets.pickup || (!!sheets.overview && !!sheets.reactions))
}
function has(key) { return keys.indexOf(key)!==-1 }
function reactionIndex(key,ms) {
    const seq=beats[key]
    for(let i=0;i<seq.length;i++) if(ms<seq[i][1]) return seq[i][0]
    return seq[seq.length-1][0]
}
function count(group) {return group<2 ? 8 : 9}
function duration(group) {return count(group)*frameMs[group]}
function cell(group,ms) {return Math.max(0,Math.floor(ms/frameMs[group]))%count(group)}
function rect(group, n) {
    if (group===6) {
        const r=reactionRect[n]
        return [r[0],r[1],r[2]-r[0],r[3]-r[1],r[4]-r[0],r[5]-r[1],490,-1]
    }
    if (group<2) {
        const x=1100*group+[18,284,550,816][n%4]
        const y=n<4?83:373
        const root=group===0 ? [111,108,109,108,109,106,106,106] : [143,136,136,137,137,134,134,136]
        return [x+9,y+27,235,247,root[n]-9,(group?260:267)-27,group?224:234,group?-1:1]
    }
    const x=1100*(group%2)+[25,375,725][n%3]
    const y=(group>=4?[2122,2505,2888]:[811,1194,1577])[Math.floor(n/3)]
    const root = group===2 ? [179,179,173,178,176,170,169,169,169] :
                 group===3 ? [173,175,173,169,171,173,177,171,169] :
                 group===4 ? [188,186,184,181,181,180,180,180,180] :
                              [174,174,174,174,174,174,174,174,174]
    const base=group===2?338:group===3?345:group===4?[334,335,339,341,344,344,346,352,356][n]:
               [334,358,360,341,317,341,344,344,344][n]
    return [x+10,y+36,318,329,root[n]-10,base-36,300,group===3&&n>6?1:-1]
}
function clamp(value,lo,hi){ return Math.max(lo,Math.min(hi,value)) }
function mix(a,b,v){ return a+(b-a)*v }
function smooth(t) {
    t=clamp(t,0,1)
    return t*t*(3-2*t)
}
// Damped joint rotation in radians. Motion is integrated in fixed, short
// substeps, independent of the display's refresh rate.
function bone(){ return {angle:0, velocity:0} }
function follow(j,target,omega,damping,dt) {
    j.velocity+=(omega*omega*(target-j.angle)-2*damping*omega*j.velocity)*dt
    j.angle+=dt*j.velocity
}
function rig(){ return [bone(),bone(),bone(),bone(),bone()] }
function advance(j,drive,head,air,shake,dt) {
    const steps = Math.max(1,Math.ceil(dt*120))
    const h=dt/steps
    for (let i=0;i<steps;i++) {
        follow(j[0],drive,23,.80,h)
        follow(j[1],head-j[0].velocity*.022,20,.68,h)
        follow(j[2],-j[1].velocity*.042+shake,32,.38,h)
        follow(j[3],air-(j[0].velocity+j[1].velocity)*.065,14,.48,h)
        follow(j[4],j[3].angle-j[3].velocity*.046,15,.44,h)
    }
}
