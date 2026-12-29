import QtQuick
import "AuroraKinetics.js" as K
import "AuroraLeg.js" as Leg
import "ChristmasLayers.js" as Art

AuroraOutfitCanvas {
    objectName: "auroraChristmas"
    function tail(c,x,y,angle,ribbon,mirror,stretch,frontBow) {
        c.save()
        c.translate(x,y)
        c.rotate(angle)
        c.scale(mirror ? -1 : 1,stretch)
        c.translate(-1137,-423)
        layerPart(c,Art.brush)
        c.restore()
        c.save()
        c.translate(x,y)
        c.rotate(angle*.3+ribbon)
        if (frontBow) {
            c.translate(-245,-481)
            layerPart(c,Art.frontBow)
        } else {
            if (mirror) c.scale(-1,1)
            c.translate(-1137,-423)
            layerPart(c,Art.tailBow)
        }
        c.restore()
    }

    function frontLeg(c,left,sit,tuck) {
        const pivot=left ? 309 : 371
        const sign=left ? 1 : -1
        c.save()
        if (sit) {
            // The seat carries the weight. Swing from the knees and preserve
            // the full length of the fur-lined boots.
            c.translate(pivot,501)
            c.rotate((left ? .29 : .055)+actor.legSwing*sign)
            c.translate(-pivot,left ? -602 : -577)
        } else {
            c.translate(pivot,494)
            c.rotate(tuck*.49)
            c.scale(1,1-tuck*.54)
            c.translate(-pivot,-494)
        }
        layerPart(c,left ? Art.stockingsLeft : Art.stockingsRight)
        c.restore()
    }
    function sleeve(c,left,angle,lift) {
        c.save()
        const side=left ? 1 : -1
        if (lift>0) {
            // Rotate the mitten around its elbow and bring it above the
            // cape only once the cuff has passed the white fur trim.
            c.translate(339-side*91,337+lift*24)
            c.rotate(side*(.46+3.08*lift)+angle)
            c.scale(side,1-.04*lift)
            c.translate(-711,-363)
            layerPart(c,Art.bentSleeve)
        } else {
            hinge(c,left?259:416,312,angle)
            layerPart(c,left ? Art.leftSleeve : Art.rightSleeve)
        }
        c.restore()
    }
    function front(c,view) {
        const a=actor, t=a.actionMs/1000
        const sit=a.sitting ? 1 : 0
        const tuck=a.snoozing ? 1 : 0
        const quarter=view===1 ? 1 : view===7 ? -1 : 0
        const turning=quarter+a.yaw*4/Math.PI
        const hold=a.pet.held ? 1 : 0
        const pat=a.action==="pat"
        const thrilled=pat && a.patLevel===3
        const duration=thrilled ? 2.13 : 1.572
        const hug=pat && a.patLevel>1 ?
                  (a.animate ? K.smooth((t-.12)/.40)*K.smooth((duration-t)/.38) : 1) : 0
        const wave=a.animate && a.action==="greet" ?
                   K.smooth(t/.27)*K.smooth((1.65-t)/.45) : 0
        const closed=tuck || (pat && (a.patLevel===1 ? a.frameIndex===2 : hug>.28))
                     || (a.sheet==="idle" && a.frameIndex===2)
        const hanging=hold*.51+sit*.092
        const tilt=a.bones.x+a.gripAngle+turning*.018
        const roll=a.bones.y+(thrilled && a.animate ? .11*hug*Math.sin(6.5*t) : 0)
        const bob=a.inertia.x*893
        const offset=turning*12
        const bounce=thrilled && a.animate ? .04*Math.sin(t*13) : 0
        const leftLift=Math.max(hug*(.95+bounce),wave*(.78+.087*Math.sin(t*14)))
        const rightLift=hug*(.95-bounce)

        c.save()
        c.scale(1-.14*Math.abs(turning),1)
        c.translate(-339,-925+sit*76+tuck*224)
        if (!tuck) {
            const wag=a.action==="tail" && a.animate ? K.brushAngles(a.cellPhase) : null
            if (wag) {
                const shift=(.19-wag.root)/1.55
                const sweep=-.95*shift+.36*wag.mid+.18*wag.tip
                tail(c,247+172*shift,479-27*shift,sweep,-sweep*.42,true,.872,true)
            } else {
                c.save()
                c.translate(-offset,0)
                hinge(c,246,479,a.bones.w*.57+.21*a.inertia.z)
                layerPart(c,Art.restingTail)
                c.restore()
            }
        }
        frontLeg(c,true,sit,tuck)
        frontLeg(c,false,sit,tuck)
        c.save()
        c.translate(0,bob)
        hinge(c,339,452,tilt)
        if (leftLift>0 || rightLift>0) {
            // Keep a shoulder beneath a raised forearm even at full extension.
            for (const side of [-1,1]) {
                if ((side<0 ? leftLift : rightLift)<=0) continue
                c.save()
                c.translate(339+side*89,298)
                c.scale(.86,.71)
                c.translate(-711,-316)
                c.beginPath()
                c.rect(650,310,118,121)
                c.clip()
                layerPart(c,Art.profileSleeve)
                c.restore()
            }
        }
        if (leftLift<.56) sleeve(c,true,a.inertia.w+hanging,leftLift)
        if (rightLift<.56) sleeve(c,false,-a.inertia.w-hanging,rightLift)
        layerPart(c,Art.skirt)
        layerPart(c,Art.cape)
        c.save()
        c.translate(offset,0)
        hinge(c,337,191,roll-.20*tuck)
        layerPart(c,Art.face)
        smile(c,closed,pat || a.action==="greet")
        c.restore()
        if (leftLift>=.56) sleeve(c,true,a.inertia.w,leftLift)
        if (rightLift>=.56) sleeve(c,false,-a.inertia.w,rightLift)
        c.restore()
        if (tuck) tail(c,445,431,1.30,.04,false,.77)
        c.restore()
    }
    function rear(c,view) {
        c.save()
        c.scale(1-.14*Math.abs(view-4+actor.yaw*4/Math.PI),1)
        c.translate(-1103,-925)
        layerPart(c,Art.rearLeg)
        c.save()
        c.translate(2200,0)
        c.scale(-1,1)
        layerPart(c,Art.rearLeg)
        c.restore()
        c.translate(view===3 ? 7 : view===5 ? -7 : 0,actor.inertia.x*450)
        layerPart(c,Art.rear)
        tail(c,1137,423,actor.bones.w*.55,-actor.inertia.z,false,1)
        c.restore()
    }
    function profileLeg(c,joint,near) {
        c.save()
        c.scale(units,units)
        Leg.tights(c,joint,near)
        c.translate(joint.ax,joint.ay)
        c.rotate(joint.pitch)
        c.scale(1/units,1/units)
        c.translate(-712,-847)
        layerPart(c,Art.boot)
        c.restore()
    }
    function sideArm(c,angle,bend,behind) {
        c.save()
        const raised=Math.abs(angle)>.8
        c.translate(behind?28:-8,-203)
        c.rotate(angle+.42*bend)
        if (behind) c.scale(.91,.96)
        if (raised) c.scale(1,1.21)
        c.translate(-711,raised ? -351 : -312)
        layerPart(c,raised ? Art.bentSleeve : Art.profileSleeve)
        c.restore()
    }
    function profile(c,sign,pose) {
        c.save()
        c.scale(sign,1)
        c.translate(0,-pose.hip*units)
        tail(c,-53,-86,pose.tail+.075,-pose.tail*.35,true,.98)
        c.save()
        c.rotate(pose.lean)
        sideArm(c,pose.other,pose.backElbow,true)
        c.restore()
        if (actor.articulated || actor.sheet==="poses") {
            profileLeg(c,pose.far,false)
            profileLeg(c,pose.near,true)
        } else {
            c.save()
            c.translate(-720,-509)
            layerPart(c,Art.sideLeg)
            layerPart(c,Art.boot)
            c.restore()
        }
        c.rotate(pose.lean)
        c.save()
        c.translate(8,-177)
        c.scale(1.49,1.95)
        c.translate(-339,-320)
        layerPart(c,Art.knit)
        c.restore()
        c.save()
        c.rotate(pose.skirt-.54*pose.lean)
        c.scale(.78,1)
        c.translate(-339,-503)
        layerPart(c,Art.skirt)
        c.restore()
        c.save()
        c.translate(-720,-509)
        layerPart(c,Art.sideBuckle)
        layerPart(c,Art.profileCape)
        hinge(c,728,195,pose.head)
        layerPart(c,Art.profileHead)
        if (sign<0) {
            c.translate(690,120)
            c.rotate(-.10)
            c.translate(-390,-120)
            layerPart(c,Art.pin)
        }
        c.restore()
        sideArm(c,pose.arm,pose.elbow,false)
        c.restore()
    }
    onRenderPose: (c,view) => {
        if (!actor) {
            c.translate(-339,-925)
            for (const piece of [Art.restingTail, Art.stockingsLeft, Art.stockingsRight,
                                 Art.leftSleeve, Art.rightSleeve, Art.skirt, Art.cape, Art.face])
                layerPart(c,piece)
        } else if (actor.articulated && actor.skeleton) profile(c,actor.heading,actor.skeleton)
        else if (actor.sheet==="poses" && actor.frameIndex===5) profile(c,1,K.jump(202))
        else if (view===2 || view===6) profile(c,view===2?1:-1,K.jump(0))
        else if (view>=3 && view<=5) rear(c,view)
        else front(c,view)
    }
}
