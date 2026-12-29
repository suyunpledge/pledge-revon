import QtQuick
import "AuroraAssets.js" as Art

Item {
    id: glyph
    property string name: "message-square"
    property color ink: Theme.textSecondary
    property bool emphasized: false
    property bool illustrated: false
    width: 18; height: 18

    readonly property string badge: Art.badge(name)
    readonly property var area: Art.regions[badge]
    // Match stroke weight to logical size. Only raster resolution follows DPI.
    readonly property real extent: Math.min(width, height)
    readonly property int opticalSize: extent <= 15 ? 14 : extent <= 20 ? 18 : 24
    Image {
        objectName: "glyphImage"
        anchors.centerIn: parent
        width: glyph.extent; height: width
        source: glyph.area ? "../office/brand/aurora-office.png"
                : glyph.name && glyph.extent > 0 ? controller.iconSource(glyph.name, glyph.ink.toString(), glyph.opticalSize,
                                        glyph.emphasized, glyph.illustrated)
                : ""
        readonly property int pixels: Math.max(1, Math.ceil(glyph.extent * Screen.devicePixelRatio * 2))
        sourceClipRect: glyph.area ? Qt.rect(glyph.area[0], glyph.area[1], glyph.area[2], glyph.area[3]) : Qt.rect(0,0,0,0)
        sourceSize: glyph.area ? Qt.size(-1,-1) : Qt.size(pixels, pixels)
        asynchronous: glyph.badge !== ""
        fillMode: Image.PreserveAspectFit
        smooth: true
        mipmap: true
    }
}
