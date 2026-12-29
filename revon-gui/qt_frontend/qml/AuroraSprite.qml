import QtQuick
import QtQuick.Window
import "AuroraFrames.js" as Frames

// The pet uses the supplied sheets as immutable textures. The sampling rect
// follows the feet in each drawing, never the edge of a rectangular grid.
Item {
    id: sprite
    required property var atlasUrls
    property string sheet: "idle"
    property int cell: 0
    property vector4d joints: Qt.vector4d(0,0,0,0)
    property vector4d dynamics: Qt.vector4d(0,0,0,0)
    property vector4d follow: Qt.vector4d(0,0,0,0)
    readonly property bool accelerated: GraphicsInfo.api !== GraphicsInfo.Software
    property int touchLevel: 0
    readonly property bool touchPose: Frames.isPat(sheet)
    property int preload: 0
    // Start decoding one tap ahead. Release all three sheets once the
    // final pose (including the Q transition) has left the screen.
    function releaseTouch() {
        if (!touchLevel && !touchPose) preload=0
    }
    onTouchLevelChanged: {
        if (touchLevel) preload=Math.max(preload,touchLevel)
        else Qt.callLater(releaseTouch)
    }
    onTouchPoseChanged: if (!touchPose && preload && !touchLevel) Qt.callLater(releaseTouch)
    readonly property bool waiting: accelerated && touchPose && (!engine.item || !engine.item.ready)
    readonly property var coords: waiting ? Frames.rect("idle",2) : Frames.rect(sheet, cell)
    readonly property real ratio: (height - 10) / coords[6]
    readonly property int paperId: sheet === "views" ? 1 : sheet === "poses" ? 2 : 0
    readonly property real sole: height - 4

    Item {
        id: regionItem
        x: Math.round(sprite.width / 2 + (sprite.coords[0] - sprite.coords[4]) * sprite.ratio)
        y: Math.round(sprite.sole + (sprite.coords[1] - sprite.coords[5]) * sprite.ratio)
        width: Math.round((sprite.coords[2]-sprite.coords[0])*sprite.ratio)
        height: Math.round((sprite.coords[3]-sprite.coords[1])*sprite.ratio)
        Loader {
            id: engine
            objectName: "auroraRenderer"
            anchors.fill: parent
            sourceComponent: sprite.accelerated ? hardware : software
        }
    }

    Component {
        id: hardware
        Item {
            readonly property var sheets: ({idle: idleSheet, steps: stepSheet, views: turns, leap: leaps, poses: poses,
                                             pat_soft: soft, pat_cheer: cheer, pat_laugh: laugh})
            readonly property var selected: sheets[sprite.sheet] || idleSheet
            readonly property bool ready: selected.status===Image.Ready
            component TouchSheet: Image {
                required property string key
                required property int anticipate
                visible:false
                asynchronous:true
                cache:false
                source:sprite.preload>=anticipate || sprite.sheet===key ? (sprite.atlasUrls[key] || "") : ""
            }
            TouchSheet { id: soft; key:"pat_soft"; anticipate:1 }
            TouchSheet { id: cheer; key:"pat_cheer"; anticipate:2 }
            TouchSheet { id: laugh; key:"pat_laugh"; anticipate:2 }
            // Whole-sheet textures live only as long as the snow fox is on screen.
            Image { id: idleSheet; visible:false; source: sprite.atlasUrls.idle || "" }
            Image { id: stepSheet; visible:false; source: sprite.atlasUrls.steps || "" }
            Image { id: turns; visible:false; source: sprite.atlasUrls.views || "" }
            Image { id: leaps; visible:false; source: sprite.atlasUrls.leap || "" }
            Image { id: poses; visible:false; source: sprite.atlasUrls.poses || "" }
            ShaderEffect {
                anchors.fill: parent
                objectName: "auroraSample"
                property var atlas: sprite.waiting ? idleSheet : parent.selected
                property vector4d region: {
                    const b=sprite.coords
                    const w=Math.max(1,atlas.sourceSize.width), h=Math.max(1,atlas.sourceSize.height)
                    return Qt.vector4d(b[0]/w,b[1]/h,(b[2]-b[0])/w,(b[3]-b[1])/h)
                }
                property real paper: sprite.paperId
                property real pose: sprite.cell
                property vector4d anatomy: {
                    const b=sprite.coords
                    return Qt.vector4d((b[2]-b[0])/b[6], (b[3]-b[1])/b[6],
                                       (b[4]-b[0])/b[6], (b[5]-b[1])/b[6])
                }
                property vector4d joints:sprite.joints
                property vector4d follow:sprite.follow
                property vector4d dynamics:sprite.dynamics
                mesh:GridMesh { resolution:Qt.size(40,60) }
                vertexShader:"../shaders/aurora_sprite.vert.qsb"
                fragmentShader: "../shaders/aurora_sprite.frag.qsb"
            }
        }
    }

    // CPU-only Qt Quick backend. Update on a new pose, not on position or
    // scale changes. Skip the GPU texture branch entirely on this path.
    Component {
        id: software
        Canvas {
            id: raster
            objectName: "auroraRaster"
            readonly property string pixels: sprite.atlasUrls[sprite.sheet] || ""
            readonly property var box: sprite.coords
            function acquire() {
                if (!available || !pixels) return
                if (!isImageLoaded(pixels) && !isImageLoading(pixels)) loadImage(pixels)
                else requestPaint()
            }
            function warmSheets() {
                if (!available) return
                const names=["pat_soft","pat_cheer","pat_laugh"]
                for (let i=0;i<names.length;i++) {
                    const url=sprite.atlasUrls[names[i]]
                    if (!url) continue
                    if (sprite.preload>=(i===0?1:2)) {
                        if (!isImageLoaded(url) && !isImageLoading(url)) loadImage(url)
                    } else if (!sprite.preload && isImageLoaded(url)) unloadImage(url)
                }
            }
            Connections {
                target:sprite
                function onPreloadChanged() { raster.warmSheets() }
            }
            onAvailableChanged: { acquire(); warmSheets() }
            onPixelsChanged: acquire()
            onImageLoaded: requestPaint()
            onBoxChanged: requestPaint()
            onCanvasSizeChanged: requestPaint()
            Component.onCompleted: acquire()
            onPaint: {
                if (!isImageLoaded(pixels) || width < 1 || height < 1) return
                const ctx = getContext("2d")
                ctx.clearRect(0,0,width,height)
                const dpr=Screen.devicePixelRatio
                ctx.drawImage(pixels,box[0],box[1],box[2]-box[0],box[3]-box[1],0,0,width,height)
                if (sprite.touchPose) {
                    // These three transparent sheets have virtually binary
                    // coverage plus a faint halo. Cube coverage in the native
                    // compositor, keeping the source colours premultiplied.
                    ctx.save()
                    ctx.globalCompositeOperation="destination-in"
                    for (let i=0;i<2;i++)
                        ctx.drawImage(pixels,box[0],box[1],box[2]-box[0],box[3]-box[1],0,0,width,height)
                    ctx.restore()
                    // Re-composite the cleaned coverage so interior fabric is
                    // opaque without resurrecting the low-alpha background.
                    const mask=ctx.getImageData(0,0,Math.round(width*dpr),Math.round(height*dpr))
                    ctx.drawImage(mask,0,0,width,height)
                    return
                }
                const tile = ctx.getImageData(0,0,Math.round(width*dpr),Math.round(height*dpr))
                const px = tile.data, paper = sprite.paperId
                const r = paper === 1 ? 228 : 225, g = paper === 1 ? 238 : 237
                for (let i=0; i<px.length; i+=4) {
                    if (px[i+3] < 42 || (i/4)%tile.width>=tile.width-1 || i>=px.length-tile.width*4) {
                        px[i+3]=0
                        continue
                    }
                    const d = paper ? Math.max(Math.abs(px[i]-r), Math.abs(px[i+1]-g), Math.abs(px[i+2]-254)) : px[i+3]
                    const chroma = Math.abs((px[i+1]-px[i])-(g-r))
                    let f = paper ? (Math.max(d,chroma*1.65)-6)/7 : (d-60)/167
                    if (paper === 2) {
                        const x = box[0]+((i/4)%tile.width)*(box[2]-box[0])/tile.width
                        const y = box[1]+Math.floor((i/4)/tile.width)*(box[3]-box[1])/tile.height
                        const cut = Math.max(349,394-Math.max(0,y-820)*.58)
                        if ((sprite.cell===4 && x>cut) || (sprite.cell===5 && (x<cut || (y<830 && x>710)))) f=0
                        if (sprite.cell===5 && x>693 && y>927)
                            f=Math.min(f,Math.max((20-Math.hypot(x-716,y-960))/14, (953-y)/6))
                        if (sprite.cell===4 && x>203 && y>945 || sprite.cell===0 && x<193 && y>495) f=0
                        if (((y>490 && y<515) || y>953) && px[i+1]>px[i] && !(sprite.cell===5 && x>675))
                            f = Math.min(f,(d-25.5)/40.8)
                    }
                    px[i+3] = f<0 ? 0 : f>=1 ? 255 : 255*f*f*(3-2*f)
                }
                ctx.clearRect(-2,-2,width+4,height+4)
                ctx.save()
                ctx.scale(width/tile.width,height/tile.height)
                ctx.putImageData(tile,0,0,0,0,tile.width,tile.height)
                ctx.restore()
            }
        }
    }
}
