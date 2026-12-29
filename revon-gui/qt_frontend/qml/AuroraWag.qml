import QtQuick
import QtQuick.Window
import "AuroraRig.js" as Rig
import "AuroraKinetics.js" as K

// Two cached cutouts. Only the brush is articulated. It passes behind the
// legs, including the space between them. No per-frame canvas reads.
Item {
    id: wag
    objectName: "auroraWag"
    required property var atlasUrls
    required property real phase
    property var rig: Rig.standing
    readonly property bool ready: front.done && back.done
    readonly property bool gpu: GraphicsInfo.api !== GraphicsInfo.Software
    readonly property real ratio: (height - 10) / 474
    readonly property var angles: K.brushAngles(phase)

    component Cutout: Canvas {
        id: part
        required property string url
        required property var box
        required property bool fur
        property bool done: false
        width: Math.round(box[2]*wag.ratio)
        height: Math.round(box[3]*wag.ratio*(fur ? .965 : 1))
        antialiasing: true
        smooth: true
        function load() {
            done=false
            if (!available || !url) return
            if (isImageLoaded(url)) requestPaint()
            else if (!isImageLoading(url)) loadImage(url)
        }
        onAvailableChanged: load()
        onUrlChanged: load()
        onImageLoaded: requestPaint()
        onCanvasSizeChanged: requestPaint()
        onBoxChanged: requestPaint()
        Component.onCompleted: load()
        onPaint: {
            if (!url || !isImageLoaded(url)) return
            const c=getContext("2d"), b=box
            c.clearRect(-1,-1,width+2,height+2)
            c.save()
            c.scale(width/b[2],height/b[3])
            c.translate(-b[0],-b[1])
            c.beginPath()
            if (fur) wag.rig.clipBrush(c)
            else wag.rig.clipBody(c)
            c.clip()
            c.drawImage(url,b[0],b[1],b[2],b[3],b[0],b[1],b[2],b[3])
            c.restore()
            if (!wag.gpu) {
                // Match the normal software sprite's removal of studio bloom.
                const d=Screen.devicePixelRatio
                const tile=c.getImageData(0,0,Math.round(width*d),Math.round(height*d))
                const p=tile.data
                for(let i=3;i<p.length;i+=4) {
                    const a=Math.min(1,Math.max(0,(p[i]-60)/167))
                    p[i]=255*a*a*(3-2*a)
                }
                c.clearRect(-1,-1,width+2,height+2)
                c.save()
                c.scale(width/tile.width,height/tile.height)
                c.putImageData(tile,0,0,0,0,tile.width,tile.height)
                c.restore()
            }
        }
        onPainted: if (isImageLoaded(url)) done=true
        layer.enabled: wag.gpu
        layer.smooth: part.fur
        layer.effect: ShaderEffect {
            property var source
            property vector2d curl: part.fur ? Qt.vector2d(wag.angles.mid,wag.angles.tip) : Qt.vector2d(0,0)
            mesh: GridMesh { resolution: part.fur ? Qt.size(12,28) : Qt.size(1,1) }
            vertexShader:"../shaders/aurora_brush.vert.qsb"
            fragmentShader:"../shaders/aurora_brush.frag.qsb"
        }
    }
    Cutout {
        id: back
        objectName: "auroraBrush"
        fur:true
        url:wag.atlasUrls.leap || ""
        box:wag.rig.brush
        readonly property real rootX: (wag.rig.pivot[0]-box[0])*width/box[2]
        readonly property real rootY: (wag.rig.pivot[1]-box[1])*height/box[3]
        x:wag.width*.5+(wag.rig.mount[0]-wag.rig.feet[0])*wag.ratio-rootX
        y:wag.height-4+(wag.rig.mount[1]-wag.rig.feet[1])*wag.ratio-rootY
        transform: Rotation {
            origin.x:back.rootX; origin.y:back.rootY
            angle:wag.angles.root*180/Math.PI
        }
    }
    Cutout {
        id: front
        fur:false
        url:wag.atlasUrls.idle || ""
        box:wag.rig.body
        x:Math.round(wag.width*.5+(box[0]-wag.rig.feet[0])*wag.ratio)
        y:Math.round(wag.height-4+(box[1]-wag.rig.feet[1])*wag.ratio)
    }
}
