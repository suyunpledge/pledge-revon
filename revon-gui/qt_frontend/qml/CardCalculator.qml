import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: calc
    required property var panel
    readonly property var spec: panel.card
    property var values: panel.feed?.viewState(spec.token)||({})
    property string errorMessage: ""
    readonly property var output: controller.cards.compute(spec, values)
    readonly property var axis: spec.fields[0]
    readonly property var points: output.points || []
    readonly property real position: Math.min(1, Math.max(0, (current(axis) - axis.min)/(axis.max-axis.min)))
    readonly property bool valid: output.value !== null && output.value !== undefined && isFinite(output.value)
    readonly property var bounds: {
        const finite = points.filter(v => v !== null && v !== undefined && isFinite(v))
        if (valid) finite.push(output.value)
        return finite.length ? [Math.min(...finite), Math.max(...finite)] : [0, 1]
    }
    function current(field) { return values[field.name] ?? field["default"] }
    function pretty(value) {
        if(value===0) return "0"
        const a=Math.abs(value)
        if(a>=1e9 || a<.001) return Number(value).toExponential(3)
        return String(Number(Number(value).toFixed(a<1?5:2)))
    }
    function adjust(field, value) {
        if(!isFinite(value))return
        errorMessage=""
        const next = Object.assign({},values)
        next[field.name] = Math.min(field.max, Math.max(field.min, Number(value.toPrecision(12))))
        if(current(field)===next[field.name])return
        values = next
        panel.feed?.saveView(spec.token,values)
    }
    function seek(x) {
        const t=Math.max(0,Math.min(1,(x-8)/Math.max(curve.width-16,1)))
        adjust(axis,axis.min + Math.round(t*(axis.max-axis.min)/axis.step)*axis.step)
    }
    onOutputChanged: if (curve) curve.requestPaint()
    spacing: 12
    GridLayout {
        columns: calc.width<455 ? 1 : 2
        Layout.fillWidth: true
        columnSpacing: 16
        rowSpacing: 6
        ColumnLayout {
            Layout.fillWidth: true
            Layout.maximumWidth: calc.width<455 ? calc.width : calc.width*.46
            Layout.minimumWidth: 0
            spacing: 3
            Text {
                Layout.fillWidth: true;Layout.minimumWidth: 0
                text: calc.spec.resultLabel; textFormat: Text.PlainText; wrapMode: Text.Wrap
                color: Theme.textSecondary;font.pixelSize: 13
            }
            Text {
                id: answer
                objectName: "calculatorValue"
                Layout.fillWidth: true;Layout.minimumWidth: 0
                text: calc.valid ? calc.pretty(calc.output.value)+(calc.spec.unit?" "+calc.spec.unit:"") : "当前参数下无定义"
                textFormat: Text.PlainText
                font.pixelSize: calc.valid ? 31 : 17; font.weight: Font.DemiBold
                color: calc.valid ? Theme.auroraTeal : Theme.ember
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 14
                Accessible.name: calc.spec.resultLabel + " " + text
            }
            Text {
                Layout.fillWidth: true; Layout.minimumWidth: 0
                text: calc.spec.formula.replace(/\*\*/g,"^").replace(/\bpi\b/g,"π").replace(/\^2\b/g,"²").replace(/\^3\b/g,"³").replace(/\*/g," × ").replace(/\//g," ÷ ")
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                color: Theme.textSecondary; font.pixelSize: 14
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.minimumWidth: 0
            Layout.preferredWidth: calc.width*.57
            spacing: 1
            Canvas {
                id: curve
                objectName: "calculatorCurve"
                Layout.fillWidth: true;Layout.preferredHeight: 96
                Accessible.name: calc.spec.resultLabel+" 随"+calc.axis.label+"变化"
                MouseArea {
                    id:probe;objectName:"calculatorPlotInput"
                    anchors.fill:parent;hoverEnabled:true;cursorShape:Qt.SizeHorCursor
                    onPressed:mouse=>calc.seek(mouse.x)
                    onPositionChanged:mouse=>{if(pressed)calc.seek(mouse.x)}
                    ToolTip.visible:containsMouse && !pressed
                    ToolTip.delay:650
                    ToolTip.text:"点击或拖动曲线调整"+calc.axis.label
                }
                onWidthChanged: requestPaint()
                onPaint: {
                    const c = getContext("2d")
                    c.clearRect(0,0,width,height)
                    const w = width-16, h = height-20
                    if(w<10 || calc.points.length<2) return
                    const lo=calc.bounds[0], hi=calc.bounds[1]
                    function y(v){return 10+h*(lo===hi ? .5 : 1-(v-lo)/(hi-lo))}
                    c.strokeStyle="#37485c";c.lineWidth=1
                    for(let r=0;r<3;r++){
                        c.beginPath(); c.moveTo(8,10+r*h/2); c.lineTo(w+8,10+r*h/2); c.stroke()
                    }
                    let connected=false
                    c.beginPath()
                    calc.points.forEach((v,i)=>{
                        if(v===null || v===undefined || !isFinite(v)){connected=false;return}
                        const x=8+w*i/(calc.points.length-1)
                        if(connected)c.lineTo(x,y(v));else c.moveTo(x,y(v))
                        connected=true
                    })
                    c.strokeStyle="#53d8bf";c.lineWidth=2.5;c.stroke()
                    if(!calc.valid)return
                    const x=8+calc.position*w, yy=y(calc.output.value)
                    c.strokeStyle="#92dace";c.lineWidth=1;c.beginPath();c.moveTo(x,yy);c.lineTo(x,h+10);c.stroke()
                    c.fillStyle="#152335";c.beginPath();c.arc(x,yy,6,0,2*Math.PI);c.fill()
                    c.strokeStyle="#84f2d5";c.lineWidth=2;c.stroke()
                    c.fillStyle="#84f2d5";c.beginPath();c.arc(x,yy,2.6,0,2*Math.PI);c.fill()
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Text {text:calc.pretty(calc.axis.min);font.pixelSize:12;color:Theme.textMuted}
                Text {text:calc.axis.label;textFormat:Text.PlainText;Layout.fillWidth:true;Layout.minimumWidth:0;horizontalAlignment:Text.AlignHCenter;elide:Text.ElideRight;font.pixelSize:12;color:Theme.textMuted}
                Text {text:calc.pretty(calc.axis.max);font.pixelSize:12;color:Theme.textMuted}
            }
        }
    }
    Rectangle {Layout.fillWidth:true;implicitHeight:1;color:Theme.divider}
    Repeater {
        model: calc.spec.fields
        RowLayout {
            required property var modelData
            required property int index
            id: line
            Layout.fillWidth:true;spacing:14
            Text {
                Layout.preferredWidth: Math.round(calc.width*.26);Layout.minimumWidth:0
                text: line.modelData.label+" · "+line.modelData.name;textFormat:Text.PlainText;wrapMode:Text.Wrap
                color:Theme.textBody;font.pixelSize:13
            }
            Slider {
                id: handle
                objectName: "calcSlider_"+line.index; Layout.fillWidth:true;Layout.minimumWidth:60;Layout.preferredHeight:34
                from:line.modelData.min;to:line.modelData.max;stepSize:line.modelData.step
                value:calc.current(line.modelData);snapMode:Slider.SnapAlways
                Accessible.name:line.modelData.label;onMoved:calc.adjust(line.modelData,value)
                background:Rectangle {
                    x:handle.leftPadding;y:(handle.height-height)/2;width:handle.availableWidth;height:5;radius:3;color:"#35495d"
                    Rectangle{height:5;radius:3;width:parent.width*handle.visualPosition;color:Theme.auroraTeal}
                }
                handle: Rectangle {
                    width:18;height:18;radius:9;x:handle.leftPadding+handle.visualPosition*(handle.availableWidth-width)
                    y:(handle.height-height)/2;color:handle.pressed?Theme.auroraTeal:"#ebf7ff"
                    border.width:handle.visualFocus?3:1;border.color:handle.visualFocus?Theme.accent:"#7aa7ac"
                }
            }
            TextField {
                id: amount
                objectName:"calcValue_"+line.index; Layout.preferredWidth:Math.min(130,Math.max(74,calc.width*.16))
                Layout.preferredHeight:34; horizontalAlignment:Text.AlignHCenter
                Accessible.name:line.modelData.label+"数值"
                color:Theme.textPrimary;font.weight:Font.DemiBold;font.pixelSize:14;selectByMouse:true
                inputMethodHints:Qt.ImhFormattedNumbersOnly
                background:Rectangle{color:"#0d1928";radius:8;border.color:amount.activeFocus?Theme.accent:"#47586d"}
                Binding on text {
                    when:!amount.activeFocus
                    value:String(calc.current(line.modelData))
                    restoreMode:Binding.RestoreNone
                }
                onActiveFocusChanged:if(activeFocus)selectAll()
                onEditingFinished:{
                    const v=Number(text.trim())
                    const f=line.modelData
                    if(!text.trim() || !isFinite(v) || v<f.min || v>f.max)
                        calc.errorMessage=f.label+"的范围为 "+f.min+" – "+f.max+"，已保留原值。"
                    else {
                        const snapped=f.min + Math.round((v-f.min)/f.step)*f.step
                        calc.adjust(f,snapped)
                        if(Math.abs(snapped-v)>f.step*1e-6)
                            calc.errorMessage="已按步长 "+f.step+" 取最近值。"
                    }
                    text=String(calc.current(line.modelData))
                }
            }
        }
    }
    Text {
        visible:!!calc.errorMessage
        Layout.fillWidth:true;Layout.minimumWidth:0
        text:calc.errorMessage;textFormat:Text.PlainText;wrapMode:Text.Wrap
        font.pixelSize:13;color:Theme.ember
    }
    function reset() { errorMessage="";values=({});panel.feed?.saveView(spec.token,values) }
}
