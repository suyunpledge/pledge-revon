import QtQuick

// A small, static light study for each family. Render above the display
// resolution for crisp rays at fractional Windows scaling.
Item {
    id: icon
    required property string form
    required property var colors
    implicitWidth: 48
    implicitHeight: 24
    onFormChanged: drawing.requestPaint()

    Canvas {
        id: drawing
        anchors.centerIn: parent
        width: 144; height: 72; scale: Math.min(icon.width / width, icon.height / height)
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            ctx.scale(3, 3)
            const ribbon = ctx.createLinearGradient(3, 0, 45, 0)
            ribbon.addColorStop(0, "#59eeaf")
            ribbon.addColorStop(0.48, "#94f8ff")
            ribbon.addColorStop(1, "#bda4ff")
            ctx.lineCap = "round"
            function glow(x, y, r, color) {
                const g = ctx.createRadialGradient(x, y, 0, x, y, r)
                g.addColorStop(0, color)
                g.addColorStop(1, "transparent")
                ctx.fillStyle = g
                ctx.fillRect(x-r, y-r, 2*r, 2*r)
            }
            function stroke(w, alpha) {
                ctx.strokeStyle = ribbon
                ctx.globalAlpha = alpha
                ctx.lineWidth = w
                ctx.stroke()
                ctx.globalAlpha = 1
            }
            function beam(x, y, u, v, alpha) {
                ctx.beginPath()
                ctx.moveTo(x, y)
                ctx.lineTo(u, v)
                stroke(1.25, alpha)
            }
            function line(fn, w, alpha) {
                ctx.beginPath()
                for (let x = 4; x <= 44; ++x) {
                    if (x === 4) ctx.moveTo(x, fn(x))
                    else ctx.lineTo(x, fn(x))
                }
                stroke(w, alpha)
            }
            const arc = x => 5 + 0.030*(x-24)*(x-24)
            const wave = x => 12 + 5*Math.sin((x-3)*0.19)
            glow(18, 13, 13, "#4428dfba")
            glow(32, 13, 12, "#424e52f8")
            switch (icon.form) {
            case "corona":
                for (let i = 0; i < 20; ++i) {
                    const t = Math.PI * i / 10
                    const r = 0.76 + 0.24*Math.sin(17*i)
                    beam(24+3*Math.cos(t), 12+2*Math.sin(t),
                         24+21*r*Math.cos(t), 12+11*r*Math.sin(t), 0.94)
                }
                glow(24, 12, 7, "#e7ffff")
                break
            case "curtain":
                for (let x = 5; x <= 43; x += 1.6) {
                    const y = 15 + 4.5*Math.cos(x*0.27)
                    beam(x, y, x+1, 2+2*Math.cos(x*0.33), 0.55 + 0.42*Math.sin(x*0.54))
                }
                line(x => 15 + 4.5*Math.cos(x*0.27), 1.6, 1)
                break
            case "twin":
                line(arc, 1.6, 1)
                line(x => arc(x)+5, 1.5, 0.76)
                break
            case "rays":
                for (let x = 9; x <= 39; x += 5)
                    beam(x, 19-Math.sin(x)*2, x+2, 2 + Math.abs(x-24)*0.53, x === 24 ? 1 : 0.8)
                break
            case "veil":
                for (let i = 0; i < 18; ++i)
                    line(x => 4+i*0.82+3.8*Math.sin(x*0.16+i*0.15), 1.35, 0.13+i*0.022)
                break
            case "band":
                for (let i = 0; i <= 7; ++i)
                    line(x => wave(x) - i*(0.65+0.18*Math.sin(x*0.5)), 1.6, 1-i/8)
                break
            case "pulse":
                for (let i = 0; i < 3; ++i) {
                    ctx.beginPath()
                    ctx.ellipse(21-4*i, 9-3.5*i, 6+8*i, 6+7*i)
                    stroke(1.35, 1-i*0.27)
                }
                glow(24, 12, 5, "#bffff8")
                break
            case "wave":
                for (let i = 0; i < 3; ++i)
                    line(x => 7+i*5+3.5*Math.cos(x*0.30), 1.5, 1-i*0.22)
                break
            case "arc":
                line(arc, 6, 0.14)
                line(arc, 2, 1)
                break
            case "beads":
                line(arc, 1.1, 0.68)
                for (let x = 6; x <= 42; x += 6) {
                    glow(x, arc(x), 5, "#87fff8")
                    glow(x, arc(x), 2.7, "#ffffff")
                }
                break
            case "glow":
                for (let i = 0; i < 13; ++i)
                    line(x => 18-i*Math.cos((x-24)*0.076), 1.4, (1-i/13)*0.8)
                beam(4, 18, 44, 18, 1)
                break
            case "patch":
                glow(13, 14, 9, "#68ffc9")
                glow(24, 9, 8, "#a4faff")
                glow(34, 15, 8, "#b39eff")
                break
            default:
                for (let i = 0; i < 8; ++i) {
                    const x = 6.5 + 5*i, h = 8 + 11*Math.pow(Math.sin(i*0.86), 2)
                    ctx.fillStyle = icon.colors[i]
                    ctx.fillRect(x-1.5, 12-h/2, 3, h)
                }
            }
        }
    }
}
