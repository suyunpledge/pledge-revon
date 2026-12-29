"use strict";
const $ = (id) => document.getElementById(id);
const types = {
  document: "文档",
  spreadsheet: "表格",
  presentation: "演示",
};
let api,
  doc,
  selected = "",
  section = 1,
  firstRow = 1,
  firstCol = 1;
let drafts = new Map(),
  sending = null,
  composing = false,
  needsSync = false,
  conflicted = false;
let refreshNumber = 0;
let requestNumber = 0;
const replies = new Map();
const nativeParagraphSizing = CSS.supports("field-sizing", "content");
let characterCount = 0;
let saveError = "";
let submittedEdits = [];
let recentRows = [],
  recentFilter = "all",
  canvasZoom = 1,
  renamingSheet = 0;
const COLLAB_PRESETS = {
  document: [
    ["润色精简", "润色当前文档，使表达更专业简洁，保留关键事实与结构"],
    ["生成摘要", "在文档开头补充一段 3 条要点的执行摘要"],
    ["核查一致", "检查文档中的表述与图表数据是否一致，列出差异"],
  ],
  spreadsheet: [
    ["补充公式", "为当前工作表的数值列补充合计（SUM）和均值（AVERAGE）公式"],
    ["核查异常", "核查工作表中的公式错误、空值或明显异常数据并说明"],
    ["生成图表", "根据当前工作表数据创建一张清晰直观的对比图表"],
  ],
  presentation: [
    ["精简要点", "精简每页幻灯片的要点文字，使其更适合大屏汇报"],
    ["补全备注", "为每页幻灯片补充简明扼要的演讲者备注"],
    ["核查版式", "用渲染与 VisFunc 检查幻灯片版式和图表是否存在重叠或截断"],
  ],
};
function syncStyleButtons(value) {
  if (!$("styleButtons")) return;
  for (const b of $("styleButtons").querySelectorAll("[data-style]"))
    b.setAttribute("aria-checked", String(b.dataset.style === value));
}
function applyZoom(value) {
  canvasZoom = Math.min(1.4, Math.max(0.75, Math.round(value * 100) / 100));
  $("canvas").style.setProperty("--zoom", String(canvasZoom));
  $("zoomSlider").value = Math.round(canvasZoom * 100);
  if(doc?.kind==="spreadsheet") deskTools.resize();
  if ($("zoomReset")) $("zoomReset").textContent = Math.round(canvasZoom * 100) + "%";
}
function renderCollabChips(kind) {
  const host = $("collabChips");
  if (!host) return;
  host.replaceChildren();
  for (const [label, prompt] of COLLAB_PRESETS[kind] || []) {
    const b = el("button", label);
    b.type = "button";
    b.onclick = () => {
      const box = $("ask").querySelector("textarea");
      if (!box) return;
      box.value = prompt;
      box.focus();
    };
    host.append(b);
  }
}
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function btn(text, fn, cls) {
  const b = el("button", text, cls);
  b.type = "button";
  b.onclick = () => job(fn);
  return b;
}
async function runOnce(button, fn) {
  if (button.getAttribute("aria-busy") === "true") return;
  button.setAttribute("aria-busy", "true");
  try {
    await job(fn);
  } finally {
    button.removeAttribute("aria-busy");
  }
}
let noticeTimer = 0;
function notice(text, tone = "info") {
  clearTimeout(noticeTimer);
  const panel = $("message");
  panel.firstElementChild.textContent = text;
  panel.dataset.tone = tone;
  panel.hidden = !text;
  if (tone === "success" && text) {
    const hide = () => {
      if (panel.matches(":hover, :focus-within")) noticeTimer = setTimeout(hide, 1500);
      else panel.hidden = true;
    };
    noticeTimer = setTimeout(hide, 6200);
  }
}
async function job(fn) {
  try {
    await fn();
  } catch (error) {
    notice(error.message || String(error));
  }
}
function rpc(action, args = {}) {
  if (doc?.kind === "spreadsheet" && doc.id === args.id) args.chartField = chartKey();
  const payload = JSON.stringify({action, ...args});
  return new Promise((resolve, reject) => {
    const finish = raw => {
      try {
        const result = JSON.parse(raw);
        if (!result.ok) throw Error(result.error);
        resolve(result.data);
      } catch (error) {
        reject(error);
      }
    };
    if (!api.submitEditorRequest) return api.request(payload, finish);
    const token = String(++requestNumber);
    replies.set(token, finish);
    try {
      api.submitEditorRequest(token, payload);
    } catch (error) {
      replies.delete(token);
      reject(error);
    }
  });
}
function colName(n) {
  let out = "";
  while (n) {
    n--;
    out = String.fromCharCode(65 + (n % 26)) + out;
    n = Math.floor(n / 26);
  }
  return out;
}
function parts(prefix) {
  const pattern = new RegExp("^" + prefix + "([1-9][0-9]*)(?:\\.|$)");
  return [
    ...new Set(
      Object.keys(doc.fields)
        .map((k) => pattern.exec(k))
        .filter(Boolean)
        .map((m) => Number(m[1])),
    ),
  ].sort((a, b) => a - b);
}
function fieldValue(key) {
  return drafts.get(key)?.value ?? doc.fields[key] ?? "";
}
const narrowEditor = matchMedia("(max-width: 720px)");
let wideCollab = true;
function setCollabVisible(visible) {
  $("collab").hidden = !visible;
  $("editor").classList.toggle("without-ai", !visible);
  $("aiToggle").setAttribute("aria-expanded", String(visible));
}
function fitCollab() {
  setCollabVisible(!narrowEditor.matches && wideCollab);
}
function initToolbar() {
  const toolbar = $("toolbar");
  if (!toolbar.showPopover) return;
  const more = el("button", "更多", "ghost");
  const menu = el("div");
  menu.id = "officeOverflow";
  menu.popover = "auto";
  menu.setAttribute("role", "group");
  menu.setAttribute("aria-label", "更多编辑工具");
  more.id = "moreTools";
  more.hidden = true;
  more.type = "button";
  more.setAttribute("aria-label", "更多编辑工具");
  $("aiToggle").setAttribute("aria-label", "Revon 协作");
  $("aiToggle").setAttribute("aria-controls", "collab");
  more.setAttribute("aria-controls", menu.id);
  more.setAttribute("aria-expanded", "false");
  more.popoverTargetElement = menu;
  toolbar.append(more);
  document.body.append(menu);
  menu.addEventListener("beforetoggle", event => {
    const opening = event.newState === "open";
    more.setAttribute("aria-expanded", String(opening));
    if (opening) {
      const box = more.getBoundingClientRect();
      menu.style.right = Math.max(8, Math.min(innerWidth - 278, innerWidth - box.right)) + "px";
      menu.style.top = box.bottom + 6 + "px";
    }
  });
  menu.addEventListener("click", event => {
    if (event.target.closest("button") && menu.matches(":popover-open")) menu.hidePopover();
  });
  const movable = ["slideTools", "playStart", "embedChart", "quickFormula",
    "freezeRow", "fitColumns", "chartDesign", "wordFont", "paragraphFormat", "styleButtons", "style", "add"].map($).filter(Boolean);
  const positions = movable.map(control => {
    const marker = document.createComment(control.id);
    control.before(marker);
    return marker;
  });
  let variant = "";
  function layout() {
    if (!doc || !toolbar.clientWidth) return;
    const key = doc.kind + "/" + toolbar.clientWidth;
    if (key === variant) return;
    variant = key;
    if (menu.matches(":popover-open")) menu.hidePopover();
    movable.forEach((control, i) => {
      if (control.parentElement === menu) positions[i].after(control);
    });
    more.hidden = true;
    toolbar.scrollLeft = 0;
    for (const control of movable) {
      if (toolbar.scrollWidth <= toolbar.clientWidth + 1) break;
      if (control.hidden) continue;
      more.hidden = false;
      menu.append(control);
    }
  }
  new ResizeObserver(layout).observe(toolbar);
  return layout;
}
const layoutToolbar = initToolbar();
narrowEditor.addEventListener("change", fitCollab);
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !event.isComposing && narrowEditor.matches &&
      !$("collab").hidden && !document.querySelector("dialog[open]") && !$("officeOverflow")?.matches(":popover-open")) {
    setCollabVisible(false);
    $("aiToggle").focus();
  }
});
function show(d, initialSection = 1) {
  refreshNumber++;
  drafts.clear();
  needsSync = false;
  conflicted = false;
  saveError = "";
  doc = d;
  applyZoom(1);
  api.presentationOpened(d.kind === "presentation");
  firstRow = firstCol = 1;
  selected = "";
  section = initialSection;
  $("conflict").close();
  $("home").hidden = true;
  $("editor").hidden = false;
  fitCollab();
  $("canvas").scrollTop = $("canvas").scrollLeft = $("outline").scrollTop = 0;
  redraw();
}
async function openFile(id) {
  const ticket = ++refreshNumber;
  await flush();
  if (ticket !== refreshNumber) return;
  const next = await rpc("open", {id});
  if (ticket !== refreshNumber) return;
  // A slow open can complete after another edit was made to the previous file.
  await flush();
  if (ticket !== refreshNumber || (doc?.id === id && doc.version > next.version)) return;
  show(next);
}
// Human-readable names for field addresses; raw keys stay internal.
const SLIDE_PARTS = {
  "": "标题", body: "正文", right: "右栏", notes: "备注", layout: "版式",
  hidden: "放映隐藏", transition: "切换效果", table: "表格", chart: "图表",
};
function fieldLabel(key) {
  let m;
  if (key === "title") return "文件名";
  if (key === "slideTheme") return "演示主题";
  if ((m = /^P(\d+)\.chart$/.exec(key))) return "第 " + m[1] + " 段图表";
  if ((m = /^P(\d+)(\.(?:style|format))?$/.exec(key)))
    return "第 " + m[1] + " 段" + (m[2] ? "样式" : "");
  if ((m = /^S(\d+)(?:\.(\w+))?$/.exec(key)) && (m[2] ?? "") in SLIDE_PARTS) {
    // Slide ids are stable, not positions: number by the current deck order.
    const at = doc?.slideOrder?.indexOf("S" + m[1]) ?? -1;
    return "第 " + (at >= 0 ? at + 1 : m[1]) + " 页" + SLIDE_PARTS[m[2] ?? ""];
  }
  if ((m = /^T(\d+)\.name$/.exec(key))) return "工作表 " + m[1] + " 名称";
  if ((m = /^T(\d+)\.chart( \/ \w+)?$/.exec(key))) return "工作表 " + m[1] + " 图表" + (m[2] || "");
  if (key.includes(":")) return "选区 " + key;
  if ((m = /^T(\d+)\.(.+)$/.exec(key))) return "工作表 " + m[1] + " · " + m[2];
  return "单元格 " + key;
}
// Per-field AI suggestions are labelled with the raw address (e.g. "B7").
function readableLabel(label) {
  return /^(?:title|slideTheme|P\d+(?:\.(?:style|format))?|S\d+(?:\.\w+)?|T\d+\.(?:name|chart|[A-Z]{1,2}\d+)|[A-Z]{1,2}\d+)$/.test(label)
    ? "修改" + fieldLabel(label)
    : label;
}
function countCharacters(text) {
  return text.replace(/\s/g, "").length;
}
function saveStatus() {
  if (!doc) return;
  const state = $("saveState");
  const message = conflicted ? "草稿待处理" : saveError ? "保存失败" :
    sending ? "保存中…" : drafts.size ? "编辑中…" : "本地已保存 · v" + doc.version;
  if (state.textContent !== message) state.textContent = message;
  state.title = saveError || message;
  state.classList.toggle("dirty", !!sending || drafts.size > 0);
  state.classList.toggle("failed", !!saveError || conflicted);
}
function status() {
  if (!doc) return;
  saveStatus();
  let detail = types[doc.kind];
  if (doc.kind === "document") {
    const chars = characterCount;
    const mins = Math.max(1, Math.ceil(chars / 400));
    detail = "字数 " + chars.toLocaleString("zh-CN") + (chars ? " · 约 " + mins + " 分钟阅读" : "");
  }
  if (doc.kind === "spreadsheet") {
    $("chartDesign").textContent = doc.fields[chartKey()] ? "图表设计" : activeRegion()?.recommendation ? "推荐图表" : "插入图表";
    updateFormulaBar();
    const raw = selected && selected !== "title" ? fieldValue(selected) : "";
    detail = selected && selected !== "title"
      ? selected.split(".").pop() + (raw ? " · " + raw : "")
      : "支持 SUM · AVERAGE · MIN · MAX · COUNT";
    if (selected?.startsWith(chartKey())) detail = fieldLabel(selected);
  }
  if (doc.kind === "presentation")
    detail =
      "第 " +
      (doc.slideOrder.indexOf("S" + section) + 1) +
      " / " +
      doc.slideOrder.length +
      " 页";
  $("detail").textContent = doc.kind === "spreadsheet" ? rangeSummary() || detail : detail;
  $("selection").textContent =
    "上下文 · " + (selected ? fieldLabel(selected) : "整份文件");
}
// Coalesce typing into one saved transaction (and one undo step) per pause.
const SAVE_DELAY = 700;
let flushTimer = 0;
function scheduleFlush() {
  clearTimeout(flushTimer);
  flushTimer = setTimeout(() => {
    flushTimer = 0;
    if (!composing && !conflicted) job(flush);
  }, SAVE_DELAY);
}
function queueEdit(key, value) {
  clearRange();
  if (doc.kind === "document" && /^P\d+$/.test(key)) {
    characterCount += countCharacters(value) - countCharacters(fieldValue(key));
    const current = $("outline").querySelector('[data-outline="' + CSS.escape(key) + '"]');
    if (current) current.textContent = value.slice(0, 40) || current.dataset.empty;
  }
  if (!drafts.has(key))
    drafts.set(key, { field: key, before: doc.fields[key] ?? null, value });
  else drafts.get(key).value = value;
  if (!sending && value === (doc.fields[key] ?? "")) drafts.delete(key);
  if (!drafts.size) saveError = "";
  status();
  if (!composing && !conflicted) scheduleFlush();
}
async function flush() {
  clearTimeout(flushTimer);
  flushTimer = 0;
  if (composing) throw Error("请先确认输入法候选词。");
  if (conflicted) throw Error("请先处理编辑冲突。");
  if (sending) {
    await sending;
    if (drafts.size) return flush();
    return;
  }
  if (!doc || !drafts.size) return;
  const id = doc.id,
    changes = [...drafts.values()].map((e) => ({ ...e }));
  submittedEdits = changes;
  saveError = "";
  const done = async () => {
    try {
      const base = doc;
      const d = await rpc("apply", {
        id,
        draft: true,
        args: {
          version: base.version,
          changes,
          label:
            "编辑" +
            fieldLabel(changes[0].field) +
            (changes.length > 1 ? " 等 " + changes.length + " 处" : ""),
        },
      });
      if (doc?.id !== id) return;
      if (d.baseVersion === base.version) d.fields = {...base.fields, ...d.fields};
      doc = d;
      for (const e of changes) {
        const newer = drafts.get(e.field);
        if (!newer) continue;
        if (newer.value === e.value) drafts.delete(e.field);
        else newer.before = e.value;
      }
      if (d.baseVersion !== base.version && d.version !== base.version && !composing) redraw();
      else {
        updateMeta(changes);
        updateCells();
        refreshChart();
      }
    } catch (error) {
      saveError = error.message;
      if (error.message.includes("字段已变化")) {
        conflicted = true;
        $("saveState").textContent = $("saveState").title = "草稿待处理";
        if (!$("conflict").open) $("conflict").showModal();
      }
      throw error;
    }
  };
  sending = done();
  saveStatus();
  try {
    await sending;
  } finally {
    sending = null;
    submittedEdits = [];
    saveStatus();
  }
  if (drafts.size) return flush();
}
function startComposition() {
  composing = true;
  clearTimeout(flushTimer);
}
function finishComposition(event) {
  composing = false;
  // Chromium may deliver the final input before compositionend. Collect the
  // confirmed value in either order, with a single debounced save.
  event.currentTarget.oninput();
  if (needsSync) {
    needsSync = false;
    job(sync);
  }
}
function editable(node, key) {
  node.dataset.field = key;
  node.value = fieldValue(key);
  node.onfocus = () => {
    clearRange();
    selected = key;
    if (doc.kind === "spreadsheet" && key !== "title") {
      const raw = fieldValue(key);
      if (node.value !== raw) node.value = raw;
      showCellSelection(node);
      return;
    }
    status();
    if (doc.kind === "document") {
      ribbon.syncFormat();
      const outline = $("outline");
      const previous = outline.querySelector("[aria-current]");
      previous?.removeAttribute("aria-current");
      const current = outline.querySelector('[data-outline="' + CSS.escape(key) + '"]');
      if (current) {
        current.setAttribute("aria-current", "location");
        current.scrollIntoView({block: "nearest"});
      }
    }
  };
  node.addEventListener("compositionstart", startComposition);
  node.addEventListener("compositionend", finishComposition);
  node.oninput = event => {
    if (composing || event?.isComposing) return;
    if (!nativeParagraphSizing && node.tagName === "TEXTAREA" && doc.kind === "document") fit(node);
    queueEdit(key, node.value);
    if (doc.kind === "presentation") updateSlidePreview(key);
  };
  node.onblur = () => {
    if (!composing && !conflicted) job(flush);
    if (doc?.kind === "spreadsheet" && key !== "title")
      queueMicrotask(() => { if (node.isConnected) updateCell(node); });
  };
  return node;
}
let selectionFrame = 0;
let focusedCell = null;
function showCellSelection(node) {
  // Commit the active address immediately. Coalesce decoration during key repeat.
  $("cellAddress").value = node.dataset.field.split(".").pop();
  focusedCell = node;
  if (!selectionFrame) selectionFrame = requestAnimationFrame(() => {
    selectionFrame = 0;
    const current = focusedCell;
    focusedCell = null;
    if (current.isConnected && selected === current.dataset.field && doc?.kind === "spreadsheet") {
      crosshair(current);
      status();
    }
  });
}
function crosshair(node) {
  const cell = node.closest("td"),
    table = node.closest("table");
  if (!cell || !table) return;
  const column = table.rows[0].cells[cell.cellIndex];
  const row = cell.parentElement.cells[0];
  if (table.activeColumn !== column) {
    table.activeColumn?.classList.remove("active");
    column.classList.add("active");
    table.activeColumn = column;
  }
  if (table.activeRow !== row) {
    table.activeRow?.classList.remove("active");
    row.classList.add("active");
    table.activeRow = row;
  }
}
function fit(node) {
  node.style.height = "auto";
  node.style.height = Math.max(node.scrollHeight, 32) + "px";
}
function ago(seconds) {
  const diff = Date.now() / 1000 - seconds;
  if (diff < 60) return "刚刚";
  if (diff < 3600) return Math.floor(diff / 60) + " 分钟前";
  if (diff < 86400) return Math.floor(diff / 3600) + " 小时前";
  if (diff < 86400 * 7) return Math.floor(diff / 86400) + " 天前";
  return new Date(seconds * 1000).toLocaleDateString();
}
function typeBadge(kind, node = document.createElement("span")) {
  node.className = "type " + kind;
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", types[kind]);
  node.title = types[kind];
  return node;
}
function renderRecent() {
  const root = $("recent");
  root.replaceChildren();
  const filtered =
    recentFilter === "all"
      ? recentRows
      : recentRows.filter((row) => row.kind === recentFilter);
  for (const row of filtered) {
    const b = btn(
      "",
      () => openFile(row.id),
      "recent",
    );
    b.append(
      typeBadge(row.kind),
      el("strong", row.title),
      row.pending
        ? el("small", row.pending + " 条待审建议", "pill")
        : el("small", "v" + row.version),
      el("small", ago(row.modified)),
    );
    root.append(b);
  }
  if (!filtered.length)
    root.append(
      el(
        "p",
        recentRows.length ? "该分类下暂无文件。" : "当前工作区还没有办公文件。",
        "empty",
      ),
    );
}
async function home() {
  await flush();
  const ticket = ++refreshNumber;
  if (doc) {
    clearCanvas();
    $("history").replaceChildren();
    $("proposals").replaceChildren();
  }
  doc = null;
  api.rememberPosition?.("", 1, "");
  api.presentationOpened(false);
  selected = "";
  $("editor").hidden = true;
  $("home").hidden = false;
  const rows = await rpc("list");
  if (ticket !== refreshNumber || doc) return;
  recentRows = rows;
  renderRecent();
}
async function action(kind, args, enterSection) {
  const id = doc.id;
  await flush();
  if (doc?.id !== id) return;
  const version = doc.version;
  const d = await rpc(kind, { id, args });
  if (doc?.id === id && doc.version <= d.version) {
    doc = d;
    if (enterSection) {
      section = enterSection;
      firstRow = firstCol = 1;
      selected = "";
    }
    if ((kind === "reject" || kind === "mode") && d.version === version + (args.ids?.length || 1)) updateMeta();
    else redraw();
  }
}
async function settleAll(kind) {
  const file = doc.id;
  const ids = doc.pending.map((p) => p.id);
  const panel = $("proposals");
  if (!ids.length || panel.hasAttribute("aria-busy")) return;
  panel.setAttribute("aria-busy", "true");
  try {
    await flush();
    if (doc?.id === file) await action(kind, {ids, version:doc.version});
  } finally {
    panel.removeAttribute("aria-busy");
  }
}
// Scroll a field into view (switching slide/sheet when needed) and focus it.
async function reveal(field) {
  const slide = /^S(\d+)/.exec(field),
    sheet = /^T(\d+)\./.exec(field);
  const target = slide ? Number(slide[1]) : sheet ? Number(sheet[1]) : 1;
  if ((slide || doc.kind === "spreadsheet") && section !== target) {
    await flush();
    section = target;
    redraw();
  }
  const find = () =>
    $("canvas").querySelector('[data-field="' + CSS.escape(field) + '"]');
  let node = find();
  const ref = /([A-Z]{1,2})(\d+)$/.exec(field);
  if (!node && doc.kind === "spreadsheet" && ref) {
    // Outside the rendered window: scroll the grid to the cell.
    firstCol = [...ref[1]].reduce((v, ch) => v * 26 + ch.charCodeAt(0) - 64, 0);
    firstRow = Number(ref[2]);
    redraw();
    node = find();
  }
  const motion = matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
  node?.scrollIntoView({ block: "center", behavior: motion });
  node?.focus({ preventScroll: true });
}
// One reviewed edit: before/after text, or a summary for structured values (charts).
function changeRow(e, withLabel) {
  const row = el("div", undefined, "change");
  if (withLabel) row.append(el("small", fieldLabel(e.field)));
  const summary = chartChangeText(e);
  if (summary !== null) row.append(el("p", summary, "summary"));
  else {
    if (e.before) row.append(el("del", e.before));
    row.append(e.value === null ? el("em", "删除此项") : el("ins", e.value));
  }
  return row;
}
function pendingFields() {
  const fields = new Map();
  for (const p of doc.pending)
    for (const e of p.changes) if (!fields.has(e.field)) fields.set(e.field, p);
  return fields;
}
function updateFieldHints(suggested, changes) {
  const canvas = $("canvas");
  const nodes = changes
    ? changes.map(e => canvas.querySelector('[data-field="' + CSS.escape(e.field) + '"]')).filter(Boolean)
    : canvas.querySelectorAll("[data-field]");
  for (const node of nodes) {
    const p = suggested.get(node.dataset.field);
    node.classList.toggle("suggested", Boolean(p));
    const proposed = p?.changes.find((e) => e.field === node.dataset.field);
    node.title = p
      ? "Revon 建议：" + (proposed?.value ?? "删除") + "（在右侧审阅）"
      : "";
    if (node.dataset.hint === undefined) node.dataset.hint = node.placeholder;
    node.placeholder =
      p && !node.value && proposed?.value ? proposed.value : node.dataset.hint;
  }
}
function updateMeta(changes) {
  const suggested = pendingFields();
  const outline = $("outline");
  const labels = changes
    ? changes.map(e => outline.querySelector('[data-outline="' + CSS.escape(e.field) + '"]')).filter(Boolean)
    : outline.querySelectorAll("[data-outline]");
  for (const item of labels) {
    const key = item.dataset.outline;
    const label = doc.fields[key] || item.dataset.empty;
    const heading =
      doc.kind === "document" && doc.fields[key + ".style"] === "heading";
    item.textContent = item.dataset.prefix + label.slice(0, 40);
    item.title = label.slice(0,160);
    item.classList.toggle("heading", heading);
    item.classList.toggle(
      "suggested",
      suggested.has(key) || suggested.has(key + ".body"),
    );
  }
  updateFieldHints(suggested, changes);
  if (doc.kind === "document") deskTools.refilter();
  const list = $("proposals");
  list.replaceChildren();
  $("proposalCount").textContent = doc.pending.length
    ? String(doc.pending.length)
    : "";
  if (doc.pending.length > 1) {
    const bulk = el("div", undefined, "bulk");
    bulk.append(
      btn("全部接受", () => settleAll("accept"), "accept"),
      btn("全部拒绝", () => settleAll("reject")),
    );
    list.append(bulk);
  }
  for (const p of doc.pending) {
    const single =
      p.changes.length === 1 && readableLabel(p.label) !== p.label;
    const item = el("div", undefined, "proposal" + (single ? " single" : ""));
    if (single) {
      const e = p.changes[0],
        head = el("div", undefined, "single-head");
      const jump = btn(fieldLabel(e.field), () => reveal(e.field), "field");
      jump.title = "定位到" + fieldLabel(e.field);
      const yes = btn("✓", () => action("accept", { id: p.id }), "icon accept");
      const no = btn("✕", () => action("reject", { id: p.id }), "icon");
      yes.setAttribute("aria-label", "接受" + readableLabel(p.label));
      no.setAttribute("aria-label", "拒绝" + readableLabel(p.label));
      head.append(jump, yes, no);
      item.append(head, changeRow(e, false));
      addChartReviews(item, p);
      list.append(item);
      continue;
    }
    item.append(el("strong", readableLabel(p.label)));
    for (const e of p.changes.slice(0, 5)) item.append(changeRow(e, true));
    if (p.changes.length > 5)
      item.append(el("small", "共 " + p.changes.length + " 处"));
    addChartReviews(item, p);
    const acts = el("div", undefined, "actions");
    acts.append(
      btn("接受", () => action("accept", { id: p.id }), "accept"),
      btn("拒绝", () => action("reject", { id: p.id })),
    );
    item.append(acts);
    list.append(item);
  }
  if (!doc.pending.length) list.append(el("p", "暂无待处理建议", "quiet"));
  $("mode").value = doc.mode;
  for (const b of document.querySelectorAll("[data-mode]"))
    b.setAttribute("aria-checked", String(b.dataset.mode === doc.mode));
  $("history").replaceChildren(
    ...doc.history.map((h) => {
      const row = el("p", undefined, h.undone ? "undone" : "");
      row.append(
        el("b", h.author === "ai" ? "Revon" : "你", h.author),
        el("span", readableLabel(h.label) + (h.undone ? "（已撤销）" : "")),
      );
      if (h.author === "ai" && !h.undone) {
        const undo = btn(
          "撤销",
          () => action("undo", { author: "ai", version: h.version }),
          "mini",
        );
        undo.setAttribute("aria-label", "撤销 " + readableLabel(h.label));
        row.append(undo);
      }
      return row;
    }),
  );
  $("undo").disabled = !doc.history.some(
    (h) => h.author === "user" && !h.undone,
  );
  $("undoAI").disabled = !doc.history.some(
    (h) => h.author === "ai" && !h.undone,
  );
  status();
}
function updateCell(node) {
  const k = node.dataset.field;
  const raw = fieldValue(k);
  const shown = drafts.has(k) ? raw : (doc.computed[k] ?? raw);
  const numeric = /^[+-]?(?:(?:0|[1-9]\d{0,14})(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?$/.test(shown.trim())
    && Number.isFinite(Number(shown));
  node.classList.toggle("num", numeric);
  node.classList.toggle("formula", raw.startsWith("="));
  node.classList.toggle("error", shown === "#ERROR!");
  if (node === document.activeElement && document.hasFocus()) return;
  const display = node === document.activeElement ? raw : numeric ? formatNumber(shown) : shown;
  if (node.value !== display) node.value = display;
}
function updateCells() {
  if (doc?.kind === "spreadsheet")
    $("canvas").querySelectorAll("td input[data-field]").forEach(updateCell);
}
// Display-only rounding; the cell keeps its exact value and shows it on focus.
const numberFormats = [
  new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }),
  new Intl.NumberFormat("zh-CN", { maximumSignificantDigits: 4 }),
];
function formatNumber(text) {
  const n = Number(text);
  return numberFormats[n !== 0 && Math.abs(n) < 1 ? 1 : 0].format(n);
}
function clearCanvas() {
  const canvas = $("canvas");
  const board = canvas.querySelector(".deck-board.edit");
  if (board) slideResize.unobserve(board);
  slideThumbnails.disconnect();
  canvas.replaceChildren();
  $("outline").replaceChildren();
}
function redraw() {
  clearRange();
  const active = document.activeElement,
    key = active?.dataset.field,
    offset = key ? active.selectionStart : null,
    end = key ? active.selectionEnd : null,
    direction = key ? active.selectionDirection : null;
  const canvas = $("canvas"),
    oldScroll = canvas.scrollTop,
    oldX = canvas.scrollLeft,
    left = $("outline"),
    outlineScroll = left.scrollTop;
  editable($("title"), "title");
  const kind = doc.kind;
  typeBadge(kind, $("kindIcon"));
  $("style").hidden = true;
  if ($("styleButtons")) $("styleButtons").hidden = kind !== "document";
  $("sheetAddress").hidden = kind !== "spreadsheet";
  $("zoomControls").hidden = false;
  renderCollabChips(kind);
  $("formulaBar").hidden = $("quickFormula").hidden = kind !== "spreadsheet";
  $("chartDesign").hidden = kind !== "spreadsheet";
  $("embedChart").hidden = kind === "spreadsheet";
  $("play").hidden = kind !== "presentation";
  $("playStart").hidden = $("slideTools").hidden = kind !== "presentation";
  $("add").textContent = {
    document: "添加段落",
    spreadsheet: "添加工作表",
    presentation: "添加幻灯片",
  }[kind];
  clearCanvas();
  canvas.classList.toggle("grid", kind === "spreadsheet");
  left.className = "k-" + kind;
  $("editor").dataset.kind = kind;
  deskTools.update();
  if (kind === "document") {
    left.append(el("h3", "文档大纲"));
    ribbon.outline(left);
    const paper = el("div", undefined, "paper");
    canvas.append(paper);
    characterCount = 0;
    const paragraphs = parts("P");
    let group = paper, number = 0;
    for (const [index, n] of paragraphs.entries()) {
      if (nativeParagraphSizing && paragraphs.length > 80 && index % 16 === 0) {
        group = el("div", undefined, "paper-block");
        paper.append(group);
      }
      const k = "P" + n,
        style = doc.fields[k + ".style"] || "paragraph",
        input = editable(el("textarea", undefined, style), k);
      input.rows = 1;
      characterCount += countCharacters(input.value);
      input.placeholder = style === "heading" ? "标题" : "输入段落…";
      input.setAttribute("aria-label", "段落 " + n);
      input.addEventListener("keydown", (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !e.isComposing && !composing) {
          e.preventDefault();
          job(appendPart);
        }
      });
      number = style === "numbered" ? number + 1 : 0;
      const content = ribbon.paragraph(input, k, style, number);
      group.append(content);
      const chart = doc.embedded?.[k + ".chart"];
      if (chart) {
        const figure = chartGraphic(chart);
        figure.ondblclick = () => job(() => openEmbed(k + ".chart"));
        figure.onclick = () => { selected = k + ".chart"; status(); };
        group.append(figure);
      }
      const item = btn("", () => {
        (style === "table" ? content : input).focus();
      });
      Object.assign(item.dataset, {
        outline: k,
        empty: "段落 " + n,
        prefix: style === "table" ? "▦  " : "",
      });
      left.append(item);
    }
    // Measure the completed page once instead of forcing layout for every paragraph.
    if (!nativeParagraphSizing) {
      const inputs = Array.from(paper.querySelectorAll("textarea"));
      const heights = inputs.map(input => Math.max(input.scrollHeight, 32));
      inputs.forEach((input, index) => { input.style.height = heights[index] + "px"; });
    }
  } else if (kind === "presentation") {
    renderDeck(left, canvas);
  } else {
    left.append(el("h3", "工作表"));
    const ids = [...new Set([1, ...parts("T")])];
    if (!ids.includes(section)) section = 1;
    for (const n of ids) {
      const sheetBtn = btn(
        doc.fields["T" + n + ".name"] || "Sheet" + n,
        async () => {
          await flush();
          section = n;
          selected = "";
          firstCol = firstRow = 1;
          redraw();
        },
        n === section ? "on" : "",
      );
      sheetBtn.title = "双击重命名工作表";
      sheetBtn.ondblclick = () => {
        if (!$("renameSheetDialog")) return;
        renamingSheet = n;
        $("renameSheetInput").value = doc.fields["T" + n + ".name"] || "Sheet" + n;
        $("renameSheetDialog").showModal();
        $("renameSheetInput").focus();
        $("renameSheetInput").select();
      };
      left.append(sheetBtn);
    }
    const addSheet = btn("", appendPart, "sheet-plus");
    addSheet.setAttribute("aria-label", "新建工作表");
    addSheet.title = "新建工作表";
    addSheet.textContent = "+";
    addSheet.onclick = () => runOnce(addSheet, appendPart);
    left.append(addSheet);
    const table = el("table");
    const chartHost = el("section");
    chartHost.id = "sheetChart";
    canvas.append(chartHost,table);
    deskTools.buildGrid(table);
    refreshChart();
  }
  if (!slideShow) api.rememberPosition?.(doc.id, section, "");
  updateMeta();
  ribbon.update();
  layoutToolbar?.();
  canvas.scrollTop = oldScroll;
  canvas.scrollLeft = oldX;
  left.scrollTop = outlineScroll;
  if (kind === "presentation") left.querySelector(".slide-thumb.on")?.scrollIntoView({block: "nearest"});
  if (key) {
    const target = document.querySelector(
      '[data-field="' + CSS.escape(key) + '"]',
    );
    if (target) {
      target.focus({ preventScroll: true });
      if (offset != null && target.setSelectionRange) target.setSelectionRange(offset, end, direction);
    }
  }
}
async function sync() {
  if (composing || conflicted) {
    needsSync = true;
    return;
  }
  if (!doc) return home();
  const id = doc.id;
  await flush();
  if (doc?.id !== id) return;
  const d = await rpc("open", { id });
  if (doc?.id !== id || d.version <= doc.version) return;
  if (composing || conflicted) {
    needsSync = true;
    return;
  }
  doc = d;
  redraw();
}
async function appendPart() {
  await flush();
  if (doc.kind === "presentation") return arrangeSlide("insert");
  const id = doc.id;
  const kind = doc.kind,
    prefix = { document: "P", spreadsheet: "T" }[kind];
  const n = Math.max(kind === "spreadsheet" ? 1 : 0, ...parts(prefix)) + 1;
  const key = prefix + n + (kind === "spreadsheet" ? ".name" : "");
  await action("apply", {
    version: doc.version,
    changes: [
      {
        field: key,
        before: null,
        value: kind === "spreadsheet" ? "Sheet" + n : "",
      },
    ],
    label: $("add").textContent,
  }, n);
  if (doc?.id !== id) return;
  const target = kind === "spreadsheet" ? sheetPrefix() + "A1" : key;
  $("canvas").querySelector('[data-field="' + target + '"]')?.focus();
}
async function ask(form) {
  await flush();
  const input = form.querySelector("textarea,input"),
    prompt = input.value.trim();
  if (!prompt) return;
  const result = await new Promise((resolve) =>
    api.ask(doc?.id || "", selected || (doc?.kind === "presentation" ? "S" + section : ""), prompt, resolve),
  );
  if (result) throw Error(result);
  input.value = "";
  notice("已发送给 Work。");
}
async function initializeEditor() {
  try {
    const raw = api.recoveryState && await new Promise(resolve => api.recoveryState(resolve));
    if (!raw) {
      await home();
      return;
    }
    const state = JSON.parse(raw);
    const file = await rpc("open", { id: state.id });
    show(file, state.section);
    if (state.slide && file.kind === "presentation") await startSlideShow(false, state.slide);
  } catch (error) {
    api.setSlideShow?.(false);
    if (!doc) await home();
    notice("恢复办公页面时遇到问题，" + error.message);
  } finally {
    api.initialized();
  }
}
function connect(attempt = 0) {
  if (typeof QWebChannel === "undefined" || !window.qt?.webChannelTransport) {
    if (attempt < 50) return setTimeout(() => connect(attempt + 1), 100);
    notice("无法连接到桌面端办公桥接，请重新加载页面。", "offline");
    return;
  }
  new QWebChannel(qt.webChannelTransport, (channel) => {
    api = channel.objects.office;
    if (!api) {
      if (attempt < 50) return setTimeout(() => connect(attempt + 1), 100);
      notice("办公服务对象未就绪，请重新加载页面。", "offline");
      return;
    }
    api.editorReplied?.connect((token, raw) => {
      const finish = replies.get(token);
      replies.delete(token);
      if (finish) finish(raw);
    });
    api.updated.connect(() => job(sync));
    api.importing?.connect(() => {
      $("pick").disabled = true;
      $("pick").setAttribute("aria-busy", "true");
      $("pick").querySelector("strong").textContent = "正在读取…";
    });
    api.imported.connect((raw) => {
      $("pick").disabled = false;
      $("pick").removeAttribute("aria-busy");
      $("pick").querySelector("strong").textContent = "导入本地文件";
      const r = JSON.parse(raw);
      if (r.ok) {
        if (doc) {
          if (r.data.reader) {
            rpc("closeReader", {reader:r.data.reader}).catch(()=>{});
            return notice("当前正在编辑其他文件，已取消大文件只读预览。");
          }
          notice("导入已完成，可在办公主页打开副本。", "success");
          return;
        }
        if (r.data.reader) return ribbon.read(r.data);
        show(r.data);
        const summary = r.data.importSummary || {};
        const detail = summary.tables ? " · " + summary.tables + " 张表格" : "";
        const hint = summary.extension === ".pdf" ? "已提取 PDF 文字层" :
          r.data.kind === "document" ? "已导入文字和结构" : "已创建可编辑副本";
        const media = r.data.kind === "document" && /^\.(?:doc|dot|odt|rtf)/.test(summary.extension || "")
          ? "。图片以说明代替，复杂版式可能简化。" : "。";
        notice(hint + detail + media + "原文件保留。", "success");
      } else notice(r.error);
    });
    api.openDocument.connect(id => job(() => openFile(id)));
    api.agentStatus.connect((s) => {
      $("agentState").textContent = s || "";
    });
    job(initializeEditor);
  });
}
$("back").onclick = () => job(home);
$("dismiss").onclick = () => notice("");
$("pick").onclick = () => api.pickFile();
document.querySelectorAll("[data-create]").forEach(
  (b) =>
    (b.onclick = () =>
      runOnce(b, async () => {
        const kind = b.dataset.create;
        show(await rpc("create", { kind, title: "未命名" + types[kind] }));
        $("title").focus();
        $("title").select();
      })),
);
$("add").onclick = () => runOnce($("add"), appendPart);
bindChartDesign();
bindFind();
bindEmbed();
bindSlideControls();
bindFormulaBar();
$("style").onchange = () =>
  job(async () => {
    const key = ribbon.paragraphKey();
    syncStyleButtons($("style").value);
    queueEdit(key + ".style", $("style").value);
    await flush();
    redraw();
  });
if ($("styleButtons")) {
  for (const b of $("styleButtons").querySelectorAll("[data-style]")) {
    b.onclick = () => {
      $("style").value = b.dataset.style;
      $("style").onchange();
    };
  }
}
if ($("zoomOut")) {
  $("zoomOut").onclick = () => applyZoom(canvasZoom - 0.1);
  $("zoomReset").onclick = () => applyZoom(1);
  $("zoomIn").onclick = () => applyZoom(canvasZoom + 0.1);
}
if ($("renameSheetDialog")) {
  const commitRename = () =>
    job(async () => {
      const name = $("renameSheetInput").value.trim();
      if (!name || !renamingSheet || !doc) return;
      const key = "T" + renamingSheet + ".name";
      $("renameSheetDialog").close();
      await action("apply", {
        version: doc.version,
        changes: [{ field: key, before: doc.fields[key] ?? null, value: name }],
        label: "重命名工作表为 " + name,
      });
    });
  $("renameSheetCancel").onclick = () => $("renameSheetDialog").close();
  $("renameSheetSave").onclick = commitRename;
  $("renameSheetInput").onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      commitRename();
    }
  };
}
const askBox = $("ask")?.querySelector("textarea");
if (askBox) {
  askBox.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      $("ask").requestSubmit();
    }
  });
}
for (const b of document.querySelectorAll("[data-mode]"))
  b.onclick = () => {
    $("mode").value = b.dataset.mode;
    $("mode").onchange();
  };
// Leaving the page (workspace switch, hiding Office) saves pending typing.
document.addEventListener("visibilitychange", () => {
  if (document.hidden && drafts.size && !composing && !conflicted) job(flush);
});
$("mode").onchange = () =>
  job(() => action("mode", { value: $("mode").value }));
$("undo").onclick = () => job(() => action("undo", { author: "user" }));
$("undoAI").onclick = () => job(() => action("undo", { author: "ai" }));
$("aiToggle").onclick = () => {
  const visible = $("collab").hidden;
  if (!narrowEditor.matches) wideCollab = visible;
  setCollabVisible(visible);
};
$("export").onclick = () =>
  runOnce($("export"), async () => {
    await flush();
    notice("已导出到 " + (await rpc("export", { id: doc.id })), "success");
  });
for (const id of ["ask", "homeAsk"])
  $(id).onsubmit = (e) => {
    e.preventDefault();
    job(() => ask($(id)));
  };
$("goCell").onclick = () =>
  job(async () => {
    const ref = $("cellAddress").value.trim().toUpperCase(),
      m = /^([A-Z]{1,2})([1-9]\d{0,3})$/.exec(ref);
    if (ref.split(":").length === 2) return selectRegion(...ref.split(":"), true);
    if (!m) throw Error("请输入 A1 至 ZZ9999 的地址。");
    await flush();
    firstCol = [...m[1]].reduce((v, ch) => v * 26 + ch.charCodeAt(0) - 64, 0);
    firstRow = Number(m[2]);
    redraw();
    focusCell(firstCol, firstRow);
  });
$("cellAddress").onkeydown = (e) => {
  if (e.key === "Enter" && !e.isComposing && !composing) {
    e.preventDefault();
    $("goCell").click();
  }
};
if ($("homeChips")) {
  for (const chip of $("homeChips").querySelectorAll("[data-prompt]")) {
    chip.onclick = () => {
      const input = $("homeAsk").querySelector("input");
      if (!input) return;
      input.value = chip.dataset.prompt;
      input.focus();
    };
  }
}
if ($("recentFilter")) {
  for (const tab of $("recentFilter").querySelectorAll("[data-filter]")) {
    tab.onclick = () => {
      recentFilter = tab.dataset.filter;
      for (const other of $("recentFilter").querySelectorAll("[data-filter]"))
        other.setAttribute("aria-selected", String(other === tab));
      renderRecent();
    };
  }
}
$("useLatest").onclick = () =>
  job(async () => {
    const d = await rpc("open", { id: doc.id });
    show(d);
  });
$("useDraft").onclick = () =>
  job(async () => {
    doc = await rpc("open", { id: doc.id });
    for (const e of drafts.values()) e.before = doc.fields[e.field] ?? null;
    conflicted = false;
    $("conflict").close();
    await flush();
    redraw();
  });
$("conflict").oncancel = (e) => e.preventDefault();
document.addEventListener("keydown", (e) => {
  if (!composing && !e.isComposing && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
    e.preventDefault();
    job(flush);
  }
});
ribbon.bind();
deskTools.bind();
connect();
