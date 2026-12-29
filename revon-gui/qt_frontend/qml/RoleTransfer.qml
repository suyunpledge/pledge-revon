import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: card
    required property var request
    readonly property bool waiting: request.state==="pending"
    readonly property bool accepted: request.state==="accepted"
    readonly property bool work: request.mode==="work"
    readonly property bool moving: request.fromMode==="chat" && work
    readonly property var symbols: ({writer:"pencil",office:"file-text",office_work:"file-text",work:"mode-work",scientist:"flask-conical",tutor:"book-open",
        modeler:"box",fullstack:"code",reviewer:"shield",researcher:"search",butler:"calendar"})
    objectName:"roleTransfer"
    implicitHeight: content.implicitHeight+(waiting?32:14)
    radius:waiting?17:11
    color:waiting?"#fa132132":"#bc132132"
    border.color:waiting?"#597497":"#304861"
    function choose(approve) {
        if(waiting)controller.answerRole(request.session,request.id,approve)
    }
    ColumnLayout {
        id:content
        x:card.waiting?18:12;y:card.waiting?16:7
        width:parent.width-2*x;spacing:11
        RowLayout {
            Layout.fillWidth:true;spacing:9
            Glyph {
                name:card.symbols[card.request.role]||"bot";illustrated:card.waiting
                width:card.waiting?25:17;height:width;ink:card.accepted?Theme.auroraTeal:Theme.textSecondary
            }
            Text {
                objectName:"roleTransferTitle"
                Layout.fillWidth:true;Layout.minimumWidth:0
                text:card.waiting?(card.moving?"建议转到 Work · ":"建议转入")+card.request.name:
                     card.accepted?(card.moving?"已转到 Work · ":"已转入")+card.request.name:
                     card.request.state==="declined"?(card.moving?"已留在 Chat":"已保留通用助手"):"已取消转交"
                color:card.waiting?Theme.textPrimary:card.accepted?Theme.auroraTeal:Theme.textSecondary
                font.pixelSize:card.waiting?17:13;font.weight:Font.DemiBold;wrapMode:Text.Wrap;textFormat:Text.PlainText
            }
            Text {text:card.moving?"Chat  →  Work":card.work?"Work":"Chat";visible:card.waiting||card.accepted
                  color:card.moving?Theme.ember:Theme.textSecondary;font.pixelSize:13}
        }
        Text {
            objectName:"roleTransferReason";visible:card.waiting;Layout.fillWidth:true;Layout.minimumWidth:0
            text:card.request.reason||"";textFormat:Text.PlainText;wrapMode:Text.Wrap;lineHeight:1.2
            color:Theme.textBody;font.pixelSize:15
        }
        Rectangle {
            visible:card.waiting;Layout.fillWidth:true;implicitHeight:capabilities.implicitHeight+18
            radius:10;color:"#0d1929"
            Text {id:capabilities;x:12;y:9;width:parent.width-24;text:card.request.detail||"";textFormat:Text.PlainText
                  wrapMode:Text.Wrap;lineHeight:1.15;color:Theme.textSecondary;font.pixelSize:13}
        }
        Text {
            visible:card.waiting;Layout.fillWidth:true;Layout.minimumWidth:0
            text:"仅切换当前会话，沿用原问题和附件。工具开关、文件和命令审批仍然有效。"
            wrapMode:Text.Wrap;color:Theme.textMuted;font.pixelSize:13
        }
        RowLayout {
            Layout.fillWidth:true;visible:card.waiting;spacing:8
            Item {Layout.fillWidth:true}
            CardAction {objectName:"declineRole";text:card.moving?"留在 Chat":"保留通用助手";onClicked:card.choose(false)}
            CardAction {objectName:"approveRole";text:card.moving?"同意转到 Work":"同意转入并继续";primary:true;onClicked:card.choose(true)}
        }
    }
}
