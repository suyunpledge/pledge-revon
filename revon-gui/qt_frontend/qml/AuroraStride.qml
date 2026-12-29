import QtQuick
import "AuroraKinetics.js" as K
import "AuroraLeg.js" as Leg

// Articulated full-size profile. All pivots are in the original 459-unit
// character space. The same draw list runs on both Qt Quick backends.
Canvas {
    id: stage
    objectName: "auroraStride"
    required property string atlas
    property var pose: null
    property int facing: 1
    property real subpixel: 0
    readonly property bool ready: available && loaded && !!atlas
    property bool loaded: false
    antialiasing: true
    smooth: true
    layer.enabled: GraphicsInfo.api !== GraphicsInfo.Software
    layer.effect: ShaderEffect {
        property var source
        fragmentShader: "../shaders/aurora_stride.frag.qsb"
    }
    function load() {
        if (!available || !atlas) return
        if (!isImageLoaded(atlas) && !isImageLoading(atlas)) loadImage(atlas)
        // A sheet warmed by the static sprite may finish synchronously.
        loaded=isImageLoaded(atlas)
        if (loaded && pose) requestPaint()
    }
    onAvailableChanged: load()
    onAtlasChanged: { loaded=false; load() }
    onImageLoaded: {loaded=isImageLoaded(atlas);requestPaint()}
    Component.onCompleted: load()
    onPoseChanged: if (ready && pose) requestPaint()
    onVisibleChanged: if (visible) load()

    function piece(c,x,y,w,h) {
        c.drawImage(atlas,x,y,w,h,x,y,w,h)
    }
    function tail(c,angle) {
        c.save()
        c.translate(-34,-11)
        c.rotate(angle)
        c.translate(-580,-245)
        c.beginPath()
        c.moveTo(459,220);c.lineTo(566,225);c.lineTo(590,250)
        c.lineTo(587,271);c.quadraticCurveTo(565,293,578,321)
        c.lineTo(582,354);c.lineTo(566,361);c.lineTo(548,378)
        c.lineTo(529,392);c.lineTo(459,401);c.closePath();c.clip()
        piece(c,459,220,135,181)
        c.restore()
    }
    function leg(c,joint,near) {
        c.save()
        Leg.tights(c,joint,near)
        // Ankle and outsole have their own orientation during the swing.
        c.translate(joint.ax,joint.ay);c.rotate(joint.pitch);c.translate(-615,-429)
        piece(c,593,410,75,60)
        c.restore()
    }
    function skirt(c,angle) {
        c.save()
        c.rotate(angle);c.translate(-259,-254)
        c.beginPath()
        c.moveTo(208,264);c.lineTo(220,236);c.lineTo(298,236);c.lineTo(310,264)
        c.quadraticCurveTo(261,274,208,264);c.closePath();c.clip()
        piece(c,207,235,104,37)
        c.restore()
    }
    function coat(c) {
        // Back panel and hem remain behind the moving sleeve.
        c.save()
        c.translate(-615,-254)
        c.beginPath()
        c.moveTo(594,122);c.lineTo(631,122);c.lineTo(657,160)
        c.lineTo(664,237);c.quadraticCurveTo(622,259,556,236)
        c.bezierCurveTo(560,218,580,189,580,172)
        c.quadraticCurveTo(590,161,594,122);c.closePath()
        const fabric=c.createLinearGradient(564,173,648,205)
        fabric.addColorStop(0,"#8d83ba");fabric.addColorStop(.54,"#d1c3e8");fabric.addColorStop(1,"#faf3ff")
        c.fillStyle=fabric;c.fill()
        c.strokeStyle="#534e7b";c.lineWidth=1.6;c.stroke()
        c.clip()
        c.beginPath();c.moveTo(570,212);c.bezierCurveTo(578,186,594,174,608,170)
        c.quadraticCurveTo(593,192,592,222);c.closePath()
        c.fillStyle="#56efebff";c.fill()
        const trim=c.createLinearGradient(552,218,614,239)
        trim.addColorStop(0,"#8588c5");trim.addColorStop(.46,"#9de8e0");trim.addColorStop(1,"#a69ae5")
        c.beginPath();c.moveTo(550,217);c.bezierCurveTo(575,200,592,245,621,226)
        c.lineTo(625,244);c.bezierCurveTo(587,256,580,218,550,231)
        c.closePath();c.fillStyle=trim;c.fill()
        c.beginPath();c.moveTo(554,216);c.quadraticCurveTo(575,215,601,237)
        c.quadraticCurveTo(582,232,554,217);c.fillStyle="#83b2f5ed";c.fill()
        c.beginPath();c.moveTo(621,110);c.lineTo(669,110);c.lineTo(669,255)
        c.lineTo(598,255);c.lineTo(604,206);c.lineTo(621,178);c.closePath();c.clip()
        c.drawImage(atlas,240,110,72,145,596,110,72,145)
        c.restore()
    }
    function head(c,sign,angle,hair) {
        c.save()
        c.translate(0,-141);c.rotate(angle)
        // The left profile carries the hair pin. Do not mirror that drawing.
        if (sign<0) c.scale(-1,1)
        c.translate(sign>0?-615:-565,sign>0?-113:-616)
        if (sign<0) { c.translate(1180,503);c.scale(-1,1) }
        c.save()
        c.translate(583,109);c.rotate(hair);c.translate(-583,-109)
        c.beginPath();c.moveTo(491,62);c.lineTo(576,62);c.lineTo(591,149)
        c.lineTo(572,206);c.lineTo(490,222);c.closePath();c.clip()
        if (sign<0) { c.translate(1180,-503);c.scale(-1,1);piece(c,580,560,120,179) }
        else piece(c,488,55,112,170)
        c.restore()
        c.beginPath()
        c.moveTo(521,4);c.lineTo(678,4);c.lineTo(678,173);c.lineTo(647,175)
        c.lineTo(630,155);c.lineTo(607,150);c.lineTo(581,166)
        c.lineTo(573,162);c.lineTo(564,171);c.lineTo(554,155);c.lineTo(542,130)
        c.lineTo(541,114);c.lineTo(531,99);c.closePath();c.clip()
        if (sign<0) { c.translate(1180,-503);c.scale(-1,1);piece(c,497,506,170,176) }
        else piece(c,517,3,166,179)
        c.restore()
    }
    function arm(c,rotation,bend,front) {
        c.save()
        c.translate(front?-7:10,front?-105:-108)
        if (!front) c.scale(.975,.93)
        c.rotate(rotation)
        // Hinge the cuff and hand below the upper sleeve, where the seam is.
        c.save()
        c.translate(0,31);c.rotate(bend);c.translate(-606,-180)
        c.beginPath()
        c.moveTo(586,163);c.lineTo(622,164);c.lineTo(625,193)
        c.bezierCurveTo(626,210,645,230,620,240)
        c.lineTo(620,248);c.lineTo(618,248)
        c.quadraticCurveTo(621,268,613,276)
        c.quadraticCurveTo(596,278,597,250)
        c.lineTo(595,248);c.lineTo(594,240)
        c.quadraticCurveTo(566,237,586,184);c.closePath();c.clip()
        piece(c,573,161,64,117);c.restore()
        c.translate(-606,-149)
        c.beginPath()
        c.moveTo(581,184)
        c.bezierCurveTo(584,151,593,123,611,131)
        c.quadraticCurveTo(631,136,624,168)
        c.quadraticCurveTo(599,178,583,188);c.closePath();c.clip()
        piece(c,578,125,56,66)
        c.restore()
    }
    onPaint: {
        if (!ready || !pose) return
        const c=getContext("2d"), p=pose
        c.clearRect(-1,-1,width+2,height+2)
        c.save()
        c.translate(width*.5+subpixel,height-4)
        c.scale(facing*K.scale,K.scale)
        c.translate(0,-p.hip)
        tail(c,p.tail)
        c.save()
        c.rotate(p.lean)
        arm(c,p.other,p.backElbow,false)
        c.restore()
        leg(c,p.far,false)
        leg(c,p.near,true)
        c.rotate(p.lean)
        skirt(c,p.skirt-p.lean*.64)
        coat(c)
        head(c,facing,p.head,p.hair)
        arm(c,p.arm,p.elbow,true)
        c.restore()
    }
}
