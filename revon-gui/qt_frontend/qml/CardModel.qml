import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: models
    required property var material
    readonly property var labels:({off:"默认",low:"轻量",medium:"标准",high:"深入",xhigh:"超高",max:"极限",contemplate:"沉思"})
    readonly property bool allowed:controller.canSelectModel && !controller.modelSwitching
    spacing:9
    Text {text:"当前模型";color:Theme.textSecondary;font.pixelSize:13}
    GlassButton {
        id:picker;objectName:"modelCardPicker";material:models.material;Layout.fillWidth:true;Layout.minimumWidth:0
        enabled:models.allowed && controller.models.length>0
        leftAligned:true;glyph:"box";illustrated:true
        text:controller.modelSwitching?"切换中…":(controller.routeTitles[controller.model]||controller.model||"暂无模型")
        maximumTextWidth:width-76
        onClicked:menu.open()
        Glyph {name:"chevron-down";anchors.right:parent.right;anchors.rightMargin:12;anchors.verticalCenter:parent.verticalCenter}
        Popup {
            id:menu; width:picker.width; height:Math.min(236,controller.models.length*40+18)
            y:picker.mapToItem(Overlay.overlay,0,picker.height).y+height>Overlay.overlay.height?-height-5:picker.height+5
            padding:8;focus:true;modal:true
            background:Rectangle{color:Theme.overlayCard;border.color:"#496584";radius:12}
            contentItem:AppListView {
                id:choices;clip:true;model:controller.models
                delegate:GlassButton {
                    required property string modelData
                    required property int index
                    objectName:"modelCardItem_"+index
                    width:choices.rowWidth; height:40; material:models.material; quiet:true;leftAligned:true
                    text:(controller.routeTitles[modelData]||modelData)+(controller.routeProviders[modelData]?" · "+controller.routeProviders[modelData]:"")
                    maximumTextWidth:width-25;selected:controller.model===modelData
                    enabled:models.allowed
                    onClicked:{controller.setModel(modelData);menu.close()}
                }
            }
        }
    }
    RowLayout {
        Layout.fillWidth:true
        Text {text:"温度";font.pixelSize:13;color:Theme.textSecondary}
        Slider {
            id:heat;objectName:"modelCardTemp";Layout.fillWidth:true
            from:0;to:2;stepSize:0.05;snapMode:Slider.SnapAlways;enabled:models.allowed
            value:controller.temperature;onMoved:controller.setCardTemperature(value)
            Accessible.name:"模型温度"
        }
        Text {text:controller.temperature.toFixed(2);color:Theme.auroraTeal;font.pixelSize:13}
    }
    Flow {
        Layout.fillWidth:true;spacing:5
        Repeater {
            model:controller.reasoningLevels
            GlassButton {
                required property string modelData
                objectName:"modelEffort_"+modelData
                material:models.material;height:31;embedded:true
                text:models.labels[modelData]||modelData;selected:controller.reasoning===modelData
                enabled:models.allowed;onClicked:controller.setReasoning(modelData)
            }
        }
    }
    Text {Layout.fillWidth:true;wrapMode:Text.Wrap;color:Theme.textMuted;font.pixelSize:12
        text:models.allowed?"温度用于后续请求，切换托管模型时会采用对应配置。":"任务进行中，完成后可切换模型与参数。"}
}
