import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: library
    required property var host
    property int selected:0
    readonly property var entries: [
        ["selection","选择","请用一张可多选、可补充答案的卡片确认我的偏好，等我提交再继续。"],
        ["form","参数表单","用交互表单收集主题、时间和难度，等我填好再制定计划。"],
        ["approval","授权",""],
        ["progress","执行进度","分阶段处理这项任务，随进展更新同一张进度卡。"],
        ["todo","任务清单","请做一张我可以自己勾选的任务清单。"],
        ["diff","修改对比","请先用差异卡展示修改前后，等我决定是否采用方案。"],
        ["chart","数据图表","把这些数据做成可以切换图例、悬浮和缩放的图表卡片。"],
        ["calculator","实时试算","让我拖动圆的半径，同时看到面积的变化和曲线。"],
        ["file","文件","把结果整理成一个可预览、可另存的 Markdown 文件卡片。"],
        ["model","模型","请展示当前模型的设置卡片。"],
        ["agent","子 Agent",""],
        ["artifact","交互应用","用可运行的交互应用卡片制作一个离线计算器。"]
    ]
    readonly property var entry:entries[selected]
    spacing:20
    AppListView {
        id:list;Layout.preferredWidth:Math.min(211,library.width*.245);Layout.fillHeight:true
        model:library.entries;clip:true;spacing:5
        delegate:GlassButton {
            required property int index
            required property var modelData
            objectName:"libraryChoice_"+modelData[0]
            material:library.host.material;width:list.rowWidth;height:40
            text:modelData[1];selected:index===library.selected;quiet:!selected;leftAligned:true;rail:true
            onClicked:library.selected=index
        }
    }
    Flickable {
        id:scroll;Layout.fillWidth:true;Layout.fillHeight:true;clip:true
        contentWidth:width;contentHeight:inside.implicitHeight+16;boundsBehavior:Flickable.StopAtBounds
        ScrollBar.vertical:AppScrollBar{}
        Column {
            id:inside
            width:Math.min(scroll.width-16,850);spacing:13
            Text {text:"对话卡片";font.pixelSize:22;font.weight:Font.DemiBold;color:Theme.textPrimary}
            Text {text:"示例只供体验。可把请求加入输入框，让当前模型按任务制作卡片。"
                   font.pixelSize:14;color:Theme.textSecondary;width:parent.width;wrapMode:Text.Wrap}
            Loader {
                id:preview;width:parent.width
                sourceComponent: ConversationCard {
                    material:library.host.material;demo:true
                    card:controller.cards.example(library.entry[0])
                    onLeavePreview:library.host.close()
                    onPreviewRequested:url=>{if(url.toString())library.host.loadFile(url)}
                    onScrollRequested:delta=>{scroll.contentY=Math.max(0,Math.min(scroll.contentHeight-scroll.height,scroll.contentY+delta))}
                }
            }
            GlassButton {
                material:library.host.material; visible:!!library.entry[2];glyph:"sparkles";text:"将示例请求加入输入框";selected:true
                enabled:!controller.busy;onClicked:{
                    controller.draft=controller.draft.trim() ? controller.draft+"\n"+library.entry[2] : library.entry[2]
                    library.host.close()
                }
            }
        }
    }
    onSelectedChanged:{scroll.contentY=0;preview.active=false;preview.active=true}
}
