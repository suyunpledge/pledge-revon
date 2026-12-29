import QtQuick
import QtQuick.Window

// Local receipt of a fully decoded pose. Change the source texture, crop
// and contact point together; a pending request keeps the previous frame.
Item {
    id:actor
    objectName:"lunarSprite"
    required property var boards
    required property var pose
    property var preload:[]
    property real standing:148
    property vector4d joints:Qt.vector4d(0,0,0,0)
    property real tip:0
    property vector4d contact:Qt.vector4d(0,0,0,0)
    readonly property bool gpu:GraphicsInfo.api!==GraphicsInfo.Software
    property var displayed:null
    readonly property var drawing:displayed?.pose || null
    readonly property bool ready:!!drawing && (gpu || !!raster.item?.filled)
    readonly property bool current:ready && drawing.sheet===pose?.sheet
    readonly property bool failed:!!pose && pages[pose.sheet]?.status===Image.Error
    readonly property var box:drawing?.box || [0,0,1,1,0,0,380,1,1]
    readonly property real ratio:standing/box[6]
    function present() {
        if (!pose || !pages) return
        const next=pages[pose.sheet]
        if (next?.status===Image.Ready) {
            displayed={pose:pose,page:next}
        }
    }
    onPoseChanged:present()
    Component.onCompleted:present()

    // A gesture retains only the requested motion and the next handoffs.
    // All pages are released with this item. No background animation clock.
    component Page: Image {
        id:page
        required property string key
        readonly property bool needed:actor.pose?.sheet===key || actor.preload.indexOf(key)>=0 ||
                                         actor.drawing?.sheet===key
        source:needed && actor.boards ? actor.boards[key] || "" : ""
        cache:true
        asynchronous:true
        visible:false
        onStatusChanged:if(status===Image.Ready && actor.pose?.sheet===key) actor.present()
    }
    Page {id:leftPage;key:"left"}
    Page {id:rightPage;key:"right"}
    Page {id:pickupPage;key:"pickup"}
    Page {id:kickPage;key:"kick"}
    Page {id:fallPage;key:"fall"}
    Page {id:landPage;key:"land"}
    Page {id:patPage;key:"pat"}
    Page {id:cheekPage;key:"cheek"}
    Page {id:swayPage;key:"sway"}
    Page {id:blinkPage;key:"blink"}
    Page {id:jumpPage;key:"jump"}
    readonly property var pages:({left:leftPage,right:rightPage,pickup:pickupPage,kick:kickPage,
        fall:fallPage,land:landPage,pat:patPage,cheek:cheekPage,sway:swayPage,blink:blinkPage,jump:jumpPage})
    Loader {
        id:raster
        active:!!actor.drawing
        x:-actor.box[4]*actor.ratio
        y:-actor.box[5]*actor.ratio
        width:actor.box[2]*actor.ratio
        height:actor.box[3]*actor.ratio
        sourceComponent:actor.gpu ? mesh : paper
    }
    Component {
        id:mesh
        ShaderEffect {
            property var atlas:actor.displayed?.page || null
            property vector4d region:{
                const b=actor.box
                const w=Math.max(1,atlas?.sourceSize.width || 1)
                const h=Math.max(1,atlas?.sourceSize.height || 1)
                return Qt.vector4d(b[0]/w,b[1]/h,b[2]/w,b[3]/h)
            }
            property vector4d rig:{
                const b=actor.box
                return Qt.vector4d(b[2]/b[6],b[3]/b[6],b[4]/b[6],b[5]/b[6])
            }
            property vector4d joint:actor.joints
            property vector4d contact:actor.contact
            property vector4d dyn:Qt.vector4d(actor.tip,actor.box[7],1+actor.box[8],actor.standing)
            mesh:GridMesh {resolution:Qt.size(40,52)}
            vertexShader:"../shaders/aurora_mini.vert.qsb"
            fragmentShader:"../shaders/aurora_mini.frag.qsb"
        }
    }
    Component {
        id:paper
        Canvas {
            id:pageCanvas
            property bool filled:false
            readonly property var frame:actor.displayed
            smooth:true
            antialiasing:true
            onAvailableChanged:if (available) requestPaint()
            onFrameChanged:requestPaint()
            onCanvasSizeChanged:requestPaint()
            onPainted:if (frame && !filled) filled=true
            onPaint:{
                if (!available || !frame || frame.page.status!==Image.Ready) return
                const c=getContext("2d"),b=frame.pose.box
                c.clearRect(-1,-1,width+2,height+2)
                c.save()
                c.drawImage(frame.page,b[0],b[1],b[2],b[3],0,0,width,height)
                c.globalCompositeOperation="destination-in"
                c.drawImage(frame.page,b[0],b[1],b[2],b[3],0,0,width,height)
                c.restore()
            }
        }
    }
}
