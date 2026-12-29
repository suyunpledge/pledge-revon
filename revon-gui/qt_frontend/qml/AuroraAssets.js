.pragma library

// Pixel rectangles refer to the two supplied source sheets. No external URL or
// per-session thumbnail is needed. Keep file-type recognition out of delegates.
var regions = {
    document: [58, 58, 634, 610],
    spreadsheet: [764, 58, 644, 610],
    presentation: [1480, 58, 634, 610],
    aurora: [12, 87, 667, 704],
    folder: [706, 56, 366, 326],
    explore: [1116, 60, 382, 320],
    success: [708, 415, 360, 338],
    offline: [1117, 417, 383, 335],
    fox: [184, 842, 142, 131],
    fileStar: [715, 845, 110, 124],
    folderStar: [444, 856, 134, 104],
    cloudStar: [1207, 850, 168, 110],
    terminalStar: [952, 850, 142, 116]
}

function fileKind(name) {
    const ext = String(name || "").toLowerCase().split(".")
    if (ext.length < 2) return ""
    switch (ext.pop()) {
    case "doc": case "docx": case "docm": case "dotx": case "dotm": case "odt": case "rtf": return "document"
    case "xls": case "xlsx": case "xlsm": case "xltx": case "xltm": case "ods": case "csv": case "tsv": return "spreadsheet"
    case "ppt": case "pptx": case "pptm": case "ppsx": case "ppsm": case "potx": case "odp": return "presentation"
    default: return ""
    }
}
function fileGlyph(name, fallback) {
    const kind = fileKind(name)
    return kind ? "office-" + kind : (fallback || "file")
}
function badge(name) {
    switch (name) {
    case "office": case "office-document": return "document"
    case "office-spreadsheet": return "spreadsheet"
    case "office-presentation": return "presentation"
    default: return ""
    }
}
