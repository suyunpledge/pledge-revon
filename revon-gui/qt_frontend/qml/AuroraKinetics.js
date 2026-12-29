// Side-view skeleton. Model units are pixels of the 459-pixel-high drawing.
// +x is forward for both directions; the parent reflects the coordinate system.
// Time is in seconds, except sampler arguments explicitly named ms.
.pragma library
const pi = Math.PI
const scale = 226 / 459
const standingHip = 214
const boot = 40
const upper = 89
const lower = 88
const reach = upper + lower - 1

function clamp(n, lo, hi) { return Math.min(hi,Math.max(lo,n)) }
function smooth(t) { t=clamp(t,0,1); return t*t*(3-2*t) }
function mix(a,b,u) { return a+(b-a)*u }
function pulse(t) { const y=Math.sin(pi*clamp(t,0,1)); return y*y }

// Trapezoid with sinusoidal shoulders. Both velocity and acceleration are
// continuous at the cruise boundary; the integral ends at exactly one.
function progress(u) {
    const a=.19
    if (u<=0 || u>=1) return clamp(u,0,1)
    if (u>.5) return 1-progress(1-u)
    const integral=u<a ? (u-a/pi*Math.sin(pi*u/a))/2 : u-a/2
    return integral/(1-a)
}
function duration(span, run) {
    return Math.max(run?420:500,span/(run? .304:.155))
}
function plan(span, run) {
    const strides=Math.max(2,Math.round(span/(run?69:58)))
    return {span:span, n:strides, step:span/scale/strides, run:run, ms:duration(span,run)}
}

function sole(x, height, pitch, contact) {
    // Foot origin is on the ground right under the ankle, not at the toe.
    const s=Math.sin(pitch), c=Math.cos(pitch)
    return {x:x,z:height,pitch:pitch,contact:contact,
            ax:x+boot*s,az:height+boot*c}
}
function foot(p, q, side) {
    const run=p.run, stance=run? .305:.535
    let a=0
    // A foot's world position is constant from touchdown to toe-off. The
    // first and last steps are shortened so both feet can finish together.
    for(let k=side; k<p.n+2; k+=2) {
        let b=Math.min(p.n,k)
        const leave=a===0 && b===1 ? 0 : a+stance
        const arrive=b===p.n && b-a===1 ? p.n : b-stance
        if (q<=leave) return sole((a-q)*p.step,0,0,true)
        if (q<arrive) {
            const t=(q-leave)/(arrive-leave)
            const load=clamp((b-a)*p.step/214,.45,1)
            const lift=(run?76:31)*load*pulse(Math.pow(t,.90))
            const tilt=load*((run? .92:.44)*pulse(t/.69)-.15*pulse((t-.65)/.35))
            const roll=Math.max(0,Math.sin(tilt)*38,-Math.sin(tilt)*18)
            return sole((mix(a,b,smooth(t))-q)*p.step, Math.max(lift,roll),tilt,false)
        }
        if (b===p.n) break
        a=b
    }
    return sole((p.n-q)*p.step,0,0,true)
}
function maxHeight(f) {
    return f.az+Math.sqrt(Math.max(0,reach*reach-f.ax*f.ax))
}
function leg(f, h) {
    // Two-link inverse kinematics. Select the forward-bending knee.
    const dx=f.ax, dy=h-f.az
    const d=Math.max(.01,Math.sqrt(dx*dx+dy*dy))
    const l=(upper*upper-lower*lower+d*d)/(2*d)
    const bend=Math.sqrt(Math.max(0,upper*upper-l*l))
    f.kx=(l*dx+bend*dy)/d
    f.ky=(l*dy-bend*dx)/d
    f.ay=dy
    return f
}
function pose(h,near,far,range) {
    // Ease into maximum extension. At a perfectly straight knee even a
    // fraction of a pixel of hip motion can otherwise flip the bend.
    const ceiling=Math.min(maxHeight(near),maxHeight(far))
    const soft=Math.max(0,range-Math.abs(ceiling-h))
    h=Math.min(h,ceiling)-soft*soft/(4*range)
    return {hip:h,near:leg(near,h),far:leg(far,h)}
}
function gait(p,elapsed) {
    const u=clamp(elapsed/p.ms,0,1)
    const q=p.n*progress(u)
    const speed=smooth(u/.20)*smooth((1-u)/.20)
    const near=foot(p,q,1), far=foot(p,q,2)
    const cycle=q*pi, double=cycle*2
    const flight=.5-.5*Math.cos(double)
    const h=standingHip+speed*(p.run?-20+21*flight:-11*flight)
    const r=pose(h,near,far,8)
    const phase=Math.sin(cycle)
    const swing=(p.run? .81:.50)*speed*phase
    r.distance=q*p.step*scale
    r.lift=Math.min(near.z,far.z)*scale
    r.lean=speed*((p.run? .20:.075)+.018*Math.sin(double-.72))
    r.head=-r.lean*.70+.022*speed*Math.sin(double-1.3)
    r.tail=(p.run? .43:.17)*speed+.10*speed*Math.sin(cycle-1.15)
    r.hair=speed*(.06+.035*Math.sin(double-1))
    r.arm=swing+.08*speed
    r.other=-swing+.08*speed
    r.elbow=-speed*(p.run? .80-.23*phase:.15-.095*phase)
    r.backElbow=-speed*(p.run? .80+.23*phase:.15+.095*phase)
    r.skirt=.036*speed*Math.sin(cycle-.75)
    return r
}

const liftOff=302
const flightMs=510
const touch=liftOff+flightMs
const jumpMs=touch+362
function jump(ms) {
    const t=clamp(ms,0,jumpMs)
    const u=clamp((t-liftOff)/flightMs,0,1)
    // Ballistic path, a single contact instant, then a damped recovery.
    const air=4*u*(1-u)
    const height=93, depth=42, flightSpeed=4000*height/flightMs
    // A Hermite push-off ends at the speed the ballistic segment starts
    // with. On contact, that downward speed seeds the bent-knee spring.
    const extend=clamp((t-202)/(liftOff-202),0,1)
    const slope=(liftOff-202)*.001*flightSpeed/depth
    const take=smooth(t/202)*(1-extend*extend*((3-slope)+(slope-2)*extend))
    const dt=(t-touch)/1000, omega=12.6
    const landing=dt<=0 ? 0 : Math.sin(dt*omega)*Math.exp(-dt*8.2)*
            (flightSpeed/(omega*depth))*smooth((.362-dt)/.101)
    const spring=take+landing
    const apex=height*air
    const tuck=pulse(u)
    const feet=[sole(12*air,apex+18*tuck,.41*air,air===0),
                sole(-34*air,apex+32*tuck,.68*air,air===0)]
    const r=pose(standingHip+apex-depth*spring,feet[0],feet[1],1.8)
    const raise=smooth((t-180)/233)*(1-smooth((t-527)/300))
    const reachBack=take*.87+.42*landing
    r.distance=0
    r.lift=apex*scale
    r.lean=.34*spring-.05*air
    r.head=-.62*r.lean-.12*raise
    r.tail=-.25*spring+.42*Math.sin(u*pi*1.64)*air
    r.hair=.11*air-.045*spring
    r.skirt=-.045*spring+.05*air
    r.arm=reachBack-2.42*raise
    r.other=reachBack*.7-2.05*raise
    r.elbow=-.18*spring-.09*raise
    r.backElbow=-.15*spring-.34*raise
    return r
}


// Shared anatomical path into and out of holds. The airborne sit follows
// the gesture's actual pre-drawn knee tuck and the height of the seat.
function gesture(type,ms,u) {
    if(type==="lower") return jump(202*u)
    if(type==="stand" || type==="standLeft") return jump(202*(1-u))
    if(type==="land") return jump(touch+ms)
    return jump(ms)
}
function seatHeight(cell,u) {
    if(cell===2) return 38+5*Math.sin(pi*u)-12*u*u
    if(cell===3) return 26*(1-u)* (1+.20*u)
    if(cell===4) return 2.6*Math.sin(u*pi*2)*Math.exp(-3.5*u)
    return 0
}

// Two broad sweeps, then a small settling swing. Driving the three hinges
// from the same clock keeps the exact end pose even on a dropped frame.
function brushAngles(u) {
    const t=clamp(u,0,1)
    const q=2*pi*(2*t+.045*Math.sin(2*pi*t))
    const mid=smooth(t/.14)*smooth((1-t)/.18)
    const weight=1-.21*smooth((t-.56)/.40)
    return {root:.19-1.55*weight*(.5-.5*Math.cos(q))+.13*pulse((t-.36)/.24),
            mid:mid*(.21*Math.sin(q-.2)-.048*Math.sin(2*q)),
            tip:mid*(.32*Math.sin(q-.97)+.085*Math.sin(2*q-.5))}
}

// Light spring channels for authored poses, independent of the travelling rig.
// Radians for joint angles. Translation is a fraction of standing height.
function springs() { return {time:0,rot:[0,0,0,0,0,0],v:[0,0,0,0,0,0]} }
function settle(r,dt,targets) {
    const w=[18,22,26,15,13,18]
    const z=[.88,.69,.5,.68,.65,.74]
    const n=Math.max(1,Math.ceil(dt*120)),h=dt/n
    for (let s=0;s<n;s++) {
        for (let j=0;j<6;j++) {
            const parent=j===4?r.rot[3]-.05*r.v[3]:targets[j]
            const drag=w[j]*2*z[j]
            r.v[j]+=h*(w[j]*w[j]*(parent-r.rot[j])-drag*r.v[j])
            r.rot[j]+=h*r.v[j]
        }
    }
    r.time+=dt
}
function secondary(r,dt,name,ms,phase,dir,patLevel) {
    const t=ms/1000
    const breath=Math.sin(r.time*2.25)
    let torso=.009*Math.sin(r.time*1.8), neck=.015*breath, ear=.018*Math.sin(r.time*3.5)
    let tail=.057+.042*Math.sin(r.time*2.7), y=-.004*breath, sleeve=.014*breath
    if (name==="turn" || name==="depart" || name==="arrive") {
        const lead=name==="arrive" ? -1 : 1
        const weight=name==="turn" ? Math.sin(6*t) : dir*lead
        torso=.045*weight
        neck=.055*weight+.014*Math.cos(t*13)
        ear=.13*Math.cos(15*t)
        tail+=.14*Math.sin(t*9)
        sleeve=.078*Math.cos(t*12)
        y+=.011*pulse(phase)
    } else if (name==="ears" || name==="greet" || name==="wake") {
        const wag=Math.sin(t*5)
        tail+=.105+.143*wag
        ear+=.085*Math.sin(t*12)
        neck+=.066*wag
        torso-=.031*wag
        sleeve+=.055*Math.sin(t*8)
        y+=.007*Math.sin(t*12)
    } else if (name==="pat" && patLevel>1) {
        // The sheets already provide the big gestures. Use joint springs
        // only for follow-through between drawings, leaving both soles planted.
        const excited=patLevel===3
        const envelope=smooth(t/.11)*smooth(((excited?2.13:1.572)-t)/.24)
        const beat=excited ? (t-.55)*6.55 : t*5.7
        const sway=excited ? Math.sin(beat) : dir*Math.sin(beat)
        torso=-.009*envelope*sway
        neck=(excited ? -.054 : .041)*envelope*sway
        ear=envelope*.056*Math.sin(beat*2-.43)
        y=envelope*(excited ? .012 : .008)*Math.sin(beat*2)
        tail=.067*envelope*Math.sin(beat-.7)
        sleeve=-.021*envelope*Math.sin(beat*2-.41)
    } else if (name==="pat") {
        // The head leans into the touch twice, then the ears spring back.
        const nod=pulse(t/.59)+.52*pulse((t-.44)/.49)
        const lean=smooth(t/.22)*smooth((1.04-t)/.35)
        torso=.009*dir*lean
        neck=dir*(.093*lean+.051*nod)
        ear=.20*nod+.036*Math.sin(t*24)*lean
        y=.017*nod
        tail+=.079*lean
        sleeve=-.016*lean
    } else if (name==="alert") {
        const d=pulse(t/.91)
        torso+=.028*d
        neck+=.105*d
        ear+=.20*d+.06*Math.sin(t*24)
        y+=.035*d
        tail+=.16*d
        sleeve-=.074*d
    } else if (name==="sit" || name==="find" || name==="land" || name==="drowse") {
        torso=.024*Math.sin(t*9)
        neck=.04*Math.sin(t*12)
        tail=.038
        y+=.015*pulse(phase)
    } else if (name==="blink") {
        y+=.006*pulse(t/.28)
        ear+=.054*Math.sin(t*15)
    }
    settle(r,dt,[torso,neck,ear,tail,0,sleeve])
    return y
}
