import QtQuick
import "AuroraKinetics.js" as K
import "AuroraLeg.js" as Leg
import "LunarLayers.js" as Art

AuroraOutfitCanvas {
    id: lunar
    objectName: "auroraLunar"

    // The pendant has its own hinge. Its cord follows the wearer but the
    // jade and silk move with a small delay as the brush changes direction.
    function tassel(c,x,y,swing) {
        c.save()
        c.translate(x,y)
        c.rotate(swing)
        c.translate(-638,-496)
        layerPart(c,Art.tassel)
        c.restore()
    }

    function brush(c,x,y,angle,tip,reverse) {
        c.save()
        c.translate(x,y)
        c.rotate(angle)
        if (reverse) c.scale(-1,1)
        c.translate(-1136,-422)
        layerPart(c,Art.rearBrush)
        // The reference includes a hanging tassel. Cover that narrow
        // section of fur when its silk cord swings out from under the knot.
        const thread=tip-.45*angle
        if (Math.abs(thread)>.03) {
            c.save()
            c.beginPath()
            c.moveTo(1118,520)
            c.lineTo(1126,520)
            c.lineTo(1134,575)
            c.lineTo(1107,575)
            c.closePath()
            c.clip()
            c.drawImage(texture,1164,522,30,64,1106,519,30,64)
            c.restore()
            tassel(c,1122,499,thread)
        }
        c.restore()
    }

    function frontTail(c,offset,closed) {
        if (actor && actor.action==="tail" && actor.animate) {
            const wag=K.brushAngles(actor.cellPhase)
            const stroke=(.19-wag.root)/1.55
            brush(c,248+167*stroke,438, .13-.91*stroke+.19*wag.mid, wag.tip,true)
        } else if (!closed) {
            c.save()
            c.translate(-offset,0)
            const drift=actor ? actor.bones.w+.23*actor.inertia.z : 0
            hinge(c,246,486,drift*.61)
            c.translate(250,486)
            c.scale(.99,.93)
            c.translate(-649,-461)
            layerPart(c,Art.sideBrush)
            c.restore()
        }
    }

    function frontLeg(c,mirror,shift,lean) {
        c.save()
        if (mirror) {
            c.translate(680,0)
            c.scale(-1,1)
        }
        hinge(c,308,678,lean)
        c.translate(0,-shift)
        layerPart(c,Art.frontLeg)
        c.restore()
    }

    function frontArms(c,left,raise,swing) {
        const sign=left ? 1 : -1
        c.save()
        if (raise===0) {
            hinge(c,338-62*sign,248,swing)
            layerPart(c,left ? Art.sleeve : Art.sleeveR)
        } else {
            // Shoulder and cuff have separate pivots. The cuffs can meet
            // in front of the coat without rotating the whole collar.
            c.translate(338-sign*73,248)
            c.rotate(sign*(.36-.25*raise)+swing)
            c.scale(sign,1)
            c.translate(-714,-246)
            c.save()
            c.beginPath()
            c.rect(654,197,109,156)
            c.clip()
            layerPart(c,Art.profileSleeve)
            c.restore()
            hinge(c,712,333,-2.66*raise)
            layerPart(c,Art.lowerSleeve)
        }
        c.restore()
    }

    function front(c,view) {
        const a=actor
        const turn=a ? (view===1 ? 1 : view===7 ? -1 : 0)+a.yaw*4/Math.PI : 0
        const sit=!!a && a.sitting
        const asleep=!!a && a.snoozing
        const t=a ? a.actionMs/1000 : 0
        const pat=!!a && a.action==="pat"
        const enthusiastic=pat && a.patLevel===3
        const time=enthusiastic ? 2.13 : 1.572
        const greet=!!a && a.action==="greet"
        const lift=pat && a.patLevel>=2 || greet ?
            (a.animate ? K.smooth((t-.08)/.34)*K.smooth(((greet?1.7:time)-t)/.36) : 1) : 0
        const lean=a ? a.bones.x+a.gripAngle : 0
        const blink=asleep || (a && a.sheet==="idle" && a.frameIndex===2)
        const closed=blink || (pat && lift>.28) || (greet && lift>.42)
        const beat=enthusiastic && a.animate ? .047*lift*Math.sin(12.3*t) : 0
        const left=Math.max(0,lift*(greet ? .82:.94)+beat)
        const right=Math.max(0,lift*(greet ? .82:.94)-beat)
        const swing=a ? a.inertia.w+(a.pet.held ? .27:0) : 0
        const dx=turn*17
        const tuck=asleep ? 222 : sit ? 64 : 0
        c.save()
        c.scale(1-.14*Math.abs(turn),1)
        c.translate(-339,-925+tuck)
        frontTail(c,dx,asleep)
        const kick=sit ? a.legSwing : 0
        if (!asleep) {
            frontLeg(c,false,tuck,(sit ? .24:0)+kick)
            frontLeg(c,true,tuck,(sit ? -.04:0)+kick*.65)
        }
        c.save()
        c.translate(0,a ? a.inertia.x*500 : 0)
        hinge(c,339,393,lean)
        layerPart(c,Art.hair)
        if (left<.40) frontArms(c,true,left,swing)
        if (right<.40) frontArms(c,false,right,-swing)
        c.save()
        c.translate(341,371)
        c.scale(asleep?1.1:1,asleep ? .64:sit ? .95:1)
        c.translate(-341,-371)
        layerPart(c,Art.frontSkirt)
        c.restore()
        layerPart(c,Art.bodice)
        c.save()
        hinge(c,383,403,(a ? a.inertia.z*.46 : 0)-lean)
        layerPart(c,Art.sash)
        c.restore()
        c.save()
        c.translate(dx,0)
        hinge(c,337,191,(a ? a.bones.y : 0)+beat-.17*asleep)
        layerPart(c,Art.face)
        if (a) smile(c,closed,pat || greet)
        c.save()
        hinge(c,399,142,a ? -.78*a.bones.y+.4*a.inertia.z : 0)
        layerPart(c,Art.fringe)
        c.restore()
        c.restore()
        if (left>=.40) frontArms(c,true,left,swing)
        if (right>=.40) frontArms(c,false,right,-swing)
        c.restore()
        if (asleep) brush(c,454,438,1.28,.12,false)
        c.restore()
    }

    function rear(c,view) {
        const q=view-4+actor.yaw*4/Math.PI
        c.save()
        c.scale(1-.15*Math.abs(q),1)
        c.translate(-1102,-925)
        layerPart(c,Art.backLeg)
        c.save()
        c.translate(2193,0)
        c.scale(-1,1)
        layerPart(c,Art.backLeg)
        c.restore()
        c.save()
        c.translate(1102,0)
        c.scale(.98,1)
        c.translate(-339,0)
        layerPart(c,Art.frontSkirt)
        c.restore()
        c.translate(-q*13,actor.inertia.x*420)
        layerPart(c,Art.rearApron)
        layerPart(c,Art.rearCoat)
        brush(c,1135,417,actor.bones.w*.64,-actor.inertia.z,false)
        c.restore()
    }

    function leg(c,joint,near) {
        c.save()
        c.scale(units,units)
        Leg.tights(c,joint,near)
        c.translate(joint.ax,joint.ay)
        c.rotate(joint.pitch)
        c.scale(1/units,1/units)
        c.translate(-711,-847)
        layerPart(c,Art.profileBoot)
        c.restore()
    }

    function skirt(c,pose) {
        const bend=Math.max(0,pose.far.kx,pose.near.kx)
        const gather=K.clamp((bend-11)/87,0,1)
        // At rest the hem hangs to the calf. The leading knee lifts the
        // front pleats while the waistband stays attached to the torso.
        c.save()
        c.translate(-6,-129)
        const pitch=pose.skirt-pose.lean*.58
        c.rotate(pitch-gather*.235)
        c.scale(1+.35*gather,1-.105*gather)
        c.translate(-727,-380)
        // The source sleeve hides the upper pleats. Carry the colours
        // through that region and retain the embroidered side hem below it.
        const shade=c.createLinearGradient(647,0,807,0)
        shade.addColorStop(0,"#681125")
        shade.addColorStop(.24,"#ab1e31")
        shade.addColorStop(.38,"#741020")
        shade.addColorStop(.64,"#b42032")
        shade.addColorStop(.87,"#7f1521")
        shade.addColorStop(1,"#b32538")
        c.beginPath()
        c.moveTo(685,352)
        c.lineTo(785,352)
        c.lineTo(815,555)
        c.lineTo(653,555)
        c.closePath()
        c.fillStyle=shade
        c.fill()
        c.strokeStyle="#641727"
        c.lineWidth=2.4
        for (let i=0;i<5;i++) {
            c.beginPath()
            c.moveTo(691+i*20,376)
            c.lineTo(662+i*32,546)
            c.stroke()
        }
        layerPart(c,Art.lowerHem)
        // Stitch the pleats across the part hidden by the original wrist.
        c.save()
        c.translate(761,402)
        c.scale(.47,1.02)
        c.translate(-339,-413)
        layerPart(c,Art.apron)
        c.restore()
        layerPart(c,Art.sideTrim)
        c.restore()
    }

    function arm(c,angle,elbow,far) {
        c.save()
        c.translate(far?21:-8,-261)
        c.rotate(angle*.83)
        if (far) c.scale(.96,.95)
        c.translate(-713,-248)
        c.save()
        c.beginPath()
        c.rect(656,205,107,137)
        c.clip()
        layerPart(c,Art.profileSleeve)
        c.restore()
        hinge(c,714,325,elbow*.87)
        layerPart(c,Art.lowerSleeve)
        c.restore()
    }
    function side(c,facing,p) {
        const moving=actor.articulated || actor.sheet==="poses"
        c.save()
        c.scale(facing,1)
        c.translate(0,-p.hip*units)
        // Rotate an uninterrupted rear silhouette away from the waist.
        // The side drawing is occluded by the skirt and must not be swung out.
        brush(c,-68,-85,p.tail*.87+.02,-p.tail*.18+p.hair,true)
        c.save()
        c.rotate(p.lean)
        arm(c,p.other,p.backElbow,true)
        c.restore()
        if (moving) {
            leg(c,p.far,false)
            leg(c,p.near,true)
        } else {
            c.save()
            c.translate(-720,-509)
            layerPart(c,Art.profileLeg)
            layerPart(c,Art.profileBoot)
            c.restore()
        }
        c.rotate(p.lean)
        skirt(c,p)
        c.save()
        c.translate(-720,-509)
        c.save()
        c.translate(733,315)
        c.scale(1.22,1.20)
        c.translate(-338,-314)
        layerPart(c,Art.innerCoat)
        c.restore()
        layerPart(c,Art.profileBlouse)
        c.save()
        hinge(c,793,376,-p.lean*.45+p.skirt)
        layerPart(c,Art.rightOrnament)
        c.restore()
        c.save()
        hinge(c,734,192,p.head)
        layerPart(c,Art.profileHair)
        if (facing<0) {
            c.save()
            c.translate(684,125)
            c.scale(-1,1)
            c.translate(-389,-121)
            layerPart(c,Art.clip)
            hinge(c,398,139,-p.head)
            layerPart(c,Art.fringe)
            c.restore()
        }
        c.restore()
        c.restore()
        arm(c,p.arm,p.elbow,false)
        c.restore()
    }
    onRenderPose: (c,view) => {
        if (!actor) front(c,0)
        else if (actor.articulated && actor.skeleton) side(c,actor.heading,actor.skeleton)
        else if (actor.sheet==="poses" && actor.frameIndex===5) side(c,1,K.jump(202))
        else if (view===2 || view===6) side(c,view===2?1:-1,K.jump(0))
        else if (view>=3 && view<=5) rear(c,view)
        else front(c,view)
    }
}
