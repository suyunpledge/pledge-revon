import QtQuick
import "LunarActions.js" as Actions

// The grip follows the painted mitten. The handle crosses both paws at
// the turnaround. The lamp and tassel hang from two independent pivots.
Item {
    id:grip
    objectName:"lanternGrip"
    required property int side
    required property real heading
    required property bool facing
    required property point wrist
    required property real elapsed
    required property int reversing
    required property bool still
    readonly property real phase:Math.PI*2*elapsed/840
    readonly property real arc:Math.abs(heading)
    readonly property real reach:Actions.smoothStep((arc-.08)/.83)
    readonly property real pinX:50*heading
    readonly property real pinY:-66*(1-reach)+(Math.min(-51,wrist.y)-4.7)*reach
    readonly property real dx:(facing ? -11*side : wrist.x)-pinX
    readonly property real dy:(facing ? -67 : wrist.y)-pinY
    Rectangle {
        x:grip.pinX;y:grip.pinY-1.45
        width:Math.max(2,Math.sqrt(grip.dx*grip.dx+grip.dy*grip.dy))
        height:2.9;radius:1.45;color:"#793127"
        transformOrigin:Item.Left
        rotation:Math.atan2(grip.dy,grip.dx)*57.29578
        Rectangle {y:.5;width:parent.width;height:.72;color:"#edac58"}
    }
    Rectangle {
        visible:grip.facing
        x:-14;y:-67.8;width:28;height:3;radius:1.5;color:"#812d28"
        Rectangle {y:.6;width:26;height:.72;color:"#eda957"}
    }
    Item {
        x:grip.pinX; y:grip.pinY
        rotation:grip.still ? 0 : 9.4*grip.heading*Math.sin(grip.phase-.47)+
                                  15*(1-grip.arc)*grip.reversing
        Rectangle {x:-.77;width:1.54;height:19;color:"#a03326"}
        Rectangle {x:-2.15;y:-2.15;width:4.3;height:4.3;radius:3;color:"#ffcd68";border.color:"#9f3827"}
        Canvas {
            x:-19;y:2;width:38;height:38
            smooth:true;antialiasing:true
            onPaint:{
                const c=getContext("2d")
                c.clearRect(0,0,width,height)
                c.save()
                c.translate(19,23)
                const glow=c.createRadialGradient(0,0,4,0,0,18)
                glow.addColorStop(0,"rgba(255,181,79,.43)");glow.addColorStop(1,"rgba(255,164,56,0)")
                c.fillStyle=glow;c.fillRect(-18,-21,36,36)
                c.lineJoin="round";c.strokeStyle="#c26a2c";c.lineWidth=.8
                for (let k of [-1,1]) {
                    c.save();c.rotate(k*.30)
                    c.beginPath();c.ellipse(-2.5,-18,5,15)
                    c.fillStyle="#fff5c7";c.fill();c.stroke()
                    c.beginPath();c.ellipse(-1.1,-16.5,2.2,11)
                    c.fillStyle="#ffb278";c.fill();c.restore()
                }
                const silk=c.createRadialGradient(-3,-3,2,0,0,12)
                silk.addColorStop(0,"#fffce7");silk.addColorStop(.70,"#ffebac");silk.addColorStop(1,"#eba548")
                c.beginPath();c.ellipse(-11,-7,22,16)
                c.fillStyle=silk;c.fill();c.stroke()
                c.fillStyle="#c33b2c"
                for(let k of [-1,1]){
                    c.beginPath();c.arc(5*k,-.6,1.1,0,Math.PI*2);c.fill()
                    c.beginPath();c.ellipse(6*k-1.8,1,3.6,1.9);c.fillStyle="#ffb481";c.fill()
                    c.fillStyle="#c33b2c"
                }
                c.beginPath();c.moveTo(-1,1);c.quadraticCurveTo(0,3,1,1);c.stroke()
                c.fillStyle="#ac4528";c.fillRect(-3,8,6,1.5)
                c.restore()
            }
        }
        Item {
            y:34
            rotation:grip.still ? 0 : -14*Math.sin(grip.phase-1.14)
            Rectangle {x:-.5;y:0;width:1;height:5;color:"#bc502b"}
            Rectangle {x:-1.8;y:.2;width:3.6;height:3.6;radius:2;color:"#73dabd";border.color:"#df9356"}
            Rectangle {x:-1.65;y:4;width:3.3;height:8;radius:1.1;color:"#c73529";border.color:"#9e3225"}
            Rectangle {x:-.7;y:5;width:.62;height:5;color:"#f28d49"}
        }
    }
}
