import QtQuick

// The reaction uses the existing gesture clock. The two hearts are painted
// only once and disposed of with the action, even if a drag interrupts it.
Item {
    id: hearts
    objectName: "auroraHearts"
    required property real elapsed
    required property real side
    Repeater {
        model: 2
        Canvas {
            required property int index
            readonly property real phase: Math.min(1,Math.max(0,(hearts.elapsed-206*index)/832))
            readonly property real drift: (1-Math.pow(1-phase,2))
            width:24; height:24
            x:hearts.width*.5+hearts.side*(30+drift*21+index*17)-width*.5
            y:24+index*10-54*drift
            rotation:hearts.side*(9+10*Math.sin(phase*6+index*2))
            scale:(index ? .54 : .88)*(1-Math.exp(-phase*14)*Math.cos(phase*21))
            opacity:Math.min(1,phase*12,(1-phase)*3.6)
            antialiasing:true
            onPaint: {
                const c=getContext("2d")
                c.clearRect(0,0,24,24)
                const g=c.createLinearGradient(7,3,16,20)
                g.addColorStop(0,index ? "#baffff":"#ffd1e6")
                g.addColorStop(1,index ? "#51e0e0":"#fa629d")
                c.fillStyle=g
                c.beginPath()
                c.moveTo(12,21)
                c.bezierCurveTo(9,19,2,14,2,9)
                c.bezierCurveTo(2,3,9,1,12,7)
                c.bezierCurveTo(15,1,22,3,22,9)
                c.bezierCurveTo(22,14,15,19,12,21)
                c.closePath()
                c.lineJoin="round"
                c.strokeStyle="#80503b75"; c.lineWidth=3.2; c.stroke()
                c.strokeStyle="#fffaff"; c.lineWidth=1.45; c.stroke()
                c.fill()
                c.beginPath()
                c.moveTo(5,9)
                c.quadraticCurveTo(5.3,6.8,7.5,6.6)
                c.lineCap="round"; c.stroke()
            }
        }
    }
}
