import QtQuick

// A short, silent hand-drawn impact. No timers or work between bursts.
Item {
    id: fx
    property real progress: 1
    property real center: height - 90
    property bool returning: false
    visible: progress < 1 && progress >= 0
    readonly property real t: Math.min(1,Math.max(0,progress))
    readonly property real spread: 1 - Math.pow(1-t,3.5)
    Rectangle {
        anchors.horizontalCenter:parent.horizontalCenter
        y:fx.center-height/2
        width:32+162*fx.spread; height:width*.91; radius:width/2
        color:"transparent"; border.width:1+5*(1-fx.t)
        border.color:fx.returning?"#d9caff":"#8affff"
        opacity:Math.min(1,fx.t*10)*Math.pow(1-fx.t,2)
    }
    Repeater {
        model: 11
        Rectangle {
            required property int index
            readonly property real a: index*2*Math.PI/11+.25
            readonly property real start: (index%3)*.024
            readonly property real u: Math.min(1,Math.max(0,(fx.t-start)*1.45))
            readonly property real kick: fx.spread*(78+(index%3)*7)
            width:Math.max(0,(48+(index%4)*6)*Math.sin(Math.PI*Math.pow(u,.62)));height:width
            x:fx.width/2+Math.cos(a)*kick-width/2
            y:fx.center+Math.sin(a)*kick*.85-height/2-15*u
            radius:width/2
            gradient:Gradient {
                GradientStop {position:0; color:"#ffffff"}
                GradientStop {position:1; color:index%2?"#dfd5ff":"#b3ebff"}
            }
            opacity:(1-u*u)*.96
        }
    }
    Rectangle {
        x:(parent.width-width)/2; y:fx.center-height/2
        width:135;height:142;radius:65
        scale:Math.min(1.04,fx.t*6)
        opacity:Math.max(0,1-Math.abs(fx.t-.172)*6.9)
        color:"#fffaff"
    }
    Repeater {
        model:10
        Text {
            required property int index
            readonly property real a:index*Math.PI/5-.2
            readonly property real u:Math.min(1,Math.max(0,(fx.t-.10-index%3*.05)*1.24))
            readonly property real reach:55+56*(2*u-u*u)
            text:index%3===0?"✧":"✦"
            font.pixelSize:index%3===0?22:15
            color:index%3===0?"#fff6b2":index%3===1?"#78f6e5":"#dac7ff"
            style:Text.Outline; styleColor:"#79545692"
            opacity:Math.sin(Math.PI*u)
            scale:.32+.92*opacity;rotation:(index%2===0?1:-1)*(u-.22)*64
            x:parent.width/2+Math.cos(a)*reach-width/2
            y:fx.center+Math.sin(a)*reach*.79-height/2-33*u+27*u*u
        }
    }
}
