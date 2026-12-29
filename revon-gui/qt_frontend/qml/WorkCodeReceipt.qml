import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: card
    required property var entry
    required property var material
    property bool expanded: false
    property bool showReport: false
    readonly property bool running: !entry.finished
    readonly property color accent: running ? "#8fcdff" : entry.succeeded ? "#80e1bd" : "#ffc885"
    implicitHeight: body.implicitHeight + 24
    height: visible ? implicitHeight : 0

    GlassSurface {
        anchors.fill: parent; material: card.material; radius: 15; tint: "#30243b50"
        emphasis: card.running ? 0.35 : 0
    }
    ColumnLayout {
        id: body
        anchors.left: parent.left; anchors.right: parent.right; anchors.top:parent.top
        anchors.margins:12; spacing:7
        RowLayout {
            Layout.fillWidth:true; spacing:9
            Glyph { name:card.entry.reviewing?"shield":"code-xml"; width:18; height:18; ink:card.accent }
            Text {
                text:card.entry.reviewing ? "审查转交 · Code" : "后台 Code"
                color:Theme.textPrimary; font.pixelSize:14; font.weight:Font.DemiBold
            }
            Text {
                Layout.fillWidth:true; elide: Text.ElideMiddle
                text:(card.entry.models || []).map(m => m.split(" · ").slice(0,2).join(" · ")).join("   /   ")
                textFormat:Text.PlainText; color:Theme.textMuted; font.pixelSize:12
            }
            BusyIndicator { visible: card.running; running:visible; Layout.preferredWidth:18; Layout.preferredHeight:18 }
            Text { text:card.entry.status || ""; color:card.accent; font.pixelSize:12; font.weight:Font.DemiBold; textFormat:Text.PlainText }
            GlassButton {
                objectName:"showWorkCodePlan"; material:card.material; quiet:true; glyph:card.expanded?"chevron-up":"chevron-down"
                text:(card.entry.steps || []).length+" 步"; tip:card.expanded?"收起计划":"查看执行计划和验收条件"
                Layout.preferredHeight:28; onClicked:card.expanded=!card.expanded
            }
        }
        Text { Layout.fillWidth:true; text:card.entry.objective || ""; wrapMode:Text.Wrap; font.pixelSize:13; textFormat:Text.PlainText
               color:Theme.textSecondary; maximumLineCount:card.expanded?200:2; elide:Text.ElideRight }
        Text { Layout.fillWidth:true; visible:card.running && !!text; text:card.entry.stage || ""
               elide:Text.ElideRight; color:card.accent; textFormat:Text.PlainText; font.pixelSize:12 }
        ColumnLayout {
            visible:card.expanded; Layout.fillWidth:true; spacing:6
            Rectangle { Layout.fillWidth:true; implicitHeight:1; color:Theme.divider }
            GlassButton {
                objectName:"showCodeReviewReport"; material:card.material; quiet:true
                visible:!!card.entry.report; glyph:card.showReport?"chevron-up":"chevron-down"
                text:card.showReport?"收起审查报告":"查看审查报告"; Layout.preferredHeight:30
                onClicked:card.showReport=!card.showReport
            }
            TextEdit {
                objectName:"codeReviewReport"; Layout.fillWidth:true
                visible:!!card.entry.report && card.showReport
                text:visible ? card.entry.report : ""; textFormat:TextEdit.PlainText
                readOnly:true; selectByMouse:true; wrapMode:TextEdit.Wrap
                color:Theme.textPrimary; font.pixelSize:13
            }
            Repeater {
                model:card.expanded ? [ ["前端", card.entry.frontend || ""], ["后端", card.entry.backend || ""] ] : []
                RowLayout {
                    required property var modelData
                    visible:!!modelData[1]; Layout.fillWidth:true; spacing:8
                    Text { Layout.alignment:Qt.AlignTop; text:parent.modelData[0]; font.pixelSize:12
                           font.weight:Font.DemiBold; color:text==="前端"?"#90c4fb":"#8cdacf" }
                    Text { text:parent.modelData[1]; Layout.fillWidth:true; font.pixelSize:13; wrapMode:Text.Wrap
                           color:Theme.textPrimary; textFormat:Text.PlainText }
                }
            }
            Repeater {
                model:card.expanded ? (card.entry.steps || []) : []
                RowLayout {
                    required property string modelData
                    required property int index
                    Layout.fillWidth:true; spacing:8
                    Text { Layout.alignment:Qt.AlignTop; text:(parent.index+1).toString().padStart(2,"0"); font.pixelSize:12; font.weight:Font.DemiBold; color:"#90c4fb" }
                    Text { text:parent.modelData; Layout.fillWidth:true; font.pixelSize:13; wrapMode:Text.Wrap; color:Theme.textPrimary; textFormat:Text.PlainText }
                }
            }
            Text { Layout.topMargin:4; text:"验收条件"; font.pixelSize:12; font.weight:Font.DemiBold; color:Theme.textMuted }
            Text { text:(card.entry.checks || []).join("\n"); Layout.fillWidth:true; wrapMode:Text.Wrap; textFormat:Text.PlainText; color:Theme.textSecondary; font.pixelSize:13 }
            TextEdit {
                Layout.topMargin:4; Layout.fillWidth:true; visible:!!text
                text:String(card.entry.detail || "").replace(/\*\*([^\n*]+)\*\*/g,"$1"); textFormat:TextEdit.PlainText; selectByMouse:true; readOnly:true
                wrapMode:TextEdit.Wrap; color:Theme.textSecondary; font.pixelSize:13
            }
        }
    }
}
