import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

ColumnLayout {
    id: plot
    required property var room
    readonly property var curve:room.card.curve||({a:0,b:0,c:0})
    readonly property real xmin:curve.nonnegative?0:-5
    readonly property real xmax:5
    readonly property bool showGraph:reveal
    readonly property var glass:room.glass
    property bool reveal:false
    property int touched:0
    property var guesses:({})
    readonly property int count:101
    readonly property var range: {
        let lo=0,hi=0
        for(let i=0;i<count;i++){
            let y=f(at(i))
            lo=Math.min(y,lo);hi=Math.max(y,hi)
        }
        let padding=(hi-lo)*.10||1
        return [lo-padding,hi+padding]
    }
    function at(i){return xmin+(xmax-xmin)*i/(count-1)}
    function f(x){return curve.a*x*x+curve.b*x+curve.c}
    function number(n){return String(Math.round(n*100)/100)}
    function reset(){guesses={};touched=0;reveal=false;canvas.requestPaint()}
    spacing:12
    RowLayout {
        Layout.fillWidth:true
        GlassButton {objectName:"sketchBack";material:plot.glass;text:"回白板";glyph:"chevron-padLeft";quiet:true
            onClicked:plot.room.openMode("board")}
        Text {Layout.fillWidth:true;text:plot.reveal?"对照函数图像":"先画出你的预测";font.pixelSize:19;font.weight:Font.DemiBold;color:Theme.textPrimary}
        GlassButton {objectName:"sketchReset";material:plot.glass;text:"重画";glyph:"refresh-cw";onClicked:plot.reset()}
    }
    Text {
        Layout.fillWidth:true;wrapMode:Text.Wrap;color:Theme.textSecondary;font.pixelSize:14;textFormat:Text.PlainText
        text:plot.reveal?"绿色是按公式计算的曲线。橙色是你的预测，阴影表示两条线之间的差。":
            "根据「"+(plot.room.card.title||"")+"」，从左向右画出 y 随 x 的变化。已标出两个参考点。"
    }
    Rectangle {
        Layout.fillWidth:true;Layout.fillHeight:true;Layout.minimumHeight:130
        color:"#0c232e";radius:16;border.color:"#365966"
        Canvas {
            id:canvas;anchors.fill:parent; anchors.margins:9
            property real padLeft:56
            property real padTop:20
            readonly property real w:width-padLeft-22
            readonly property real h:height-padTop-34
            function px(i){return padLeft+w*i/(plot.count-1)}
            function py(v){return padTop+h*(plot.range[1]-v)/(plot.range[1]-plot.range[0])}
            function realY(i){return py(plot.f(plot.at(i)))}
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            onPaint:{
                if(w<1 || h<1)return
                const ctx=getContext("2d")
                ctx.reset()
                function line(x1,y1,x2,y2,color,width){
                    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=width
                    ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke()
                }
                ctx.font="12px 'Segoe UI'";ctx.fillStyle="#a7c9d8"
                ctx.textAlign="center"
                for(let i=0;i<=100;i+=20){
                    line(px(i),padTop,px(i),padTop+h,"#264556",1)
                    ctx.fillText(plot.number(plot.at(i)),px(i),padTop+h+18)
                }
                ctx.textAlign="right"
                for(let j=0;j<=4;j++){
                    const q=plot.range[0]+j*(plot.range[1]-plot.range[0])/4
                    line(padLeft,py(q),padLeft+w,py(q),"#264556",1)
                    ctx.fillText(plot.number(q),padLeft-8,py(q)+4)
                }
                line(padLeft,py(0),padLeft+w,py(0),"#628198",1.2)
                let zero=px(plot.xmin===0?0:50)
                line(zero,padTop,zero,padTop+h,"#628198",1.2)
                ctx.fillText("x",width-4,padTop+h+18)
                ctx.fillText("y",padLeft+4,12)
                const g=plot.guesses
                for(let i=1;i<plot.count;i++) {
                    if(g[i]===undefined||g[i-1]===undefined)continue
                    if(plot.reveal) {
                        ctx.fillStyle="#55f0aa68"
                        ctx.beginPath();ctx.moveTo(px(i-1),realY(i-1));ctx.lineTo(px(i),realY(i))
                        ctx.lineTo(px(i),py(g[i]));ctx.lineTo(px(i-1),py(g[i-1]));ctx.closePath();ctx.fill()
                    }
                    line(px(i-1),py(g[i-1]),px(i),py(g[i]),"#ffc47a",2.8)
                }
                for(const i of [0,100]) {
                    ctx.fillStyle="#b7ecff"
                    ctx.beginPath();ctx.arc(px(i),realY(i),5,0,Math.PI*2);ctx.fill()
                }
                if(plot.reveal) {
                    ctx.beginPath();ctx.strokeStyle="#61e5c3";ctx.lineWidth=3
                    ctx.moveTo(px(0),realY(0))
                    for(let j=1;j<plot.count;j++)ctx.lineTo(px(j),realY(j))
                    ctx.stroke()
                }
            }
            MouseArea {
                id:draw;objectName:"sketchPad";anchors.fill:parent
                enabled:!plot.reveal;cursorShape:Qt.CrossCursor;preventStealing:true
                property int last:-1
                property real value:0
                function add(xx,yy) {
                    const k=Math.round(100*Math.max(0,Math.min(1,(xx-canvas.padLeft)/canvas.w)))
                    const v=plot.range[1]-Math.max(0,Math.min(1,(yy-canvas.padTop)/canvas.h))*(plot.range[1]-plot.range[0])
                    const start=last<0?k:last
                    for(let j=Math.min(k,start);j<=Math.max(k,start);j++) {
                        if(plot.guesses[j]===undefined)plot.touched++
                        plot.guesses[j]=start===k?v:value+(v-value)*(j-start)/(k-start)
                    }
                    last=k;value=v;canvas.requestPaint()
                }
                onPressed:m=>{last=-1;add(m.x,m.y)}
                onPositionChanged:m=>{if(pressed)add(m.x,m.y)}
                onReleased:m=>{add(m.x,m.y);last=-1}
            }
        }
    }
    RowLayout {
        Layout.fillWidth:true
        Text {
            Layout.fillWidth:true;color:Theme.textSecondary;font.pixelSize:13;wrapMode:Text.Wrap
            text:plot.reveal?(plot.touched?"只比较画过的部分，不计分。":"先观察曲线，再试着自己画。"):
                 "参考点 ("+plot.xmin+", "+plot.number(plot.f(plot.xmin))+")  ·  (5, "+plot.number(plot.f(5))+")"
        }
        GlassButton {
            objectName:"sketchReveal";material:plot.glass;primary:true
            text:plot.reveal?"我来讲一遍":plot.touched>1?"对照曲线":"直接看图"
            onClicked:{
                if(plot.reveal) plot.room.openMode("retell")
                else {plot.reveal=true;canvas.requestPaint()}
            }
        }
    }
}
