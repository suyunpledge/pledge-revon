// Source-pixel layer bounds shared by the seasonal costumes. A pair
// draws a segment, four coordinates a quadratic, six a cubic curve.
.pragma library
function part(path) {
    let left=1585, top=992, right=0, bottom=0
    for (let curve of path) {
        for (let i=0; i<curve.length; i+=2) {
            left=Math.min(left,curve[i])
            top=Math.min(top,curve[i+1])
            right=Math.max(right,curve[i])
            bottom=Math.max(bottom,curve[i+1])
        }
    }
    return {path:path,x:left,y:top,w:right-left,h:bottom-top}
}

function draw(c,texture,layer) {
    c.save()
    c.beginPath()
    const path=layer.path
    c.moveTo(path[0][0],path[0][1])
    for (let i=1;i<path.length;i++) {
        const p=path[i]
        if (p.length===2) c.lineTo(p[0],p[1])
        else if (p.length===4) c.quadraticCurveTo(p[0],p[1],p[2],p[3])
        else c.bezierCurveTo(p[0],p[1],p[2],p[3],p[4],p[5])
    }
    c.closePath()
    c.clip()
    c.drawImage(texture,layer.x,layer.y,layer.w,layer.h,layer.x,layer.y,layer.w,layer.h)
    c.restore()
}
