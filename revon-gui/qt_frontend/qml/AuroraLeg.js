.pragma library
.import "AuroraKinetics.js" as K

// Both outfits share the same knee and ankle solution. Boots remain
// costume-specific and are drawn by the caller in ankle coordinates.
function tights(c, joint, near) {
    const x=joint.kx, y=joint.ky, ax=joint.ax, ay=joint.ay
    const ux=y/K.upper, uy=-x/K.upper
    const vx=(ay-y)/K.lower, vy=(x-ax)/K.lower
    const nx=(ux+vx)/Math.max(.27,1+ux*vx+uy*vy)
    const ny=(uy+vy)/Math.max(.27,1+ux*vx+uy*vy)
    const ix=x-17*nx, iy=y-17*ny
    // Taper the tights around the articulated knee. Both sides follow
    // the same bend, without separate polygons sliding apart at the joint.
    c.beginPath()
    c.moveTo(-31*ux,-31*uy-3)
    c.bezierCurveTo(ix*.35-21*ux,iy*.35-21*uy,ix+18*uy,iy-18*ux,ix+7*uy,iy-7*ux)
    c.quadraticCurveTo(ix,iy,ix-8*vy,iy+8*vx)
    c.bezierCurveTo(ix-29*vy-6*vx,iy+29*vx-6*vy,
                    ax-14*vx+16*vy,ay-14*vy-16*vx,ax-12*vx,ay-12*vy+6)
    c.lineTo(ax+12*vx,ay+12*vy+6)
    c.bezierCurveTo(ax+14*vx+21*vy,ay+14*vy-21*vx,x+20*vx-24*vy,y+20*vy+24*vx,
                    x+17*vx,y+17*vy)
    const tangent=(4*17/3)*Math.tan(Math.acos(K.clamp(ux*vx+uy*vy,-1,1))*.25)
    c.bezierCurveTo(x+17*vx+vy*tangent,y+17*vy-vx*tangent,
                    x+17*ux-uy*tangent,y+17*uy+ux*tangent,x+17*ux,y+17*uy)
    c.bezierCurveTo(x*.7+26*ux,y*.7+26*uy,x*.25+31*ux,y*.25+31*uy,31*ux,31*uy-3)
    c.closePath()
    const shade=c.createLinearGradient(0,0,ax*.12,Math.max(88,ay))
    shade.addColorStop(0,near?"#32263f":"#211933")
    shade.addColorStop(.24,near?"#544468":"#403252")
    shade.addColorStop(.54,near?"#514063":"#382b4c")
    shade.addColorStop(.78,near?"#64567c":"#494065")
    shade.addColorStop(1,near?"#43375a":"#302444")
    c.fillStyle=shade;c.fill()
    c.strokeStyle="#2b233f";c.lineWidth=1.7;c.lineJoin="round";c.stroke()
    c.save();c.clip()
    const highlight=c.createLinearGradient(-32*ux,-32*uy,34*ux,34*uy)
    highlight.addColorStop(0,"#6321173c")
    highlight.addColorStop(.55,near?"#1fc7acde":"#0bab9bdb")
    highlight.addColorStop(1,"#3f292241")
    c.fillStyle=highlight;c.fillRect(-200,-15,400,230)
    c.restore()
}
