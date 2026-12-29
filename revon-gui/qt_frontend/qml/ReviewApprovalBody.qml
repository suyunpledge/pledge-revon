import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppScrollView {
    id: view
    required property var summary
    contentWidth: availableWidth
    clip:true
    ColumnLayout {
        width:Math.max(0,view.availableWidth-8); spacing:12
        RowLayout {
            Layout.fillWidth:true; spacing:8
            Glyph { name:"code-xml"; width:19; height:19; ink:"#9ac7ff" }
            Text { text:(view.summary["接收模型"] || []).join("  /  "); textFormat:Text.PlainText; Layout.fillWidth:true
                   wrapMode:Text.Wrap; font.pixelSize:14; font.weight:Font.DemiBold; color:"#c1defa" }
        }
        Text { Layout.fillWidth:true; textFormat:Text.PlainText; wrapMode:Text.WrapAnywhere; font.pixelSize:12
               color:Theme.textMuted; text:view.summary["项目"] || "" }
        Text { Layout.fillWidth:true; textFormat:Text.PlainText; wrapMode:Text.Wrap; font.pixelSize:13
               color:Theme.warningText; text:view.summary["只读限制"] || view.summary["操作"] || "" }
        Repeater {
            model:["审查报告","任务目标","执行步骤","验收条件","共享接口约定","选用技能"]
            ColumnLayout {
                id: block
                required property string modelData
                readonly property var value:view.summary[modelData]
                visible: !!value
                Layout.fillWidth:true; spacing:5
                Text { text:block.modelData; color:Theme.textSecondary; font.pixelSize:12; font.weight:Font.DemiBold }
                Rectangle {
                    Layout.fillWidth:true; implicitHeight:detail.contentHeight+24; color:"#6b091420"
                    radius:10; border.color:Theme.divider
                    TextEdit {
                        id:detail
                        x:12; y:12; width:parent.width-24
                        text:Array.isArray(block.value) ? block.value.map((s,i)=>(i+1)+".  "+s).join("\n") : String(block.value || "")
                        readOnly:true; selectByMouse:true; textFormat:TextEdit.PlainText
                        wrapMode:TextEdit.Wrap; color:Theme.textPrimary; font.pixelSize:14
                    }
                }
            }
        }
    }
}
