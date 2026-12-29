import QtQuick
import QtQuick.Dialogs
import QtCore

FileDialog {
    id: dialog
    property string sourceKind: "file"
    property string reference: ""
    property string payload: ""
    property string filename: "下载.txt"
    signal finished(bool success)
    fileMode:FileDialog.SaveFile
    title:"另存为 · "+filename
    defaultSuffix:filename.split(".").pop()
    nameFilters:["文件 (*."+defaultSuffix+")"]
    function choose(kind,name,text) {
        sourceKind=kind;reference=name;payload=text
        filename=name.split("/").pop()
        const root=StandardPaths.writableLocation(StandardPaths.DownloadLocation)
        if(root)selectedFile=Qt.resolvedUrl("file:///"+root.replace(/\\/g,"/")+"/"+encodeURIComponent(filename))
        open()
    }
    onAccepted: {
        const ok=controller.cards.save(selectedFile,sourceKind,reference,payload)
        payload=""
        finished(ok)
    }
    onRejected:payload=""
}
