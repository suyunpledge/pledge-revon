import QtQuick

// One cached landscape. Tags, the focus halo and keyboard navigation are
// separate scene graph items. A page of models shares one spectral backdrop.
Canvas {
    id: sky
    required property int peaks
    required property string form
    required property var tones
    readonly property int slots: Math.max(1, peaks)
    readonly property real step: Math.min(width / slots, width * 0.275)
    function summitX(i) { return width / 2 + (i - (slots - 1) / 2) * step }
    readonly property var heights: [[0.39], [0.46, 0.34], [0.48, 0.32, 0.44],
                                    [0.48, 0.34, 0.46, 0.39], [0.51, 0.405, 0.31, 0.475, 0.365],
                                    [0.51, 0.415, 0.315, 0.45, 0.37, 0.505]]
    function summitY(i) {
        // Leave room for the two-line nameplate and the family caption.
        return Math.max(form ? 164 : 146, height * heights[slots - 1][i])
    }

    renderStrategy: Canvas.Threaded
    property bool rendered: false
    onPainted: rendered = true
    onPeaksChanged: requestPaint()
    onFormChanged: requestPaint()
    onTonesChanged: requestPaint()
    onWidthChanged: resize.restart()
    onHeightChanged: resize.restart()
    Timer { id: resize; interval: 80; onTriggered: sky.requestPaint() }

    onPaint: {
        const g = getContext("2d"), w = width, h = height
        if (w < 1 || h < 1) return
        g.reset()
        let seed = 7243
        function rand() {
            seed = (seed * 16807) % 2147483647
            return seed / 2147483647
        }
        function glow(x, y, radius, color) {
            const grad = g.createRadialGradient(x, y, 0, x, y, radius)
            grad.addColorStop(0, color)
            grad.addColorStop(1, "transparent")
            g.fillStyle = grad
            g.fillRect(x - radius, y - radius, 2 * radius, 2 * radius)
        }
        // The upper edge of the light is interpolated from the same coordinates
        // as the interactive peaks. Fewer results leave the outer sky open.
        const xs = [], ys = []
        for (let i = 0; i < slots; ++i) {
            xs.push(summitX(i))
            ys.push(summitY(i) / h)
        }
        function ridge(x) {
            const p = (x - xs[0]) / step, i = Math.floor(p)
            if (p < -1 || p > slots) return 0.62
            const a = i < 0 ? 0.62 : ys[i]
            const b = i >= slots - 1 ? 0.62 : ys[i + 1]
            const t = p - i
            return a + (b - a) * (0.5 - 0.5 * Math.cos(t * Math.PI))
                 + 0.085 * Math.pow(Math.sin(t * Math.PI), 2)
        }
        const bg = g.createLinearGradient(0, 0, 0, h)
        bg.addColorStop(0, "#070f20")
        bg.addColorStop(0.43, "#101e3e")
        bg.addColorStop(0.68, "#285177")
        bg.addColorStop(0.82, "#6378a7")
        bg.addColorStop(1, "#070f1e")
        g.fillStyle = bg
        g.beginPath()
        g.roundedRect(0, 0, w, h + 28, 22, 22)
        g.clip()
        g.fillRect(0, 0, w, h)
        glow(0.23*w, 0.62*h, 0.60*h, "#7514948e")
        glow(0.80*w, 0.66*h, 0.66*h, "#8a523fbe")
        g.fillStyle = "#eefcff"
        for (let i = 0; i < w * h / 510; ++i) {
            const x = rand()*w, y = rand()*h*0.72, v = rand()
            const size = v > 0.98 ? 1.6 : 0.8
            g.globalAlpha = 0.12 + 0.68*v*v
            g.fillRect(x, y, size, size)
            if (v > 0.994) {
                g.globalAlpha = 0.27
                g.fillRect(x-2, y+0.45, 6, 0.6)
                g.fillRect(x+0.45, y-2, 0.6, 6)
            }
        }
        g.globalCompositeOperation = "lighter"
        for (let i = 0; i < slots; ++i) {
            glow(xs[i], (ys[i]+0.12)*h, 0.32*h, i < slots/2 ? "#382acca4" : "#384542d1")
            glow(xs[i], ys[i]*h, 0.14*h, i < slots/2 ? "#4351cbb3" : "#527f89ff")
        }

        // The portrait keeps the original teal-to-violet panorama. When
        // filtered, blend the light between neighboring model markers.
        const palette = (tones || []).map(hex => [1, 3, 5].map(offset =>
            Math.pow(parseInt(hex.substr(offset, 2), 16) / 255, 2.6)))
        function light(x, q) {
            if (!palette.length) {
                const v = Math.max(0, Math.min(1, (x/w-0.28)*1.65 + 0.09*Math.sin(q)))
                return [(39+143*v)/255, (255-156*v)/255, (170+85*Math.sin(1.57*v))/255]
            }
            const p = Math.min(palette.length-1, Math.max(0, (x-xs[0])/step))
            const a = palette[Math.floor(p)], b = palette[Math.ceil(p)]
            const k = 0.5 - 0.5*Math.cos(Math.PI*(p-Math.floor(p)))
            return a.map((c, i) => c + (b[i]-c)*k)
        }
        function lowerEdge(t, q, fold, layer) {
            const arc = 0.48 + 0.84*(t-0.5)*(t-0.5)
            switch (form) {
            case "arc": case "beads": return arc + 0.009*fold
            case "twin": return arc - 0.095*(1-layer)
            case "wave": return 0.57 + 0.05*Math.sin(q*1.8) + 0.06*(1-layer)
            case "curtain": return 0.6 + 0.07*Math.sin(q*1.45) + 0.045*fold
            case "glow": return 0.73 + 0.014*fold
            case "veil": return 0.63 + 0.04*Math.sin(q*0.6)
            case "rays": return 0.62 + 0.02*fold
            case "corona": return 0.56 + 0.08*Math.sin(2*q)
            default: return 0.625 + 0.092*Math.cos(q+0.5*Math.sin(1.5*q)) + 0.028*fold + 0.04*(1-layer)
            }
        }
        const soft = form === "veil" || form === "glow" || form === "patch"
        for (let layer = 0; layer < 2; ++layer) {
            const p = layer || form === "wave" ? 0 : 2.15
            for (let x = -50; x < w+50; x += 1.4) {
                const t = x / w, q = t*13 + p
                const fold = Math.sin(2*q+Math.sin(q)) + 0.44*Math.sin(4*q+Math.cos(3*q))
                const foot = lowerEdge(t, q, fold, layer)
                const top = ridge(x) - (layer ? 0.025 : 0.065) + 0.021*fold
                const reach = form === "corona" ? foot-0.23
                    : Math.max(0.12, foot - top) * (0.94 + 0.15*rand())
                const x0 = form === "rays" ? x : x + (t-0.47)*w*0.106 + 0.008*w*fold
                const y0 = foot*h
                const y1 = (foot-reach)*h
                const [r, green, b] = light(x, q)
                const grad = g.createLinearGradient(0, y1-0.1*h, 0, y0+0.07*h)
                const line = reach / (reach + 0.17)
                const end = (reach+0.10)/(reach+0.17)
                grad.addColorStop(0, "transparent")
                grad.addColorStop(end-0.89*line, Qt.rgba(0.32,0.48,0.99,0.12))
                grad.addColorStop(end-0.48*line, Qt.rgba(r,green,b,0.52))
                grad.addColorStop(end-0.045*line, Qt.rgba(r,green,b,0.92))
                grad.addColorStop(end, Qt.rgba(Math.min(1,r+0.14),Math.min(1,green+0.14),
                                               palette.length ? Math.min(1,b+0.18) : 0.98,1))
                grad.addColorStop(end+0.025, Qt.rgba(r,green,b,0.34))
                grad.addColorStop(1, "transparent")
                g.strokeStyle = grad
                let alpha = (layer ? 0.27 : 0.11) * (0.50 + 0.50*rand()) * (0.78+0.22*Math.cos(5*q))
                if (form === "twin" && !layer) alpha *= 1.9
                if (form === "rays") alpha *= 0.16 + 2*Math.pow(Math.cos(5*q), 12)
                if (form === "pulse" || form === "patch")
                    alpha *= 0.08 + Math.pow(Math.cos(q + 0.4*Math.sin(q)), 4)
                if (form === "corona") alpha *= 0.34 + 0.7*Math.pow(Math.cos(9*q), 8)
                g.globalAlpha = soft ? alpha*0.29 : alpha
                g.lineWidth = soft ? 13 : 4.1
                g.beginPath()
                g.moveTo(x0, y0 + 0.07*h)
                g.lineTo(form === "corona" ? w/2 : x, y1 - 0.10*h)
                g.stroke()
                if (layer && !soft && form !== "rays" && rand() > 0.58) {
                    g.globalAlpha = 0.08 + 0.25*rand()
                    g.lineWidth = 0.85
                    g.stroke()
                }
            }
        }
        g.globalAlpha = 1
        if (form === "beads") {
            for (let x = 18; x < w; x += 32) {
                const y = h*lowerEdge(x/w, 0, 0, 1)
                glow(x, y, 13, "#bfcefffc")
                glow(x, y, 4, "#ffffff")
            }
        }
        for (let i = 0; i < slots; ++i) {
            const x = xs[i], y = ys[i]*h
            const tail = g.createLinearGradient(x, y, x, y+0.28*h)
            tail.addColorStop(0, tones[i] || "#bfe4fffa")
            tail.addColorStop(0.3, "#388ceafa")
            tail.addColorStop(1, "transparent")
            g.fillStyle = tail
            g.beginPath()
            g.moveTo(x-0.6, y)
            g.lineTo(x+0.6, y)
            g.lineTo(x+7, y+0.28*h)
            g.lineTo(x-7, y+0.28*h)
            g.fill()
        }
        g.globalCompositeOperation = "source-over"
        // Ridgelines converge on a glacial inlet. Mirror the last light in
        // short ripples rather than allocating a second full-size texture.
        const horizon = Math.floor(h*0.845)
        g.fillStyle = "#102039"
        g.fillRect(0, horizon, w, h-horizon)
        for (let i = 0; i < w*2.6; ++i) {
            const x = rand()*w, y = rand()
            g.globalAlpha = (1-y)*(1-y)*rand()*0.45
            g.fillStyle = x < w*0.52 ? "#68eee3" : "#b299ff"
            g.fillRect(x, horizon + y*(h-horizon), 2+rand()*w*0.045, 0.8)
        }
        g.globalAlpha = 1
        const colors = ["#43537b", "#263758", "#142641", "#081327"]
        for (let j = 0; j < colors.length; ++j) {
            let rough = 0
            g.fillStyle = colors[j]
            g.beginPath()
            g.moveTo(0, horizon)
            for (let x = 0; x <= w+1; ++x) {
                const t = x/w, d = Math.abs(t-0.52)*2
                rough = 0.89*rough + (rand()-0.5)*0.009
                const m = 0.018*Math.sin(21*t+j*3)+0.013*Math.sin(48*t+j*2)
                          +0.008*Math.cos(100*t+j)+0.004*Math.cos(239*t+j)+rough
                const y = 0.766 + 0.036*j - (0.07+0.022*j)*d - m*(0.4+d)
                g.lineTo(x, Math.min(horizon, h*y))
            }
            g.lineTo(w,horizon)
            g.closePath()
            g.fill()
        }
        const fade = g.createLinearGradient(0, h*0.79, 0, h)
        fade.addColorStop(0, "transparent")
        fade.addColorStop(1, "#080f1e")
        g.fillStyle = fade
        g.fillRect(0, h*0.79, w, h*0.21)
    }
}
