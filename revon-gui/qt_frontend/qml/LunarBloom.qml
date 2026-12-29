import QtQuick

// A five-petalled plum blossom opens into loose petals. Animation is
// supplied by the gesture clock, and the component unloads at rest.
Canvas {
    id: plum
    required property real progress
    property bool ground: false
    property bool returning: false
    antialiasing:true
    onProgressChanged:requestPaint()

    function bloom(c,radius) {
        for (let l=0;l<5;l++) {
            c.beginPath()
            c.moveTo(0,0)
            c.bezierCurveTo(-radius*.94,-radius*.82,-radius*.29,-radius*1.3,0,-radius*.88)
            c.bezierCurveTo(radius*.42,-radius*1.21,radius*.82,-radius*.51,0,0)
            c.fillStyle=l%2 ? "#ff8a89" : "#f15459"
            c.fill()
            c.strokeStyle="#fff1bd"
            c.lineWidth=.72
            c.stroke()
            c.rotate(2*Math.PI/5)
        }
        c.fillStyle="#ffe791"
        c.beginPath();c.arc(0,0,radius*.24,0,Math.PI*2);c.fill()
    }
    onPaint: {
        const c=getContext("2d")
        const t=Math.max(0,Math.min(1,progress))
        c.clearRect(0,0,width,height)
        for (let i=0;i<18;i++) {
            const v=Math.min(1,Math.max(0,(t-i%4*.035)*1.13))
            if (v===0 || v===1) continue
            const eased=1-(1-v)*(1-v)
            const turn=i*Math.PI/9+.12+(returning ? -.35 : .35)*v
            const distance=35+(i%3*7+52)*eased
            c.save()
            if (ground) c.translate(width/2+(i%2?1:-1)*(24+(30+i%5*9)*eased),
                                    height-10-4*v*(1-v)*(14+i%5*5))
            else c.translate(width/2+Math.cos(turn)*distance,
                             height-98+Math.sin(turn)*distance*.82-13*v)
            c.globalAlpha=Math.min(1,v*6)*(1-v*v)
            c.rotate(turn+v*(i%2?1:-1)*2)
            if (i%3===0) bloom(c,ground?5:8)
            else {
                const radius=ground?3:5
                c.fillStyle=i%3===1 ? "#ffb1ae" : "#ffd775"
                c.beginPath();c.ellipse(-radius/2,-radius,radius,2*radius);c.fill()
            }
            c.restore()
        }
    }
}
