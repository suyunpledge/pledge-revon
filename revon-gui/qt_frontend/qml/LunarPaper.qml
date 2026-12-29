import QtQuick
import "LunarOutlines.js" as Outline

// The neutral paper and the white fur have overlapping colour ranges.
// Reuse the measured silhouette at all display scales. The Canvas only
// changes when the exposed drawing changes, never on sub-frame movement.
Canvas {
    id: mask
    required property var sheet
    required property var rect
    required property int frame
    property bool filled:false
    onPainted:if (!filled && sheet.status===Image.Ready) filled=true
    antialiasing:true
    smooth:true
    onRectChanged: requestPaint()
    onCanvasSizeChanged: requestPaint()
    onAvailableChanged: if (available) requestPaint()
    onPaint: {
        if (sheet.status!==Image.Ready || !available) return
        const c=getContext("2d")
        const paths=Outline.bow[frame]
        c.clearRect(-1,-1,width+2,height+2)
        c.save()
        c.scale(width/rect.width,height/rect.height)
        c.beginPath()
        for (const loop of paths) {
            c.moveTo(loop[0],loop[1])
            for (let i=2;i<loop.length;i+=2) c.lineTo(loop[i],loop[i+1])
            c.closePath()
        }
        c.clip()
        c.drawImage(sheet,rect.x,rect.y,rect.width,rect.height,0,0,rect.width,rect.height)
        c.restore()
    }
}
