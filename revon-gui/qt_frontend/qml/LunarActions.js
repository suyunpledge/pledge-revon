// Frame starts in milliseconds, transcribed from Revon-Lunar-Actions.
// A final boundary is included so the last drawing gets its full hold.
// Baselines refer to the visible floor of each row, not the crop boundary.
.pragma library
const clips = {
    bow: {
        title:"拱手拜年", ends:[180,280,390,520,820,950,1050,1230],
        roots:[220,221,220,220,219,220,219,220], floor:[445,445], sourceHeight:435,
        heads:[67,67,67,87,104,78,69,67], preview:3, matte:1, height:226
    },
    gift: {
        title:"藏尾红包", ends:[170,290,430,600,730,860,980,1380],
        roots:[235,235,234,221,231,229,228,228], floor:[452,452], sourceHeight:448,
        heads:[67,89,89,71,65,65,65,68], preview:7, matte:0, height:226
    },
    lantern: {
        title:"提灯散步", ends:[105,210,315,420,525,630,735,840],
        preview:3, height:148, sourceHeight:411
    },
    startle: {
        title:"鞭炮惊跳", ends:[190,280,350,460,580,710,930,1290],
        roots:[225,225,223,218,230,227,229,228], floor:[452,446], sourceHeight:442,
        heads:[77,77,101,76,114,215,204,74], preview:3, matte:3, height:226
    },
    gold: {
        title:"抱元宝入睡", ends:[350,650,1070,1370,1710,2060,2560,3410],
        roots:[215,215,215,215,215,215,215,215], floor:[445,445], sourceHeight:440,
        heads:[110,112,113,114,116,130,138,158], preview:7, matte:0, height:169
    },
    drop: {
        title:"拎起掉红包", ends:[126,253,379,470,592,714,841,978,1140],
        heads:[153,159,161,156,156,132,146,147,134], preview:6, height:148, sourceHeight:380
    }
}
const keys=Object.keys(clips)
function available(boards) {
    return keys.filter(name => !!boards?.[name])
}
function duration(name) {
    const stops=clips[name].ends
    return stops[stops.length-1]
}
function indexAt(name,ms) {
    const stops=clips[name].ends
    for (let i=0;i<stops.length-1;i++) if (ms<stops[i]) return i
    return stops.length-1
}
function rectangle(name,index) {
    // The startle board is one pixel narrower. The artist left a gutter
    // at the vertical joins. Keep it off the screen at fractional DPRs.
    const pitch=(name==="startle" ? 1705 : 1706)/4
    const x=Math.floor(index%4*pitch), y=index<4 ? 0 : 461
    return Qt.rect(x+6,y+1,414,457)
}
function frame(name,index) {
    const spec=clips[name], pick=rectangle(name,index)
    return {rect:pick, cx:spec.roots[index]-6, sole:spec.floor[index<4?0:1]-1,
            ratio:spec.height/spec.sourceHeight}
}
function title(name) {
    return clips[name]?.title || ""
}
function head(name,index) {
    const spec=clips[name]
    const ratio=spec.height/spec.sourceHeight
    if (name==="lantern") return [-10,95,46]
    if (name==="drop") return [0,dropEyeHeight[index]*ratio,48]
    const high=(spec.floor[index<4?0:1]-spec.heads[index])*ratio
    let dx=0
    if (name==="gold") dx=38*ratio
    if (name==="gift" && (index===1 || index===2)) dx=-44*ratio
    if (name==="startle") dx=[0,10,14,38,16,24,30,4][index]*ratio
    return [dx,high,spec.height<170 && name!=="gold" ? 51 : 34]
}

function smoothStep(x) {
    const u=Math.max(0,Math.min(1,x))
    return u*u*(3-2*u)
}
function soften(values,frame,u) {
    const here=values[frame]
    const left=values[(frame+7)%8], right=values[(frame+1)%8]
    return ((left-here)*(1-u)*(1-u)+(right-here)*u*u)*.5
}
function motion(name,i,ms) {
    const a=clips[name]
    const from=i===0 ? 0 : a.ends[i-1]
    const u=Math.max(0,Math.min(1,(ms-from)/(a.ends[i]-from)))
    const scale=a.height/a.sourceHeight
    const t=ms/1000
    const breath=Math.sin(t*5.1)
    const bend=name==="bow" || name==="gift" || name==="gold" ?
                   soften(a.heads,i,u)*scale : 0
    const fade=smoothStep(ms/180)*smoothStep((duration(name)-ms)/210)
    return Qt.vector4d(fade*(bend-1.3*breath),fade*breath,
                      fade*2.7*Math.sin(t*6.4),fade*2.3*Math.sin(t*5.4-.75))
}
const dropSoles=[393,393,394,395,395,363,370,374,370]
const dropEyeHeight=dropSoles.map((foot,i)=>foot-clips.drop.heads[i])
const reveal=clips.drop.ends[3]
const release=clips.drop.ends[4]
function packetLift(ms) {
    return 29*smoothStep((ms-421)/429) + 4*Math.pow(Math.sin(Math.PI*smoothStep((ms-618)/375)),2)
}
// The tap preview is released automatically. An actual grab always waits
// for the pointer release and runs the separate nine-pose flight.
function freeLift(ms) {
    const u=smoothStep((ms-842)/174)
    const q=smoothStep((ms-1016)/124)
    // The final pickup pose has dangling boots 15 source pixels below
    // its airborne registration point. Lower only until both soles land.
    return packetLift(ms)*(1-u*u)+(15*148/380)*u*u+3*4*q*(1-q)
}
function inCell(key,i,ms) {
    const b=clips[key].ends, start=i ? b[i-1] : 0
    return Math.max(0,Math.min(1,(ms-start)/(b[i]-start)))
}
