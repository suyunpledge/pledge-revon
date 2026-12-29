import QtQuick
import QtQuick.Window
import "AuroraMini.js" as Mini

// The caller locates this zero-sized item's origin on the floor.
Item {
    id: skin
    required property var textures
    property var holiday: null
    property bool realGrab: false
    property var rendered: null
    readonly property bool ready: !winter || (gpu ? !!rendered : !!engine.item?.ready)
    readonly property var drawing: winter && gpu && rendered ? rendered : holiday
    property string nextSheet: ""
    readonly property bool winter: !!holiday
    readonly property string winterSource: winter ? textures[holiday.name] || "" : ""
    property int group:2
    property int cell:0
    property vector4d joint: Qt.vector4d(0,0,0,0)
    property real tipAngle:0
    property vector4d contact:Qt.vector4d(0,0,0,0)
    property real standing:148
    readonly property bool face:group===6
    readonly property var box: winter ? drawing.box : Mini.rect(group,Math.min(cell,group<2||group===6?7:8))
    readonly property real ratio:standing/box[6]
    readonly property bool gpu:GraphicsInfo.api!==GraphicsInfo.Software

    Loader {
        id: engine
        x:-skin.box[4]*skin.ratio; y:-skin.box[5]*skin.ratio
        // On software Qt draws a Canvas in logical pixels. Paint the tile
        // at display density so tiny cuffs, eyelashes and the pin stay legible.
        readonly property real density:skin.winter && !skin.gpu ? Math.min(2,Screen.devicePixelRatio) : 1
        transformOrigin:Item.TopLeft
        scale:1/density
        width:Math.round(skin.box[2]*skin.ratio*density)
        height:Math.round(skin.box[3]*skin.ratio*density)
        sourceComponent:skin.gpu?hardware:raster
    }
    Component {
        id:hardware
        Item {
            Image {id: board; visible:false; source:skin.textures.overview||""; cache:false}
            Image {id: faces; visible:false; source:skin.textures.reactions||""; cache:false}
            // Each requested sheet has a stable provider for this gesture.
            // Loading another sheet into the active Image would decode it on
            // the GUI thread again, even if the previous URL was preloaded.
            id:book
            component Sheet: Image {
                id:page
                required property string key
                readonly property bool needed:skin.winter &&
                    (skin.holiday.name===key || skin.nextSheet===key ||
                     (skin.realGrab && (key==="fall" || key==="fall_alt")))
                visible:false
                cache:false
                asynchronous:true
                function acquire() {
                    if (needed && status===Image.Null) source=skin.textures[key] || ""
                }
                onNeededChanged:acquire()
                Component.onCompleted:acquire()
                Connections {
                    target:skin
                    function onWinterChanged() { if (!skin.winter) page.source="" }
                }
            }
            Sheet {id:walkLeft;key:"left"}
            Sheet {id:walkRight;key:"right"}
            Sheet {id:pickup;key:"pickup"}
            Sheet {id:struggle;key:"struggle"}
            Sheet {id:fall;key:"fall"}
            Sheet {id:drift;key:"fall_alt"}
            Sheet {id:land;key:"land"}
            readonly property var provider:({left:walkLeft,right:walkRight,pickup:pickup,
                                             struggle:struggle,fall:fall,fall_alt:drift,land:land})
            readonly property var frameReady:skin.winter &&
                provider[skin.holiday.name]?.status===Image.Ready ? skin.holiday : null
            onFrameReadyChanged: {
                if (frameReady || !skin.winter) skin.rendered=frameReady
            }
            ShaderEffect {
                id: surface
                objectName:"chibiSurface"
                anchors.fill:parent
                property var atlas:skin.winter ? book.provider[skin.drawing.name] : skin.face ? faces : board
                property vector4d region: {
                    const b=skin.box
                    const w=Math.max(1,atlas.sourceSize.width)
                    const h=Math.max(1,atlas.sourceSize.height)
                    return Qt.vector4d(b[0]/w,b[1]/h,b[2]/w,b[3]/h)
                }
                property vector4d rig: {
                    const b=skin.box
                    return Qt.vector4d(b[2]/b[6],b[3]/b[6],b[4]/b[6],b[5]/b[6])
                }
                property vector4d joint:skin.joint
                property vector4d contact:skin.contact
                property vector4d dyn: {
                    const heightFactor=skin.group===5?[1,.88,.66,.79,.87,.92,.94,.99,1][skin.cell]:1
                    // A value above 1.5 selects RGBA coverage. The fractional
                    // part preserves independent knee and ear heights on impact.
                    const mode=skin.winter ? 1+skin.drawing.compression : skin.face ? 2 : heightFactor
                    return Qt.vector4d(skin.tipAngle,skin.box[7],mode,skin.standing)
                }
                mesh:GridMesh { resolution: Qt.size(40,52) }
                vertexShader:"../shaders/aurora_mini.vert.qsb"
                fragmentShader:"../shaders/aurora_mini.frag.qsb"
            }
        }
    }
    Component {
        id:raster
        Canvas {
            id: pixels
            property bool ready:false
            objectName:"chibiRaster"
            smooth:true
            antialiasing:true
            readonly property string tex:skin.winter ? skin.winterSource :
                                         skin.face ? skin.textures.reactions||"" : skin.textures.overview||""
            readonly property var b:skin.box
            function prepare() {
                if (!available || !tex) return
                if (!isImageLoaded(tex) && !isImageLoading(tex)) loadImage(tex)
                if (isImageLoaded(tex)) { ready=true; requestPaint() }
            }
            function warm() {
                const url=skin.textures[skin.nextSheet]
                if (available && url && !isImageLoaded(url) && !isImageLoading(url)) loadImage(url)
            }
            Connections {
                target:skin
                function onNextSheetChanged() { pixels.warm() }
            }
            onAvailableChanged: {prepare(); warm()}
            onTexChanged:prepare()
            onImageLoaded: { if (isImageLoaded(tex)) ready=true; requestPaint() }
            onBChanged:requestPaint()
            onCanvasSizeChanged:requestPaint()
            Component.onCompleted:prepare()
            // Software mode keeps the sprite animation and root spring. Only
            // decode a tile on a pose change, never for each physics step.
            onPaint: {
                if (!tex || !isImageLoaded(tex) || width<1 || height<1) return
                ready=true
                const ctx=getContext("2d")
                ctx.clearRect(-1,-1,width+2,height+2)
                ctx.drawImage(tex,b[0],b[1],b[2],b[3],0,0,width,height)
                const dpr=Screen.devicePixelRatio
                if (skin.winter) {
                    // The holiday boards use real alpha. Suppress the faint
                    // outer matte with native Qt compositing on software too.
                    ctx.save()
                    ctx.globalCompositeOperation="destination-in"
                    for (let pass=0;pass<2;pass++)
                        ctx.drawImage(tex,b[0],b[1],b[2],b[3],0,0,width,height)
                    ctx.restore()
                    const mask=ctx.getImageData(0,0,Math.round(width*dpr),Math.round(height*dpr))
                    ctx.drawImage(mask,0,0,width,height)
                    return
                }
                const im=ctx.getImageData(0,0,Math.round(width*dpr),Math.round(height*dpr))
                const p=im.data,face=skin.face
                for (let i=0;i<p.length;i+=4) {
                    if (p[i+3]<22) {p[i+3]=0;continue}
                    const d=face?p[i+3]:Math.max(Math.abs(p[i]-37),Math.abs(p[i+1]-51),Math.abs(p[i+2]-84))
                    let f=face?(d-28)/199:(d-3)/12
                    if (f<1) p[i+3]=f<=0?0:255*f*f*(3-2*f)
                    else p[i+3]=255
                }
                ctx.clearRect(-1,-1,width+2,height+2)
                ctx.save()
                ctx.scale(width/im.width,height/im.height)
                ctx.putImageData(im,0,0,0,0,im.width,im.height)
                ctx.restore()
            }
        }
    }
}
