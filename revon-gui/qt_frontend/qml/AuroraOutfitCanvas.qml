import QtQuick
import "AuroraCutout.js" as Cutout

// Bone coordinates use 893 drawing pixels per standing height. The settings
// thumbnail and the animated window sample exactly the same drawing.
Canvas {
    id: sheet
    signal renderPose(var context, int view)
    required property var actor
    required property string texture
    readonly property real scaleToDesk: (actor ? actor.height-10 : height/2-6)/893
    readonly property real units: 893/459
    property bool loaded: false
    readonly property bool ready: loaded && available
    antialiasing: true
    smooth: true
    // Preserve the pin, fur and gold thread at desktop icon sizes.
    transformOrigin: Item.TopLeft
    scale: .5
    function acquire() {
        if (!available || !texture) return
        if (!isImageLoaded(texture) && !isImageLoading(texture)) loadImage(texture)
        loaded=isImageLoaded(texture)
        if (loaded) requestPaint()
    }
    onAvailableChanged: acquire()
    onTextureChanged: { loaded=false; acquire() }
    onImageLoaded: { loaded=isImageLoaded(texture); requestPaint() }
    onVisibleChanged: if (visible) acquire()
    Component.onCompleted: acquire()

    // Repaint on the companion's clock. Paused and reduced-motion holds have
    // no second update loop, even when the pet is above a high-refresh screen.
    Connections {
        target: sheet.actor
        function onActionChanged() { sheet.requestPaint() }
        function onSheetChanged() { sheet.requestPaint() }
        function onFrameIndexChanged() { sheet.requestPaint() }
        function onActionMsChanged() { sheet.requestPaint() }
        function onBonesChanged() { sheet.requestPaint() }
        function onLegSwingChanged() { sheet.requestPaint() }
        function onGripAngleChanged() { sheet.requestPaint() }
    }

    function layerPart(c,part) {
        Cutout.draw(c,texture,part)
    }
    function hinge(c,x,y,angle) {
        c.translate(x,y)
        c.rotate(angle)
        c.translate(-x,-y)
    }
    function smile(c,closed,cheeks) {
        if (!closed && !cheeks) return
        for (let sign of [-1,1]) {
            c.save()
            c.translate(336+sign*20,149)
            if (sign>0) c.scale(-1,1)
            if (closed) {
                // Close each lid under the fringe. Both brows and the
                // ringed hair pin belong to the original face layer.
                const skin=c.createLinearGradient(0,-12,0,13)
                skin.addColorStop(0,"#f7d4d4")
                skin.addColorStop(.48,"#ffe4df")
                skin.addColorStop(1,"#ffe9e2")
                c.fillStyle=skin
                c.beginPath()
                c.moveTo(-17,-4)
                c.quadraticCurveTo(-4,-14,11,-7)
                c.lineTo(15,0)
                c.quadraticCurveTo(13,15,0,12)
                c.quadraticCurveTo(-10,12,-12,6)
                c.closePath()
                c.fill()
                c.fillStyle="#452842"
                c.beginPath()
                c.moveTo(-14,0)
                if (cheeks) {
                    c.quadraticCurveTo(-2,-6,11,3)
                    c.quadraticCurveTo(-1,-1,-9,5)
                } else {
                    c.quadraticCurveTo(-3,5,11,2)
                    c.quadraticCurveTo(-5,10,-14,0)
                }
                c.fill()
            }
            if (cheeks) {
                const blush=c.createRadialGradient(-2,13,0,-2,13,12)
                blush.addColorStop(0,"#aaff8794")
                blush.addColorStop(1,"#00ff8794")
                c.fillStyle=blush
                c.fillRect(-15,6,26,14)
            }
            c.restore()
        }
        if (actor.snoozing) {
            // Relax the open smile as she dozes off.
            const chin=c.createLinearGradient(0,168,0,185)
            chin.addColorStop(0,"#ffeae4")
            chin.addColorStop(1,"#ffe0db")
            c.fillStyle=chin
            c.beginPath()
            c.ellipse(323,167,28,18)
            c.fill()
            c.beginPath()
            c.moveTo(332,176)
            c.quadraticCurveTo(337,178,342,176)
            c.lineWidth=1.6
            c.strokeStyle="#ad6571"
            c.stroke()
        }
    }

    onPaint: {
        if (!ready) return
        // The pop scales the last rendered outfit until the little fox takes
        // over. Keep the actual shoulders and mittens from the last head tap.
        if (actor && actor.mini.phase==="shrink" && actor.mini.fromPose) return
        const c=getContext("2d"), a=actor
        c.clearRect(-2,-2,canvasSize.width+4,canvasSize.height+4)
        c.save()
        c.scale(2,2)
        if (a) c.translate(width/4+a.remainder,height/2-4-(a.articulated ? 0 : a.rise))
        else c.translate(width/4,height/2-3)
        c.scale(scaleToDesk,scaleToDesk)
        const view=a && a.sheet==="views" ? a.frameIndex : 0
        renderPose(c,view)
        c.restore()
    }
}
