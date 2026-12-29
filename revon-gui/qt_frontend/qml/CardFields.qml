import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic
import QtQuick.Layouts

GridLayout {
    id: fields
    required property var panel
    columns:width>=500 ? 2 : 1
    columnSpacing:14;rowSpacing:11
    function set(key,value){
        const next=Object.assign({},panel.input)
        next[key]=value
        panel.input=next
        panel.remember()
    }
    function focusInvalid(){
        for(let i=0;i<inputRows.count;i++){
            const row=inputRows.itemAt(i)
            if(row && row.invalid){
                row.control.forceActiveFocus(Qt.TabFocusReason)
                fields.panel.revealRequested(row)
                return
            }
        }
    }
    function focusNext(index){
        const row=inputRows.itemAt(index+1)
        if(row)row.control.forceActiveFocus(Qt.TabFocusReason)
        else if(fields.panel.writable)fields.panel.focusSubmit()
    }
    Repeater {
        id:inputRows
        model:fields.panel.card.fields||[]
        ColumnLayout {
            id: row
            required property var modelData
            required property int index
            readonly property string key:modelData.name
            readonly property string kind:modelData.type
            readonly property var control:kind==="checkbox"?flag:kind==="textarea"?paragraph:kind==="slider"?slider:kind==="select"?select:single
            Connections {
                target:row.control
                function onActiveFocusChanged(){if(row.control?.activeFocus)fields.panel.revealRequested(row)}
            }
            readonly property var initial:fields.panel.initial[key]??modelData["default"]
            readonly property bool invalid:fields.panel.warning.indexOf("「"+modelData.label+"」")>=0
            Layout.columnSpan:fields.columns===2 && (kind==="textarea" || (index===0 && fields.panel.card.fields.length%2===1))?2:1
            Layout.preferredWidth:1
            Layout.fillWidth:true; Layout.minimumWidth:0; spacing:5
            RowLayout {
                Layout.fillWidth:true
                Text {
                    Layout.fillWidth:true;Layout.minimumWidth:0;wrapMode:Text.Wrap;textFormat:Text.PlainText
                    text:row.modelData.label+(row.modelData.required?"  *":"")
                    color:row.invalid?Theme.ember:Theme.textSecondary;font.pixelSize:13;font.weight:Font.Medium
                }
                Text {
                    visible:row.kind==="slider"
                    text:String(Math.round(slider.value*10000)/10000)
                    color:Theme.auroraTeal;font.pixelSize:14;font.weight:Font.DemiBold
                }
                Switch {
                    id:flag; objectName:"fieldFlag_"+row.key; visible:row.kind==="checkbox"
                    checked:row.kind==="checkbox"&&row.initial===true
                    Accessible.name:row.modelData.label
                    onToggled:fields.set(row.key,checked)
                }
            }
            TextField {
                id:single;objectName:"fieldText_"+row.key
                visible:row.kind==="text"||row.kind==="number"
                Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredHeight:38
                leftPadding:12;rightPadding:12;selectByMouse:true;maximumLength:2000
                text:String(row.initial??"");color:Theme.textPrimary;font.pixelSize:14
                placeholderText:row.kind==="number"?
                           (row.modelData.min>-1e12 && row.modelData.max<1e12? row.modelData.min+" – "+row.modelData.max:"填写数值"):"填写内容"
                placeholderTextColor:Theme.textMuted
                Accessible.name:row.modelData.label
                inputMethodHints:row.kind==="number"?Qt.ImhFormattedNumbersOnly:Qt.ImhNone
                background:Rectangle {color:"#0e1928";radius:9;border.color:row.invalid?Theme.ember:single.activeFocus?Theme.accent:"#425468"}
                onTextEdited:fields.set(row.key,text)
                onAccepted:if(!inputMethodComposing)fields.focusNext(row.index)
            }
            ScrollView {
                visible:row.kind==="textarea";Layout.fillWidth:true;Layout.preferredHeight:90;clip:true
                TextArea {
                    id:paragraph; objectName:"fieldArea_"+row.key
                    wrapMode:TextEdit.Wrap; color:Theme.textPrimary; textFormat:TextEdit.PlainText;selectByMouse:true
                    padding:10; text:String(row.initial??"");font.pixelSize:14
                    Accessible.name:row.modelData.label
                    background:Rectangle {color:"#8b0b1726";radius:9;border.color:paragraph.activeFocus?Theme.accent:"#476d88a3"}
                    onTextChanged:if(activeFocus && row.kind==="textarea")fields.set(row.key,text)
                }
            }
            Basic.ComboBox {
                id:select;objectName:"fieldSelect_"+row.key
                visible:row.kind==="select"; Layout.fillWidth:true; Layout.minimumWidth:0; Layout.preferredHeight:39
                model:row.modelData.options||[];currentIndex:model.indexOf(row.initial)
                Accessible.name:row.modelData.label
                contentItem:Text {
                    text:select.currentIndex<0?"请选择":select.currentText; textFormat:Text.PlainText
                    leftPadding:10;rightPadding:24;verticalAlignment:Text.AlignVCenter
                    color:select.currentIndex<0?Theme.textMuted:Theme.textPrimary;elide:Text.ElideRight;font.pixelSize:14
                }
                delegate:Basic.ItemDelegate {
                    required property string modelData
                    required property int index
                    width:select.width;highlighted:index===select.highlightedIndex
                    background:Rectangle {color:parent.highlighted?"#34557a":"#1b293d"}
                    contentItem:Text {text:modelData;color:Theme.textPrimary;textFormat:Text.PlainText;elide:Text.ElideRight;font.pixelSize:14}
                }
                indicator:Glyph {name:"chevron-down";ink:Theme.textSecondary;x:select.width-27;y:(select.height-height)/2;width:16;height:16}
                background:Rectangle {color:"#0e1928";radius:9;border.color:row.invalid?Theme.ember:select.activeFocus?Theme.accent:"#425468"}
                onActivated:fields.set(row.key,currentText)
            }
            Slider {
                id:slider; objectName:"fieldSlider_"+row.key
                visible:row.kind==="slider"; Layout.fillWidth:true;Layout.preferredHeight:26
                from:row.modelData.min??0; to:row.modelData.max??100
                stepSize:row.modelData.step??1; snapMode:Slider.SnapAlways
                value:row.kind==="slider"?Number(row.initial):0
                Accessible.name:row.modelData.label
                onMoved:fields.set(row.key,value)
                background:Rectangle {
                    x:slider.leftPadding;y:slider.topPadding+(slider.availableHeight-height)/2
                    width:slider.availableWidth;height:5;radius:3;color:"#3e5571"
                    Rectangle{width:parent.width*slider.visualPosition;height:5;radius:3;color:Theme.auroraTeal}
                }
            }
        }
    }
}
