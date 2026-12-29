import QtQuick
import QtQuick.Window
import "LunarActions.js" as Actions

// The origin of a strip is its contact point on the desktop. Decode one
// shared immutable sheet, then select frames entirely inside the scene graph.
Item {
    id: strip
    required property string actionKey
    required property string source
    property int loop:0
    property int direction:-1
    property real distance:196
    property var boards:({})
    property int frame: 0
    property real elapsed: 0
    property bool still: false
    property real fitHeight: 0
    readonly property var spec: Actions.clips[actionKey]
    readonly property var tile: puppet ? null : Actions.frame(actionKey,frame)
    readonly property real ratio: (fitHeight || spec.height)/spec.sourceHeight
    readonly property bool decoded: atlas.status===Image.Ready
    // A loaded PNG does not imply that a clipped Canvas has a texture yet.
    // Keep the previous costume visible until the first valid paint completes.
    readonly property bool ready:puppet ? !!doll.item?.filled :
        decoded && (paper ? !!cutout.item?.filled : gpu || !!renderer.item?.filled)
    readonly property bool failed:puppet ? !!doll.item?.failed : atlas.status===Image.Error
    readonly property bool puppet:actionKey==="drop" || actionKey==="lantern"
    readonly property bool paper:spec.matte===1
    readonly property bool gpu: GraphicsInfo.api!==GraphicsInfo.Software
    readonly property vector4d movement: still || puppet ? Qt.vector4d(0,0,0,0) :
        Actions.motion(actionKey,frame,elapsed)

    Image {
        id: atlas
        visible:false
        source:strip.puppet ? "" : strip.source
        asynchronous:true
        cache:true
    }
    Loader {
        id:doll
        active:strip.puppet
        sourceComponent:LunarChibi {strip:doll.parent}
    }
    Loader {
        id: cutout
        active:strip.paper && strip.decoded
        visible:!strip.gpu
        x:renderer.x; y:renderer.y
        width:Math.round(renderer.width*2)
        height:Math.round(renderer.height*2)
        scale:.5; transformOrigin:Item.TopLeft
        sourceComponent:LunarPaper {
            sheet:atlas
            rect:strip.tile.rect
            frame:strip.frame
        }
    }
    Loader {
        id: renderer
        active:strip.decoded && !strip.puppet && (strip.gpu || !strip.paper)
        x:strip.tile ? -strip.tile.cx*strip.ratio : 0
        y:strip.tile ? -strip.tile.sole*strip.ratio : 0
        width:strip.tile ? strip.tile.rect.width*strip.ratio : 0
        height:strip.tile ? strip.tile.rect.height*strip.ratio : 0
        sourceComponent:strip.gpu ? shader : cpu
    }
    Component {
        id: shader
        ShaderEffect {
            property var atlasTexture: strip.paper ? cutout.item : atlas
            property vector4d region: {
                if (strip.paper) return Qt.vector4d(0,0,1,1)
                const rect=strip.tile.rect
                const w=Math.max(1,atlas.sourceSize.width)
                const h=Math.max(1,atlas.sourceSize.height)
                return Qt.vector4d(rect.x/w,rect.y/h,rect.width/w,rect.height/h)
            }
            property vector4d effects:Qt.vector4d(strip.spec.matte,0,0,0)
            property vector4d joints:strip.movement
            mesh: GridMesh { resolution: strip.still ? Qt.size(1,1) : Qt.size(36,46) }
            vertexShader:"../shaders/aurora_festival.vert.qsb"
            fragmentShader:"../shaders/aurora_festival.frag.qsb"
        }
    }
    Component {
        id: cpu
        Canvas {
            id: raster
            property bool filled:false
            onPainted:if (strip.decoded && !filled) filled=true
            antialiasing:true
            smooth:true
            readonly property var tile:strip.tile
            onTileChanged:requestPaint()
            onCanvasSizeChanged:requestPaint()
            onPaint:{
                if (!strip.decoded || !available || width<=0 || height<=0) return
                const c=getContext("2d"), rect=tile.rect
                c.clearRect(-1,-1,width+2,height+2)
                c.drawImage(atlas,rect.x,rect.y,rect.width,rect.height,0,0,width,height)
                const d=Screen.devicePixelRatio
                const img=c.getImageData(0,0,Math.round(width*d),Math.round(height*d))
                const pixels=img.data
                const paper=strip.spec.matte
                const base=paper===3?145:59
                const top=paper===3?240:225
                for (let i=3;i<pixels.length;i+=4) {
                    const alpha=pixels[i]
                    pixels[i]=alpha>=top?255:alpha<=base?0:255*Actions.smoothStep((alpha-base)/(top-base))
                }
                c.clearRect(-1,-1,width+2,height+2)
                c.save()
                c.scale(width/img.width,height/img.height)
                c.putImageData(img,0,0,0,0,img.width,img.height)
                c.restore()
            }
        }
    }
}
