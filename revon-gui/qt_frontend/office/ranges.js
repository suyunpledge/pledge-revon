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
function discardCell(key, cell) {
  const pending = submittedEdits.find(change => change.field === key);
  if (pending) drafts.set(key, {...pending});
  else drafts.delete(key);
  if (!drafts.size) saveError = "";
  if (cell) cell.value = fieldValue(key);
  status();
}

function formulaField() {
  const ref = selected.split(".").pop().split(":")[0];
  return sheetPrefix() + (addressParts(ref) ? ref : colName(firstCol) + firstRow);
}

function updateFormulaBar() {
  const input = $("formulaInput"), key = formulaField();
  $("formulaRef").textContent = key.split(".").pop();
  if (document.activeElement !== input) input.value = fieldValue(key);
}

function bindFormulaBar() {
  const input = $("formulaInput");
  function currentCell() {
    return $("canvas").querySelector('[data-field="' + CSS.escape(formulaField()) + '"]');
  }
  function edit(event) {
    if (doc?.kind !== "spreadsheet" || composing || event?.isComposing) return;
    selected = formulaField();
    const cell = currentCell();
    if (cell) cell.value = input.value;
    queueEdit(selected, input.value);
    // A formula can take longer than the normal autosave interval to type.
    // Let confirmation, blur, Ctrl+S or leaving the editor commit this draft.
    clearTimeout(flushTimer);
    flushTimer = 0;
  }
  input.addEventListener("compositionstart", startComposition);
  input.addEventListener("compositionend", finishComposition);
  input.onfocus = () => {
    const field = formulaField();
    $("formulaRef").textContent = field.split(".").pop();
    input.value = fieldValue(field);
  };
  input.oninput = edit;
  input.onblur = () => {
    if (doc?.kind !== "spreadsheet") return;
    if (!composing && !conflicted) job(flush);
    const cell = currentCell();
    if (cell) updateCell(cell);
  };
  input.onkeydown = event => {
    if (event.isComposing || composing || !["Enter","Escape"].includes(event.key)) return;
    event.preventDefault();
    const key = formulaField();
    if (event.key === "Escape") {
      discardCell(key, currentCell());
      input.value = fieldValue(key);
    } else if (input.value !== fieldValue(key)) {
      edit();
    }
    const ref = addressParts(key.split(".").pop());
    focusCell(columnNumber(ref[1]), Number(ref[2]));
  };
  const picker = $("quickFormula");
  picker.onchange = () => {
    const fn = picker.value, range = activeRegion()?.range.split(".").pop();
    picker.value = "";
    if (!fn || doc?.kind !== "spreadsheet") return;
    if (range) {
      // A range is an operand, never a destination. Do not replace a populated cell.
      const [start,end] = range.split(":").map(addressParts);
      const choices = [[columnNumber(start[1]), Number(end[2])+1], [columnNumber(end[1])+1, Number(start[2])]];
      const free = choices.find(([col,row]) => col <= 702 && row <= 9999 &&
        !fieldValue(sheetPrefix() + colName(col) + row));
      if (!free) return notice("选区下方和右侧没有空格，请先选择公式的目标单元格。");
      focusCell(...free);
      selected = sheetPrefix() + colName(free[0]) + free[1];
      clearRange();
      status();
    }
    input.focus();
    input.value = "=" + fn + "(" + (range || "") + ")";
    const pos = input.value.length - (range ? 0 : 1);
    input.setSelectionRange(pos, pos);
    if (range) edit();
  };
}

function focusCell(column, row) {
  if (column < 1 || row < 1 || column > 702 || row > 9999) return;
  const field = sheetPrefix() + colName(column) + row;
  const find = () => $("canvas").querySelector('[data-field="' + field + '"]');
  let cell = find();
  if (!cell) {
    // Keep overlap with the previous viewport to avoid rebuilding on every key.
    if (column < firstCol || column >= firstCol + deskTools.columns)
      firstCol = Math.max(1, Math.min(703 - deskTools.columns, column - Math.floor(deskTools.columns/2)));
    if (row < firstRow || row >= firstRow + deskTools.rows)
      firstRow = Math.max(1, Math.min(10000 - deskTools.rows, row - Math.floor(deskTools.rows/2)));
    redraw();
    cell = find();
  }
  if (cell) {
    cell.focus();
    cell.select();
  }
}

function bindGrid(table) {
  table.addEventListener("keydown", e => {
    if (e.isComposing || composing || e.altKey || e.metaKey) return;
    if (e.ctrlKey) {
      if (e.key === "Home") { e.preventDefault(); focusCell(1,1); }
      return;
    }
    const key = e.target.dataset.field;
    if (!key) return;
    if (e.key === "F2") {
      e.preventDefault();
      const input = $("formulaInput");
      input.focus();
      input.setSelectionRange(input.value.length,input.value.length);
      return;
    }
    if (e.key === "Escape") {
      discardCell(key, e.target);
      e.preventDefault();
      return;
    }
    const match = addressParts(key.split(".").pop());
    if (!match) return;
    let col = columnNumber(match[1]), row = Number(match[2]);
    if (e.key === "Enter") row += e.shiftKey ? -1 : 1;
    else if (e.key === "Tab") col += e.shiftKey ? -1 : 1;
    else if (e.key === "ArrowRight" && !e.shiftKey && (e.target.selectionStart === e.target.value.length || e.target.selectionEnd-e.target.selectionStart===e.target.value.length)) col++;
    else if (e.key === "ArrowLeft" && !e.shiftKey && e.target.selectionStart===0) col--;
    else if (e.key === "ArrowDown" && !e.shiftKey) row++;
    else if (e.key === "ArrowUp" && !e.shiftKey) row--;
    else return;
    if (col < 1 || row < 1 || col > 702 || row > 9999) return;
    e.preventDefault();
    focusCell(col, row);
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
