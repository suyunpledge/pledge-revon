// Every action is a reference to this costume's own sheets. A complete
// grip is pickup -> kick -> fall -> land. No redraw of the face or hair.
.pragma library
.import "LunarFrames.js" as Frames
.import "LunarActions.js" as Actions

const actions=[
    ["blink","呼吸眨眼","blink",5], ["pat","摸摸头","pat",5],
    ["cheek","托腮笑","cheek",4], ["sway","摇摆","sway",6],
    ["joy","新春跳","jump",4], ["kick","空中连踢","kick",3],
    ["fall","直落","fall",4], ["land","落地回弹","land",2],
    ["left","向左走","left",0], ["lift","拎起","pickup",6],
    ["right","向右走","right",4], ["drift","飘落","fall",5]
]
const sheets={hug:"blink",surprise:"pickup",tickle:"sway",wink:"sway",joy:"jump",
              startle:"pickup",huff:"kick",protest:"kick",lift:"pickup",drift:"fall"}
const scripts={
    blink:[330,570,742,833,896,972,1082,1270,1640],
    pat:[134,252,369,482,667,952,1107,1232,1460],
    cheek:[130,236,364,488,694,851,1035,1200,1470],
    sway:[135,258,412,578,697,856,1031,1179,1360],
    jump:[162,315,401,504,656,755,882,1057,1340],
    kick:[112,205,290,396,469,549,647,730,834],
    land:[77,145,247,339,438,551,644,750,873],
    pickup:Actions.clips.drop.ends
}
const representatives={blink:5,pat:5,cheek:4,sway:6,jump:4,kick:3,land:2,pickup:4,fall:4,left:1,right:1}
function sheet(key) {return sheets[key] || key}
function special(key) {return !!scripts[sheet(key)] && key!=="lift" && key!=="pickup"}
function present(key,urls) {
    const wanted=sheet(key)
    return urls?.[wanted] ? wanted : urls?.cheek ? "cheek" : "pickup"
}
function actionList(urls) {
    return actions.filter(a=>urls?.[a[2]])
}
function pose(name,index) {
    const frames=Frames.cells[name]
    if (!frames) return null
    const cell=Math.max(0,Math.min(frames.length-1,index))
    const b=frames[cell]
    return {name:"lunar",sheet:name,cell:cell,box:b,compression:b[8]}
}
function oneOf(clip,ms) {
    const times=scripts[clip]
    for (let i=0;i<times.length-1;i++) if(ms<times[i]) return i
    return times.length-1
}
function duration(clip) {
    const times=scripts[clip]
    return times[times.length-1]
}
function rise(ms,begin,end,amount) {
    const u=Math.min(1,Math.max(0,(ms-begin)/(end-begin)))
    return 4*amount*u*(1-u)
}
function liftFor(clip,ms) {
    if (clip==="jump") return rise(ms,287,797,49)
    if (clip==="kick") return rise(ms,20,duration("kick")-20,38)
    if (clip==="land") return rise(ms,298,611,19)
    return 0
}
function landing(ms,amplitude) {
    const time=Actions.smoothStep((ms-290)/296)
    return 4*time*(1-time)*19*amplitude
}
function at(m) {
    if (m.group===0 || m.group===1) return pose(m.group===0?"left":"right",m.frame)
    if (m.group===2) return pose("pickup",m.frame)
    if (m.group===3) return pose("kick",m.frame)
    if (m.group===4) return pose("fall",m.frame)
    if (m.group===5) return pose("land",m.frame)
    return pose(present(m.key,m.win.info.lunarSheets),m.frame)
}
function preview(key,urls) {
    const name=present(key,urls)
    return pose(name,representatives[name] || 0)
}
function warm(m) {
    if (!m || m.quick || !m.active) return []
    if (m.realGrab || m.key==="lift" || m.dropPreview) {
        if (m.phase==="fall" || m.phase==="land") return ["fall","land"]
        return m.dropPreview ? ["pickup","fall","land"] : ["pickup","kick","fall","land"]
    }
    return []
}

// Height from the registered sole to the eye line in each drawing.
// Ease the knee and collar to the next drawing's contact point without
// interpolating the face, crossing the ground or mixing adjacent cells.
const eyes={
    land:[245,191,130,210,223,224,203,247,247],
    jump:[247,187,237,229,224,236,189,254,255],
    pickup:[240,234,233,239,239,231,224,227,236],
    pat:[230,226,224,221,214,221,235,239,246],
    cheek:[243,242,246,266,264,266,252,257,261]
}
function flex(phase,i,ms,key,fallSeconds) {
    if (phase==="fall") {
        const u=ms/Math.max(1,1000*fallSeconds)
        return -.031*(1-Actions.smoothStep(u/.22)+Actions.smoothStep((u-.77)/.23))
    }
    const clip=phase==="land" ? "land" : phase==="pickup" ? "pickup" : phase==="reaction" ? key : ""
    const heights=eyes[clip]
    if (!heights) return clip==="blink" ? .006*Math.sin(ms*.004) : 0
    const stops=scripts[clip],begin=i ? stops[i-1] : 0
    const u=Math.min(1,Math.max(0,(ms-begin)/(stops[i]-begin)))
    const current=heights[i],prev=i?heights[i-1]:current,next=i<8?heights[i+1]:current
    const lead=((current-prev)*(1-u)*(1-u)+(current-next)*u*u)*.5
    return Math.max(-.086,Math.min(.086,lead/Frames.cells[clip][i][6]))
}

// The last kick is drawn from the opposite side. Anticipate the pivot,
// then let the tail unfurl with the change in air velocity on release.
function plume(phase,ms,clip,fallSeconds) {
    if (phase==="fall") {
        const u=ms/Math.max(1,1000*fallSeconds)
        return 1-Actions.smoothStep(u/.25)+Actions.smoothStep((u-.71)/.29)
    }
    if (phase==="land") return Actions.smoothStep(ms/175)-1
    if (phase==="struggle" || (phase==="reaction" && clip==="kick")) {
        const p=duration("kick"),t=ms%(p*2)
        return Actions.smoothStep(Math.abs((t>p?p*2-t:t)-scripts.kick[7])/96)-1
    }
    return 0
}
