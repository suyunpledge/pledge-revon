"use strict";

const addressParts = ref => /^([A-Z]{1,2})([1-9][0-9]{0,3})$/.exec(ref);
const columnNumber = name => [...name].reduce((n, c) => n * 26 + c.charCodeAt(0) - 64, 0);
const sheetPrefix = () => section === 1 ? "" : "T" + section + ".";
let rangeInfo = null;

function clearRange() {
  if (!rangeInfo) return;
  rangeInfo = null;
  $("canvas").querySelectorAll(".in-range").forEach(cell => cell.classList.remove("in-range"));
}
function activeRegion() {
  return rangeInfo && rangeInfo.id === doc?.id && section === rangeInfo.sheet && rangeInfo.version === doc.version
    ? rangeInfo : null;
}
function rangeSummary() {
  const info = activeRegion();
  if (!info) return "";
  const stats = info.stats, fmt = n => n == null ? "—" : formatNumber(n);
  return info.range + "   ·   数值 " + stats.numbers + "   合计 " + fmt(stats.sum) + "   平均 " + fmt(stats.average)
    + (stats.errors ? "   公式错误 " + stats.errors : "");
}
async function selectRegion(start, end, jump = false) {
  const first = addressParts(start), last = addressParts(end);
  if (!first || !last) throw Error("请填写单元格或区域，如 A1:B8。");
  const cols = [first[1], last[1]].map(columnNumber), rows = [+first[2], +last[2]];
  const left = Math.min(...cols), right = Math.max(...cols), top = Math.min(...rows), bottom = Math.max(...rows);
  const range = sheetPrefix() + colName(left) + top + ":" + colName(right) + bottom;
  const id = doc.id, sheet = section;
  await flush();
  if (doc?.id !== id || section !== sheet) return;
  const version = doc.version;
  const info = await rpc("analyze", {id, version, range});
  if (doc?.id !== id || section !== sheet || doc.version !== version) return;
  if (jump) {
    firstCol = left;
    firstRow = top;
    redraw();
  }
  clearRange();
  rangeInfo = {...info, id, version, sheet};
  for (const node of $("canvas").querySelectorAll("td input[data-field]")) {
    const m = addressParts(node.dataset.field.split(".").pop());
    if (m && columnNumber(m[1]) >= left && columnNumber(m[1]) <= right && +m[2] >= top && +m[2] <= bottom)
      node.parentElement.classList.add("in-range");
  }
  selected = range;
  $("cellAddress").value = range.split(".").pop();
  status();
}
function bindGrid(table) {
  table.addEventListener("keydown", e => {
    if (e.key !== "Enter" || e.isComposing || composing || e.ctrlKey || e.altKey || e.metaKey) return;
    const cell = e.target.closest("td");
    if (!cell) return;
    const row = cell.parentElement.rowIndex + (e.shiftKey ? -1 : 1);
    const next = table.rows[row]?.cells[cell.cellIndex]?.querySelector("input");
    if (next) {
      e.preventDefault();
      next.focus();
      next.select();
    }
  });
  table.addEventListener("mousedown", e => {
    // A WebEngine side panel can have an active cell before it receives window focus.
    const cell = table.contains(document.activeElement) ? document.activeElement.dataset.field : null;
    const start = addressParts((cell || selected)?.split(".").pop());
    if (!e.shiftKey || !start || !e.target.dataset.field) return;
    e.preventDefault();
    job(() => selectRegion(start[0], e.target.dataset.field.split(".").pop()));
  });
  table.addEventListener("paste", e => {
    const text = e.clipboardData?.getData("text/plain") || "";
    if (!e.target.dataset.field || !/[\t\r\n]/.test(text)) return;
    e.preventDefault();
    const origin = addressParts(e.target.dataset.field.split(".").pop());
    const id = doc.id, sheet = section;
    job(async () => {
      if (text.length > 512000) throw Error("请分批粘贴，每次最多 1200 个单元格。");
      const rows = text.replace(/\r\n?/g, "\n").replace(/\n$/, "").split("\n").map(row => row.split("\t"));
      const width = rows[0].length, left = columnNumber(origin[1]), top = +origin[2];
      if (rows.some(row => row.length !== width) || rows.length * width > 1200 ||
          left + width - 1 > 702 || top + rows.length - 1 > 9999)
        throw Error("请粘贴矩形数据，最多 1200 格，不能超出 ZZ9999。");
      await flush();
      if (doc?.id !== id || section !== sheet) return;
      const changes = rows.flatMap((row, y) => row.map((v, x) => {
        const field = sheetPrefix() + colName(left + x) + (top + y);
        return {field, before: doc.fields[field] ?? null, value: v || null};
      }));
      await action("apply", {version: doc.version, label: "粘贴 " + changes.length + " 个单元格", changes});
      if (doc?.id === id && section === sheet)
        await selectRegion(origin[0], colName(left + width - 1) + (top + rows.length - 1));
    });
  });
}
