import QtQuick
import QtQuick.Controls

TextField {
    id: fld
    implicitHeight:36
    color:Theme.textPrimary
    font.pixelSize:14
    leftPadding:11;rightPadding:11
    selectByMouse:true
    placeholderTextColor:Theme.textMuted
    Accessible.name: placeholderText
    background:Rectangle {
        radius:9;color:"#0e1928"
        border.color:fld.activeFocus?Theme.auroraTeal:"#374b63"
    }
}
