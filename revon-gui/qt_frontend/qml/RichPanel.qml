import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Dialogs

Popup {
    id: panel
    required property var material
    property var file: ({})
    property string problem:""
    property bool cardsPage:false
    objectName:"richGallery"
    parent:Overlay.overlay; anchors.centerIn:parent
    width:Math.min(parent.width-36,1420);height:parent.height-36
    modal:true;focus:true;padding:14;closePolicy:Popup.CloseOnEscape
    background: Rectangle {radius:19;color:"#101925";border.color:"#465d7a"}
    Overlay.modal: Rectangle {color:"#9b030811"}
    function reset(){
        cardsPage=false
        if(file.token)messageRenderer.release(file.token)
        file=({})
        problem=""
    }
    function loadFile(url){
        const result=messageRenderer.importLocal(url)
        if(result.error){problem=result.error;if(!visible)open();return}
        reset()
        file=result
        if(!visible)open()
    }
    function browse(){choose.open()}
    onClosed:reset()
    FileDialog {
        id:choose;fileMode:FileDialog.OpenFile; title:"在本机预览，不发送到对话"
        nameFilters:["支持的文件 (*.md *.markdown *.html *.htm *.js *.css *.ts *.py *.cpp *.json *.geojson *.svg *.mmd *.mermaid *.tex *.txt *.xml *.pdf *.glb *.gltf *.obj *.stl *.zip *.wav *.ogg *.flac *.m4a *.mp3 *.mp4 *.webm *.mov *.m4v *.ogv *.png *.jpg *.jpeg *.webp)","所有文件 (*)"]
        onAccepted:panel.loadFile(selectedFile)
    }
    contentItem: ColumnLayout {
        spacing:6
        RowLayout {
            Layout.fillWidth:true
            Text {text:panel.file.name||"Revon · 本地预览";leftPadding:9;color:Theme.textPrimary;font.pixelSize:16;font.weight:Font.DemiBold;Layout.fillWidth:true;elide:Text.ElideMiddle;textFormat:Text.PlainText}
            GlassButton {objectName:"richHome";material:panel.material;text:"示例";glyph:"grid-2x2";onClicked:{panel.reset();if(port.item)port.item.render()}}
            GlassButton {
                objectName:"cardLibrary";material:panel.material;text:"对话卡片";glyph:"blocks";selected:panel.cardsPage
                onClicked:{panel.reset();panel.cardsPage=true}
            }
            GlassButton {objectName:"richImport";material:panel.material;text:"打开本机文件";glyph:"folder-open";selected:true;onClicked:panel.browse()}
            GlassButton {objectName:"richClose";material:panel.material;glyph:"x";tip:"关闭";onClicked:panel.close()}
        }
        Text {visible:!!panel.problem;Layout.fillWidth:true;color:Theme.ember;text:panel.problem;textFormat:Text.PlainText}
        Loader {
            id:port; active:panel.visible && !panel.file.native && !panel.cardsPage;visible:active; Layout.fillHeight:true;Layout.fillWidth:true
            sourceComponent:RichSurface {
                material:panel.material;gallery:!panel.file.token;stage:true;localFile:panel.file
                onFileRequest:panel.browse()
                onDismissed:panel.close()
            }
        }
        Loader {
            active:panel.visible && panel.cardsPage;visible:active;Layout.fillHeight:true;Layout.fillWidth:true
            sourceComponent:CardLibrary {host:panel}
        }
        Loader {
            active:panel.visible && !!panel.file.native;visible:active;Layout.fillHeight:true;Layout.fillWidth:true
            sourceComponent:RichMovie {localFile:panel.file.native||"";material:panel.material}
        }
    }
}
