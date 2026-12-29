import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: graph
    required property var curve
    readonly property real a: curve?.a ?? 0
    readonly property real b: curve?.b ?? 0
    readonly property real c: curve?.c ?? 0
    readonly property real startX: curve?.nonnegative ? 0 : -5
    property bool compact: false
    readonly property real xNow: cursor.value
    readonly property real yNow: evaluate(xNow)
    function resetPoint() { cursor.value = 1 }
    function evaluate(v) { return a*v*v + b*v + c }
    function concise(n) { return (Math.round(n*100)/100).toString() }
    function equation() {
        let s = ""
        function term(n,k) {
            if (!n) return
            s += (s ? (n < 0 ? " − " : " + ") : (n < 0 ? "−" : "")) +
                 (Math.abs(n) === 1 && k ? "" : Math.abs(n)) + k
        }
        term(a,"x²"); term(b,"x"); term(c,"")
        return "y = " + (s || "0")
    }
    radius: 15; color: "#0c202d"; border.color: "#365668"
    implicitHeight: compact ? 170 : 232
    onCurveChanged: { if (cursor) cursor.value = 1; if (plot) plot.requestPaint() }
    RowLayout {
        id: formula
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.leftMargin: 16; anchors.rightMargin: 16; anchors.topMargin: 12
        Text {
            Layout.fillWidth: true; text: graph.equation(); font.pixelSize: 16; font.weight: Font.DemiBold
            color: "#e4f9ff"; elide: Text.ElideRight
        }
        Text { text: "x = " + graph.concise(graph.xNow) + "    y = " + graph.concise(graph.yNow)
            font.pixelSize: 13; color: "#76eed3"; font.weight: Font.Medium }
    }
    Canvas {
        id: plot
        anchors.top: formula.bottom; anchors.topMargin: 8
        anchors.bottom: cursor.top; anchors.bottomMargin: 6
        anchors.left: parent.left; anchors.leftMargin: 20
        anchors.right: parent.right; anchors.rightMargin: 20
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onPaint: {
            if (width < 10 || height < 10) return
            const ctx = getContext("2d")
            ctx.reset()
            const p = 6
            const w = width-2*p, h = height-2*p
            let low=0,high=0
            for(let i=graph.startX*20;i<=100;i++) {
                const v=graph.evaluate(i/20)
                low=Math.min(low,v); high=Math.max(high,v)
            }
            const span = (high-low)||1
            low-=span*.06; high+=span*.06
            function px(x){return p+(x-graph.startX)*w/(5-graph.startX)}
            function py(y){return p+h*(high-y)/(high-low)}
            function line(x1,y1,x2,y2,color,lw) {
                ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=lw
                ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke()
            }
            for(let x=graph.startX;x<=5;x++) line(px(x),p,px(x),h+p,"#203e4e",1)
            for(let j=0;j<6;j++) line(p,p+h*j/5,p+w,p+h*j/5,"#203e4e",1)
            line(p,py(0),p+w,py(0),"#557a92",1)
            line(px(0),p,px(0),p+h,"#557a92",1)
            const fade=ctx.createLinearGradient(0,0,width,height)
            fade.addColorStop(0,"#82a8ff");fade.addColorStop(1,"#57f0cc")
            ctx.beginPath();ctx.strokeStyle=fade;ctx.lineWidth=2.8
            for(let k=graph.startX*20;k<=100;k++) {
                const xx=k/20
                if(k===graph.startX*20)ctx.moveTo(px(xx),py(graph.evaluate(xx)))
                else ctx.lineTo(px(xx),py(graph.evaluate(xx)))
            }
            ctx.stroke()
            const tx=px(graph.xNow),ty=py(graph.yNow)
            line(tx,ty,tx,py(0),"#7cdbcb",1)
            line(px(0),ty,tx,ty,"#7cdbcb",1)
            for(const radius of [10,5,2.5]) {
                ctx.fillStyle=radius===10?"#4072eac8":radius===5?"#9ff8e7":"#0c3b48"
                ctx.beginPath();ctx.arc(tx,ty,radius,0,2*Math.PI);ctx.fill()
            }
        }
    }
    Slider {
        id: cursor
        objectName: "tutorGraphSlider"
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        anchors.leftMargin: 18; anchors.rightMargin: 18; anchors.bottomMargin: 22
        height: 23; from: graph.startX; to: 5; stepSize: .25; value: 1
        Accessible.name: "调整 x 的值"
        onValueChanged: if (plot) plot.requestPaint()
        background: Rectangle {
            x: cursor.leftPadding; y: cursor.topPadding + (cursor.availableHeight-height)/2
            width: cursor.availableWidth; height: 4; radius: 2; color: "#345164"
            Rectangle { width: parent.width*cursor.visualPosition; height: 4; radius: 2; color: "#51cbb6" }
        }
        handle: Rectangle {
            width: 15; height: 15; radius: 8
            x: cursor.leftPadding + cursor.visualPosition * (cursor.availableWidth-width)
            y: cursor.topPadding + (cursor.availableHeight-height)/2
            color: "#b5fff1"; border.width: 2; border.color: cursor.visualFocus ? "#ffffff" : "#60d3be"
        }
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 7
        text: "拖动滑块，观察 x 与 y 的变化"; color: "#9ab7c9"; font.pixelSize: 11
    }
}
