// Per-pose source bounds, pelvis line (x),
// ground contact (y) and nominal standing height, in source pixels.
// Insets intentionally differ between rows. A uniform grid clips the front boot.
.pragma library
// The interaction sheets are 1774 x 887. The next row's ears begin at
// y=441, before the mathematical midpoint. Align each boot pair, and keep
// a constant standing scale even when the ears fold or the head drops.
function patCells(centres, topSole, lowerSole) {
    return centres.map(function(x,i) {
        const y=i<4 ? topSole : lowerSole
        return [x-168,i<4?0:439,x+168,i<4?438:887,x,y,434]
    })
}
function isPat(sheet) { return sheet.indexOf("pat_")===0 }
const bounds = {
    pat_soft: patCells([250,676,1102,1546,250,677,1103,1548],431,875),
    pat_cheer: patCells([248,674,1116,1551,250,677,1116,1554],436,880),
    pat_laugh: patCells([250,671,1103,1546,250,671,1102,1545],435,879),
    idle: [
        [80, 3, 340, 489, 226, 481, 474], [440, 3, 700, 489, 589, 481, 474],
        [804, 3, 1066, 489, 953, 481, 474], [1167, 3, 1432, 489, 1317, 481, 474],
        [77, 513, 343, 1006, 227, 994, 474], [474, 535, 705, 1006, 589, 994, 474],
        [834, 512, 1093, 1006, 952, 994, 474], [1167, 512, 1433, 1006, 1317, 994, 474]
    ],
    views: [
        [114,2,359,472,239,466,458], [464,2,702,472,599,466,458],
        [801,1,1010,472,948,466,458], [1195,2,1414,472,1305,466,458],
        [113,506,362,976,237,970,458], [476,505,710,976,576,971,458],
        [851,502,1056,976,911,970,458], [1183,505,1427,976,1283,971,458]
    ],
    steps: [
        [80,3,404,479,264,468,459], [458,2,676,479,616,468,459],
        [805,2,1134,479,990,468,459], [1200,2,1433,479,1350,469,459],
        [53,507,389,983,199,971,459], [487,507,701,983,540,971,459],
        [765,507,1093,983,908,971,459], [1214,507,1450,983,1293,971,459]
    ],
    leap: [
        [76,114,395,484,262,474,478], [571,4,903,464,751,452,492],
        [1130,3,1402,480,1289,466,515], [135,521,403,976,244,966,505],
        [600,511,921,1001,747,985,538], [1142,498,1448,1008,1280,996,542]
    ],
    poses: [
        [59,19,429,512,261,505,480], [462,36,731,512,611,504,465],
        [795,40,1081,512,956,503,461], [1190,16,1431,512,1317,505,477],
        [5,514,393,998,162,991,480], [368,593,734,984,548,974,474],
        [739,509,1076,994,943,987,526], [1110,676,1533,983,1318,968,472]
    ]
}

function rect(sheet, index) {
    const set = bounds[sheet]
    return (set && (set[index] || set[0])) || bounds.idle[0]
}

// The direction-specific drawings keep the asymmetric hair pin on the right ear.
function gait(sign, distance, running) {
    const step = running ? 115 : 87
    const phase = distance / step
    const stride = Math.floor(phase)
    const t = phase - stride
    const passing = t < .25 || t > .75
    const forward = sign > 0
    const key = (Math.floor(phase * 2 + .5) + 1) % 4
    const fly = running && !passing && key === 2
    return { sheet: fly ? 'poses' : 'steps', index: fly ? (forward ? 0 : 4) : (forward ? 0 : 4) + key,
             lift: (running ? 8 : 3) * Math.pow(Math.sin(Math.PI * phase), 2) }
}

function toward(current, target) {
    const d = (target - current + 8) % 8
    return (current + (d === 0 ? 0 : d <= 4 ? 1 : 7)) % 8
}
