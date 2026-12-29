// Christmas 01. All coordinates are measured on the original transparent
// sheets. Registration follows the collar and the boot line, not the hair.
.pragma library

const layouts = {
    left: { height:424, side:1,
            x:[198,200,202,206,203,201,205,205], y:[434,433,435,435,433,434,434,433] },
    right:{ height:406, side:-1,
            x:[264,263,262,261,262,263,263,264], y:[421,421,422,423,425,423,425,426] },
    pickup:{ height:396, side:-1,
             x:[216,216,217,216,215,216,216,216,216], y:[402,402,402,403,401,394,399,399,399] },
    struggle:{ height:401, side:-1,
               x:[216,216,216,216,216,216,217,216,216], y:[408,408,410,408,408,408,411,411,411] },
    fall:{ height:402, side:-1,
           x:[238,235,234,233,229,232,234,233,236], y:[395,397,402,409,412,413,414,415,415] },
    fall_alt:{ height:380, side:-1,
               x:[236,232,232,234,230,234,232,232,235], y:[395,398,400,401,403,405,405,405,405] },
    land:{ height:394, side:-1,
           x:[229,218,212,218,222,220,226,225,224], y:[381,415,415,390,358,390,397,397,397],
           compression:[.96,.87,.66,.78,.84,.91,.97,.99,1] }
}

function cells(name) {
    const spec=layouts[name]
    const walk=spec.x.length===8
    const columns=walk ? 4 : 3
    const w=walk ? 1774 : 1254
    const h=walk ? 887 : 1254
    const rows=walk ? 2 : 3
    return spec.x.map(function(cx,i) {
        const x=Math.floor((i%columns)*w/columns)
        const y=Math.floor(Math.floor(i/columns)*h/rows)
        const side=name==="struggle" && i>=7 ? 1 : spec.side
        const box=[x,y,Math.floor(w/columns),Math.floor(h/rows),cx,spec.y[i],spec.height,side]
        return {name:name,cell:i,box:box,compression:spec.compression ? spec.compression[i] : 1}
    })
}
const tiles = {
    left:cells("left"), right:cells("right"), pickup:cells("pickup"),
    struggle:cells("struggle"), fall:cells("fall"), land:cells("land"), fall_alt:cells("fall_alt")
}
const groups = ["left","right","pickup","struggle","fall","land"]
const actions = [
    ["surprise","惊讶","pickup",1], ["pat","摸头","land",7],
    ["joy","欢呼","land",5], ["huff","生气","struggle",0],
    ["protest","蹬腿","struggle",3], ["tickle","碰尾巴","struggle",8],
    ["fall","直落","fall",3], ["drift","飘落","fall_alt",6]
]

function preview(item,hasAlternate) {
    const name=item[2]==="fall_alt" && !hasAlternate ? "fall" : item[2]
    return tiles[name][item[3]]
}

// The action clock supplies the same gesture beats as the regular outfit.
// Reach for frames in this costume only, including the expressive holds.
function reaction(key,beat,tick) {
    const look=tiles.pickup, smile=tiles.land, kick=tiles.struggle
    switch (key) {
    case "pat": return beat===0 ? look[0] : beat===1 ? smile[7] : smile[8]
    case "wink": return beat===2 ? smile[6] : smile[8]
    case "joy": return beat===3 ? smile[5+tick%3] : beat===1 ? smile[7] : smile[8]
    case "surprise": return beat===4 ? look[2] : beat===0 ? look[1] : look[0]
    case "startle": return beat===4 ? look[3] : beat===7 ? look[2] : smile[6]
    case "huff": return beat===5 ? kick[0] : beat===0 ? look[3] : look[0]
    case "protest": return beat===6 ? kick[tick%9] : beat===5 ? kick[0] : look[0]
    case "hug": return beat===7 ? smile[7] : beat===1 ? smile[6] : look[0]
    case "tickle":
        if (beat===6) return kick[6+tick%3]
        if (beat===5) return kick[1]
        return beat===4 ? look[1] : beat===7 ? kick[5] : smile[7]
    }
    return look[0]
}

function frame(group,index,key,tick,alternate) {
    if (group===6) return reaction(key,index,tick)
    const sheet=group===4 && alternate ? "fall_alt" : groups[group]
    return tiles[sheet][index] || tiles[sheet][0]
}


// The contact keys are unevenly spaced on these two drawings. Register
// the centre of the load-bearing sole, in units of the displayed height.
// Each 800 ms loop advances 106 logical pixels over two steps.
const stride = [
    { ends:[91,157,231,362,490,617,719,800], foot:[19.3,9.1,5.2,-12.1,24.3,5.6,-9.2,-21.1], first:27 },
    { ends:[88,151,239,355,471,605,726,800], foot:[26.4,12,6.5,-13.2,27.6,11.4,-7.3,-25.7], first:28 }
]
function walkingFrame(group, ms) {
    const t=ms%800
    const stops=stride[group].ends
    let i=0
    while (i<7 && t>=stops[i]) i++
    return i
}
function footPlant(group, frame, ms, span) {
    const step=stride[group]
    const side=group===0 ? -1 : 1
    const pivot=step.foot[frame]
    const contact=step.first+(frame>=4?53:0)
    const reach=Math.min(1,span/212)
    const elapsed=ms%800
    const travel=106*elapsed/800
    const dx=(contact-travel-pivot)*side*reach
    const up=1-Math.cos(Math.PI*elapsed/200)
    return Qt.vector4d(side*pivot/148,dx/148,-.0095*up,0)
}

// Interpolate the change in knee height between each pair of key drawings.
// Neighbouring parabolas match in both position and slope at the boundary.
const heights = [377,341,260,309,329,359,382,390,394]
function kneeTravel(frame,ms) {
    const current=heights[frame]
    const before=frame===0 ? 415 : heights[frame-1]
    const after=frame===8 ? current : heights[frame+1]
    const u=Math.max(0,Math.min(1,ms/90-frame))
    return ((current-before)*(1-u)*(1-u)+(current-after)*u*u)/(2*layouts.land.height)
}
