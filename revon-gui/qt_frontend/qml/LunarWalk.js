// One coordinate system for the path on screen and the boot on the floor.
// Four footfalls take the fox to the turnaround. A step stays a step even
// if a small display or a dock limits the distance available.
.pragma library
.import "LunarActions.js" as Actions

const pace=Actions.duration("lantern")/2
const leg=4*pace
const ramp=228
const hold=44
function eased(t) {
    const a=Math.max(0,Math.min(t,leg))
    if (a>leg/2) return 1-eased(leg-a)
    const v=Math.max(0,a-hold)
    return (v<ramp ? v*v/(2*ramp) : v-.5*ramp)/(leg-2*hold-ramp)
}
function progress(loop,ms) {
    const along=eased((loop%2)*2*pace+ms)
    return loop%4<2 ? along : 1-along
}
function turn(time) {
    return Actions.smoothStep((Math.min(time,leg-time)-8)/236)
}

// Foreground boot centres measured in the two independent walk cycles.
// One stance lasts four cells. Lock only the supporting shoe in the
// vertex mesh; the raised one and the painted skirt stay free.
const feet={
    left:[98,132,165,221,100,133,196,221],
    right:[361,308,274,231,364,308,268,231]
}
const wrists={
    left:{x:[110,121,120,116,113,121,118,121],y:[256,278,274,240,251,278,271,243]},
    right:{x:[340,348,327,352,340,337,323,338],y:[250,261,274,236,252,250,254,232]}
}
function contact(frame,ms,stride,height) {
    const b=frame.box,key=frame.sheet
    const cropOrigin=frame.cell%4
    const sx=Math.round(cropOrigin*1774/4)
    const foot=(feet[key][frame.cell]+sx-b[0]-b[4])/b[6]
    const u=(ms%pace)/pace
    const direction=key==="left" ? -1 : 1
    const target=direction*stride*(.5-u)/height
    const correction=Math.max(-.062,Math.min(.062,target-foot))
    return Qt.vector4d(foot,correction,.012*Math.cos(2*Math.PI*u),0)
}
function joints(ms,amount) {
    const k=ms*Math.PI/pace
    return Qt.vector4d(.014*Math.sin(k),-.019*Math.sin(k-.37),.019*Math.cos(2*k-.1),
                       amount*.071*Math.sin(k-.52))
}
function between(v,frame,ms) {
    const u=Actions.inCell("lantern",frame,ms)
    return v[frame]+Actions.soften(v,frame,u)
}
function wrist(which,frame,ms) {
    const p=wrists[which]
    const left=which==="left"
    const factor=148/(left?411:404)
    return Qt.point((between(p.x,frame,ms)-(left?177:268))*factor,
                    (between(p.y,frame,ms)-(left?424:417))*factor)
}
