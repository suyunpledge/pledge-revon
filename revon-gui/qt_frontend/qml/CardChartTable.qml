import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: sheet
    required property string source
    property int page: 0
    readonly property var dataPage: controller.cards.chartPage(source,page)
    readonly property bool multi: dataPage.groups>1
    readonly property real gutter: width<430 ? 12 : 24
    spacing: 3
    onSourceChanged: page=0
    RowLayout {
        Layout.fillWidth: true
        Layout.bottomMargin: 5
        Text {
            Layout.fillWidth:true; Layout.minimumWidth:0; font.pixelSize:13;color:Theme.textSecondary
            text:sheet.multi?"原始数据":sheet.dataPage.name||"原始数据";elide:Text.ElideRight;textFormat:Text.PlainText
        }
        Text {visible:!!sheet.dataPage.total;text:"共 "+sheet.dataPage.total+" 条";color:Theme.textSecondary;font.pixelSize:13}
        CardAction {id:copyAction;small:true;text:"复制 JSON";objectName:"copyChartData";onClicked:{controller.copyText(sheet.source);text="已复制";restore.restart()}
            Timer {id:restore;interval:1400;onTriggered:copyAction.text="复制 JSON"}
        }
    }
    Rectangle {Layout.fillWidth:true;implicitHeight:1;color:Theme.divider}
    Repeater {
        model:sheet.dataPage.rows || []
        Rectangle {
            id: entry
            required property var modelData
            required property int index
            Layout.fillWidth:true;Layout.minimumWidth:0;implicitHeight:Math.max(36,line.implicitHeight+10)
            radius:7;color:hot.hovered?"#20334b":index%2===0?"#121e2f":"#1b293b"
            HoverHandler {id:hot}
            RowLayout {
                id:line
                anchors.verticalCenter:parent.verticalCenter; x:10;width:parent.width-20; spacing:sheet.gutter
                Text {text:String(sheet.dataPage.first+entry.index);font.pixelSize:12;color:Theme.textMuted;Layout.preferredWidth:30}
                Text {
                    text:entry.modelData.group;visible:sheet.multi;textFormat:Text.PlainText
                    font.pixelSize:13;color:Theme.textSecondary
                    Layout.preferredWidth:Math.min(176,sheet.width*.23);wrapMode:Text.Wrap
                }
                Text {
                    text:entry.modelData.label;textFormat:Text.PlainText;Layout.fillWidth:true;Layout.minimumWidth:0
                    font.pixelSize:14;color:Theme.textBody;wrapMode:Text.Wrap
                }
                TextEdit {
                    objectName:"chartCell_"+entry.index
                    Layout.preferredWidth:Math.min(285,sheet.width*.35);Layout.minimumWidth:0
                    text:entry.modelData.value;readOnly:true;selectByMouse:true;textFormat:TextEdit.PlainText
                    horizontalAlignment:TextEdit.AlignRight;font.pixelSize:14;color:Theme.auroraTeal
                    wrapMode:TextEdit.Wrap;Accessible.name:entry.modelData.label+" "+text
                }
            }
        }
    }
    TextArea {
        visible:!sheet.dataPage.total; Layout.fillWidth:true;Layout.maximumHeight:166
        text:visible?sheet.source.slice(0,700):"";readOnly:true;textFormat:TextEdit.PlainText
        selectByMouse:true;clip:true;wrapMode:TextEdit.Wrap;color:Theme.textBody;background:null
    }
    RowLayout {
        visible:sheet.dataPage.more || sheet.dataPage.page>0;Layout.fillWidth:true;Layout.topMargin:6
        Text {Layout.fillWidth:true;font.pixelSize:13;color:Theme.textMuted
              text:sheet.dataPage.first+" – "+(sheet.dataPage.first+(sheet.dataPage.rows?.length||0)-1)}
        CardAction {objectName:"chartPrev";text:"上一页";small:true;enabled:sheet.dataPage.page>0;onClicked:sheet.page=sheet.dataPage.page-1}
        CardAction {objectName:"chartNext";text:"下一页";small:true;enabled:sheet.dataPage.more;onClicked:sheet.page=sheet.dataPage.page+1}
    }
}
