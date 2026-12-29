import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: choice
    required property var panel
    readonly property var spec: panel.card
    property var chosen: panel.initial.options || []
    readonly property bool custom: spec.allowCustom === true
    readonly property int count: spec.options?.length || 0
    readonly property bool grid: count>=2 && count<=4 && width >= (count===3?548:436)
                                 && spec.options.every(s=>s.length<70)
    spacing: 9
    function collect() {
        panel.input={options:chosen,custom:other.text.trim()}
        panel.remember()
    }
    GridLayout {
        columns: choice.grid ? (choice.count===3 ? 3 : 2) : 1
        rowSpacing: 8; columnSpacing: 9
        Layout.fillWidth: true
        Repeater {
            model: choice.spec.options || []
            AbstractButton {
                id: option
                required property string modelData
                required property int index
                objectName: "cardChoice_"+index
                readonly property int divider: modelData.indexOf(" — ")
                readonly property bool paired: divider>0 && divider<43 && divider+3<modelData.length
                readonly property bool picked: choice.chosen.includes(modelData)
                Layout.fillWidth:true;Layout.fillHeight:true;Layout.preferredWidth:1;Layout.minimumWidth:0
                Layout.preferredHeight:Math.max(choice.grid?54:42,caption.implicitHeight+(choice.grid?26:18))
                Accessible.name:modelData
                Accessible.role:choice.spec.multiple?Accessible.CheckBox:Accessible.RadioButton
                Accessible.checked:picked
                hoverEnabled:true
                focusPolicy:Qt.StrongFocus
            onActiveFocusChanged:if(activeFocus)choice.panel.revealRequested(option)
                background:Rectangle {
                    radius:12
                    color:option.picked?"#193b41":option.down?"#284155":option.hovered?"#24384d":"#1a293d"
                    border.color:option.visualFocus?Theme.focusRing:option.picked?"#55d2be":option.hovered?"#69869c":"#36475b"
                    border.width:option.visualFocus?2:1
                }
                contentItem:Item {
                    Rectangle {
                        width:17;height:17;radius:choice.spec.multiple?5:9
                        x:choice.grid?parent.width-width-12:12
                        y:choice.grid&&option.paired?14:Math.round((parent.height-height)/2)
                        color:option.picked?Theme.auroraTeal:"transparent";border.color:option.picked?Theme.auroraTeal:"#8296ac"
                        Text {visible:option.picked;anchors.centerIn:parent;text:"✓";color:"#0d2932";font.pixelSize:13;font.weight:Font.Bold}
                    }
                    Column {
                        id:caption; spacing:5
                        x:choice.grid?13:40;width:parent.width-x-12
                        anchors.verticalCenter:parent.verticalCenter
                        Text {
                            width:parent.width-(choice.grid?25:0)
                            text:option.paired?option.modelData.slice(0,option.divider):option.modelData
                            textFormat:Text.PlainText;wrapMode:Text.Wrap
                            color:option.picked?"#9ef6e3":Theme.textPrimary
                            font.pixelSize:15;font.weight:Font.DemiBold
                        }
                        Text {
                            width:parent.width;visible:option.paired;lineHeight:1.15
                            text:option.paired?option.modelData.slice(option.divider+3):""
                            textFormat:Text.PlainText;wrapMode:Text.Wrap;color:Theme.textSecondary;font.pixelSize:13
                        }
                    }
                }
                HoverHandler {cursorShape:Qt.PointingHandCursor}
                onClicked:{
                    if(choice.spec.multiple) choice.chosen=picked?choice.chosen.filter(s=>s!==modelData):choice.chosen.concat([modelData])
                    else {other.text="";choice.chosen=[modelData]}
                    choice.collect()
                }
            }
        }
    }
    TextField {
        id:other; objectName:"cardOther"
        visible:choice.custom;Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredHeight:39
        text:choice.panel.initial.custom||"";maximumLength:1600
        placeholderText:choice.spec.multiple?"补充其他答案（可选）":"或填写自己的答案";placeholderTextColor:Theme.textMuted
        Accessible.name:placeholderText
        onActiveFocusChanged:if(activeFocus)choice.panel.revealRequested(other)
        color:Theme.textPrimary;leftPadding:12;rightPadding:12;selectByMouse:true;font.pixelSize:14
        background:Rectangle {radius:10;color:"#0f1b2a";border.color:other.activeFocus?Theme.accent:"#435469"}
        onTextEdited:{ if(!choice.spec.multiple && text.trim())choice.chosen=[];choice.collect() }
        onAccepted:choice.panel.send(false)
    }
}
