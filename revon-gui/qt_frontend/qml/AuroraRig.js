// Aurora 01 drawing coordinates, in source pixels. A new costume can keep
// the same motion and change the sheet regions, cut line and attachment.
.pragma library
const standing = {
    clipBody: foreground,
    clipBrush: brush,
    body: [80,3,260,486],       // idle 0
    feet: [226,481],
    mount: [212,254],
    // Fully visible brush from the raised-arms pose, behind the skirt.
    brush: [1137,250,127,222],  // leap 2
    pivot: [1247,270]
}

// The foreground includes the fingertips, skirt, tights and boots.
// Fur showing through between the legs belongs to the rear layer.
function foreground(c) {
    c.moveTo(80,3)
    c.lineTo(80,282)
    c.lineTo(129,273)
    c.lineTo(147,259)
    c.lineTo(151,260)
    c.lineTo(158,253)
    c.lineTo(176,254)
    c.lineTo(171,271)
    c.quadraticCurveTo(174,274,186,276)
    c.bezierCurveTo(190,292,200,317,199,334)
    c.bezierCurveTo(192,367,197,382,202,417)
    c.lineTo(193,418)
    c.lineTo(189,440)
    c.lineTo(80,440)
    c.lineTo(80,489)
    c.lineTo(340,489)
    c.lineTo(340,3)
    c.closePath()
    c.moveTo(225,277)
    c.quadraticCurveTo(226,317,222,353)
    c.lineTo(224,414)
    c.lineTo(231,414)
    c.quadraticCurveTo(228,371,230,349)
    c.quadraticCurveTo(228,312,227,277)
    c.closePath()
}
function brush(c) {
    c.moveTo(1137,293)
    c.lineTo(1190,288)
    c.lineTo(1212,272)
    c.lineTo(1232,259)
    c.lineTo(1237,268)
    c.lineTo(1235,288)
    c.lineTo(1232,297)
    c.lineTo(1260,305)
    c.lineTo(1263,385)
    c.lineTo(1262,423)
    c.lineTo(1254,472)
    c.lineTo(1137,472)
    c.closePath()
}

// Centre and extent of the visible head in body coordinates. The original
// drawings have different pivots, most noticeably when curled up or crouching.
function head(sheet,cell,w,h,rise,pose,sign) {
    const x=w*.5, floor=h-4-rise
    if (pose) {
        const arm=188*226/459
        return [x+sign*(arm*Math.sin(pose.lean)+2),h-4-pose.hip*226/459-arm*Math.cos(pose.lean),38,34]
    }
    if (sheet==="poses") {
        if (cell===7) return [x-30,floor-104,39,26]
        if (cell===5) return [x+42,floor-139,36,38]
    }
    if (sheet==="leap") {
        const pivots=[[38,136],[-13,178],[-6,166],[-15,153],[-6,173],[-5,170]]
        const p=pivots[cell] || pivots[0]
        return [x+p[0],floor-p[1],37,34]
    }
    const shift=sheet==="views" ? [0,5,5,2,0,-2,-5,-5][cell] : 0
    return [x+shift,floor-195,40,37]
}
