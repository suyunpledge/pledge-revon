import QtQuick

// Draw just outside the silhouette. The same clock and pivots are used for
// the pop, the return and the much smaller spray at ground contact.
Canvas {
    id: snow
    required property real progress
    property bool returning: false
    property bool ground: false
    antialiasing: true
    onProgressChanged: requestPaint()

    function crystal(c,r) {
        c.beginPath()
        for (let j=0;j<6;j++) {
            c.moveTo(0,0)
            c.lineTo(0,-r)
            c.moveTo(-r*.24,-r*.8)
            c.lineTo(0,-r*.56)
            c.lineTo(r*.24,-r*.8)
            c.rotate(Math.PI/3)
        }
        c.lineCap="round"
        c.lineWidth=2.9
        c.strokeStyle="#55315072"
        c.stroke()
        c.lineWidth=1.38
        c.strokeStyle="#edffff"
        c.stroke()
    }

    function star(c,r) {
        c.beginPath()
        c.moveTo(0,-r)
        for (let j=0;j<4;j++) {
            c.quadraticCurveTo(r*.12,-r*.12,r,0)
            c.rotate(Math.PI/2)
        }
        c.closePath()
        c.lineWidth=.8
        c.strokeStyle="#785c493d"
        c.stroke()
        c.fillStyle="#ffe6a1"
        c.fill()
    }

    onPaint: {
        const c=getContext("2d")
        c.clearRect(0,0,width,height)
        const t=Math.max(0,Math.min(progress,1))
        const cx=width/2, cy=height-94
        const spread=1-Math.pow(1-t,3)
        c.save()
        if (!ground) {
            // Two arcs leave the face and the bell visible through the change.
            c.save()
            c.translate(cx,cy)
            c.scale(1,.84)
            c.globalAlpha=Math.sin(Math.PI*Math.sqrt(t))*.63
            c.lineWidth=1.1+1.6*(1-t)
            c.lineCap="round"
            const spin=(returning?-1:1)*t*1.4
            for (let i=0;i<2;i++) {
                const start=i*Math.PI+spin+.12
                c.strokeStyle=i===0 ? "#c2fffb" : "#ffe6b2"
                c.beginPath()
                c.arc(0,0,35+69*spread,start,start+2.2*(1-t))
                c.stroke()
            }
            c.restore()
        }
        for (let i=0;i<14;i++) {
            const u=Math.min(1,Math.max(0,(t-i%3*.035)*1.08))
            if (u<=0 || u>=1) continue
            c.save()
            const travel=1-(1-u)*(1-u)
            const radius=3.3+i%4*1.8
            if (ground) {
                const sign=i%2===0 ? 1 : -1
                const range=30+(i*17)%48
                const lift=(12+i%5*6)*4*u*(1-u)
                c.translate(cx+sign*(16+range*travel),height-11-lift)
                c.scale(.62,.62)
            } else {
                const a=(i+.25)*Math.PI/7+(returning ? -.24 : .24)*u
                const distance=43+travel*(46+i%3*7)
                c.translate(cx+Math.cos(a)*distance,cy+Math.sin(a)*distance*.81-15*u)
            }
            c.rotate(i*.68+u*(i%2 ? 1.4 : -1.4))
            c.globalAlpha=Math.min(1,u*5)*(1-u*u)
            const size=radius*(.52+.53*Math.sin(Math.PI*u))
            if (i%3===0) crystal(c,size)
            else star(c,size)
            c.restore()
        }
        c.restore()
    }
}
