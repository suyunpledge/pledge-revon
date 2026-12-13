import QtQuick

Item {
    id: glyph
    property string name: "message-square"
    property color ink: Theme.textSecondary
    property bool emphasized: false
    property bool illustrated: false
    width: 18; height: 18

    // Match stroke weight to logical size. Only raster resolution follows DPI.
    readonly property real extent: Math.min(width, height)
    readonly property int opticalSize: extent <= 15 ? 14 : extent <= 20 ? 18 : 24
    Image {
        objectName: "glyphImage"
        anchors.centerIn: parent
        width: glyph.extent; height: width
        source: glyph.name && glyph.extent > 0
                ? controller.iconSource(glyph.name, glyph.ink.toString(), glyph.opticalSize,
                                        glyph.emphasized, glyph.illustrated)
                : ""
        readonly property int pixels: Math.max(1, Math.ceil(glyph.extent * Screen.devicePixelRatio * 2))
        sourceSize: Qt.size(pixels, pixels)
        fillMode: Image.PreserveAspectFit
        smooth: true
        mipmap: true
    }
}
