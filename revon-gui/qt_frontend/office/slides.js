"use strict";

let slideShow = null;
let startingShow = false;
const slideHints = {title: "幻灯片标题", body: "正文", right: "右栏正文"};
const slideField = (page, role) => role === "title" ? page : page + "." + role;

function slideBoard(file, page, mode) {
  const fields = file.fields, design = file.slideDesign;
  const table = fields[page + ".table"];
  const chart = file.embedded?.[page + ".chart"];
  const variant = Number(!!fields[page + ".right"]) + 2 * Number(!!(table || chart));
  const scene = design.layouts[fields[page + ".layout"] || "content"][variant];
  const theme = design.themes[fields.slideTheme || "paper"];
  const board = el("div", undefined, "deck-board " + mode);
  board.style.backgroundColor = theme.background;
  board.style.color = theme.ink;
  function place(node, [x, y, w, h]) {
    Object.assign(node.style, {left: x / 9.6 + "%", top: y / 5.4 + "%",
      width: w / 9.6 + "%", height: h / 5.4 + "%"});
    board.append(node);
  }
  const accent = el("span", undefined, "deck-accent");
  accent.style.backgroundColor = theme.accent;
  place(accent, scene.accent);
  for (const [role, box] of Object.entries(scene.boxes)) {
    const key = slideField(page, role);
    let node;
    if (mode === "edit") {
      node = editable(el("textarea"), key);
      node.setAttribute("aria-label", slideHints[role]);
      node.placeholder = slideHints[role];
    } else {
      node = el("span", mode === "mini" ? (fields[key] || "").slice(0, 120) : fields[key] || "");
      if (mode === "mini") node.dataset.preview = key;
    }
    node.className = "deck-text deck-" + role;
    node.dataset.fontSize = box[4];
    node.style.fontSize = box[4] / 9.6 + "cqw";
    place(node, box);
  }
  if (table) {
    const rows = JSON.parse(table), grid = el("div", undefined, "deck-table");
    grid.style.gridTemplateColumns = "repeat(" + rows[0].length + ", minmax(0, 1fr))";
    grid.style.gridTemplateRows = "repeat(" + rows.length + ", minmax(0, 1fr))";
    grid.setAttribute("role", "table");
    for (const [i, row] of rows.entries()) {
      const line = el("div", undefined, "deck-row");
      line.setAttribute("role", "row");
      for (const value of row) {
        const cell = el("span", value);
        cell.dataset.fontSize = "20";
        cell.setAttribute("role", i ? "cell" : "columnheader");
        if (i === 0) Object.assign(cell.style, {color: theme.background, background: theme.accent});
        line.append(cell);
      }
      grid.append(line);
    }
    if (mode === "edit") {
      grid.title = "双击编辑表格";
      grid.onclick = () => { selected = page + ".table"; status(); };
      grid.ondblclick = () => $("editSlideTable").click();
    }
    place(grid, chart ? [54, 225, 400, 265] : scene.table);
  }
  if (chart) {
    const graphic = chartGraphic(chart);
    place(graphic, table ? [470, 225, 436, 265] : scene.table);
    if (mode === "edit") {
      graphic.onclick = () => { selected = page + ".chart"; status(); };
      graphic.ondblclick = () => job(() => openEmbed(page + ".chart"));
    }
  }
  return board;
}

// Only measure the active full-sized canvas. Thumbnails never trigger layout fitting.
function fitSlideText(board) {
  if (!board?.isConnected || !board.clientWidth) return;
  // Measure all overflowing fields together, including table cells, before writing sizes.
  let fields = Array.from(board.querySelectorAll("[data-font-size]"),
    node => ({node, size: Number(node.dataset.fontSize)}));
  while (fields.length) {
    for (const field of fields) {
      field.node.style.fontSize = field.size / 9.6 + "cqw";
    }
    fields = fields.filter(({node, size}) => size > 10 &&
      (node.scrollHeight > node.clientHeight + 1 || node.scrollWidth > node.clientWidth + 1));
    for (const field of fields) field.size = Math.max(10, field.size * .9);
  }
}
const slideResize = new ResizeObserver(entries => {
  for (const {target} of entries) fitSlideText(target);
});
let slideFitFrame = 0;

function loadThumbnail(thumb) {
  if (!thumb.isConnected || doc?.kind !== "presentation" || !thumb.lastElementChild?.hasAttribute("data-lazy")) return;
  thumb.lastElementChild.replaceWith(slideBoard(doc, thumb.dataset.slide, "mini"));
  slideThumbnails.unobserve(thumb);
}
const slideThumbnails = new IntersectionObserver(entries => {
  for (const entry of entries) if (entry.isIntersecting) loadThumbnail(entry.target);
}, {root: document.getElementById("outline"), rootMargin: "260px 0px"});

function updateSlidePreview(key) {
  if (key.endsWith(".notes")) return;
  const node = $("outline").querySelector('[data-preview="' + CSS.escape(key) + '"]');
  if (node) node.textContent = fieldValue(key).slice(0, 120);
  const thumb = $("outline").querySelector('[data-slide="' + CSS.escape(key) + '"]');
  if (thumb) thumb.setAttribute("aria-label", thumb.firstChild.title + " " + fieldValue(key));
  if (!slideFitFrame) slideFitFrame = requestAnimationFrame(() => {
    slideFitFrame = 0;
    fitSlideText($("canvas").querySelector(".deck-board.edit"));
  });
}

let navigationTicket = 0;
async function chooseSlide(page) {
  const ticket = ++navigationTicket, id = doc.id;
  await flush();
  if (ticket !== navigationTicket || doc?.id !== id || slideShow || !doc.slideOrder.includes(page)) return;
  const outline = $("outline");
  const previous = outline.querySelector(".slide-thumb.on");
  const current = outline.querySelector('[data-slide="' + CSS.escape(page) + '"]');
  if (!current) return;
  section = Number(page.slice(1));
  selected = page;
  if (previous !== current) {
    previous?.classList.remove("on");
    previous?.removeAttribute("aria-current");
    if (previous) previous.tabIndex = -1;
    current.classList.add("on");
    current.setAttribute("aria-current", "page");
    current.tabIndex = 0;
    loadThumbnail(current);
    renderActiveSlide(outline, $("canvas"));
    updateFieldHints(pendingFields());
    api.rememberPosition?.(doc.id, section, "");
  }
  current.focus({preventScroll: true});
  current.scrollIntoView({block: "nearest"});
  status();
}

async function arrangeSlide(command, index, source) {
  await flush();
  const old = doc, key = source || "S" + section, at = old.slideOrder.indexOf(key);
  const result = await rpc("arrange", {id: old.id, args: {version: old.version, slide: key, command, index}});
  if (doc?.id !== old.id) return;
  let next = key;
  if (command === "insert" || command === "duplicate") next = result.slideOrder.find(k => !old.slideOrder.includes(k));
  if (command === "delete") next = result.slideOrder[Math.min(at, result.slideOrder.length - 1)];
  doc = result;
  section = Number(next.slice(1));
  selected = next;
  redraw();
  $("outline").querySelector(".on")?.scrollIntoView({block: "nearest"});
}

function renderDeck(outline, canvas) {
  const ids = doc.slideOrder;
  if (!ids.includes("S" + section)) section = ids.length ? Number(ids[0].slice(1)) : 1;
  const key = "S" + section;
  for (const id of ["slideLayout", "slideTransition", "editSlideTable", "play", "playStart"])
    $(id).disabled = !ids.length;
  outline.append(el("h3", "幻灯片"));
  if (!ids.length) { canvas.append(el("p", "添加第一张幻灯片。")); return; }
  const commands = el("div", undefined, "slide-commands");
  for (const [label, hint, fn, disabled] of [
    ["↑", "上移当前页", () => arrangeSlide("move", ids.indexOf("S" + section) - 1), false],
    ["↓", "下移当前页", () => arrangeSlide("move", ids.indexOf("S" + section) + 1), false],
    ["复制", "复制当前页", () => arrangeSlide("duplicate"), false],
    ["删除", "删除当前页", () => arrangeSlide("delete"), ids.length === 1]
  ]) {
    const button = btn(label, fn);
    button.title = hint;
    button.setAttribute("aria-label", hint);
    button.disabled = disabled;
    commands.append(button);
  }
  outline.append(commands);
  for (const [i, id] of ids.entries()) {
    const hidden = doc.fields[id + ".hidden"] === "true";
    const label = "第 " + (i + 1) + " 页" + (hidden ? " · 已隐藏" : "");
    const thumb = btn("", () => chooseSlide(id), "slide-thumb" + (id === key ? " on" : ""));
    thumb.dataset.slide = id;
    if (id === key) thumb.setAttribute("aria-current", "page");
    thumb.tabIndex = id === key ? 0 : -1;
    thumb.onkeydown = event => {
      if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      const offsets = {ArrowUp: -1, ArrowDown: 1, PageUp: -1, PageDown: 1};
      const index = event.key === "Home" ? 0 : event.key === "End" ? ids.length - 1 : i + offsets[event.key];
      if (!Number.isInteger(index)) return;
      event.preventDefault();
      if (ids[index]) job(() => chooseSlide(ids[index]));
    };
    thumb.setAttribute("aria-label", label + " " + (doc.fields[id] || ""));
    thumb.draggable = true;
    thumb.ondragstart = event => event.dataTransfer.setData("application/x-keystone-slide", id);
    thumb.ondragover = event => {
      if (event.dataTransfer.types.includes("application/x-keystone-slide")) event.preventDefault();
    };
    thumb.ondrop = event => {
      event.preventDefault();
      const source = event.dataTransfer.getData("application/x-keystone-slide");
      if (ids.includes(source) && source !== id) job(() => arrangeSlide("move", i, source));
    };
    const badge=el("small",String(i+1)+(hidden ? " ∕" : ""));
    badge.title=label;
    thumb.append(badge);
    if (id === key || i < 5) {
      thumb.append(slideBoard(doc, id, "mini"));
    } else {
      const placeholder = el("div", undefined, "deck-board mini");
      placeholder.dataset.lazy = "";
      thumb.append(placeholder);
      slideThumbnails.observe(thumb);
    }
    outline.append(thumb);
  }
  renderActiveSlide(outline, canvas);
}

function renderActiveSlide(outline, canvas) {
  const key = "S" + section, at = doc.slideOrder.indexOf(key);
  const controls = outline.querySelector(".slide-commands").children;
  controls[0].disabled = at === 0;
  controls[1].disabled = at === doc.slideOrder.length - 1;
  $("slideTheme").value = doc.fields.slideTheme || "paper";
  $("slideLayout").value = doc.fields[key + ".layout"] || "content";
  $("slideTransition").value = doc.fields[key + ".transition"] || "none";
  $("editSlideTable").textContent = doc.fields[key + ".table"] ? "编辑表格" : "插入表格";
  const previous = canvas.querySelector(".deck-board.edit");
  if (previous) slideResize.unobserve(previous);
  const board = slideBoard(doc, key, "edit");
  const panel = el("div", undefined, "slide-notes");
  const toggle = btn(doc.fields[key + ".hidden"] === "true" ? "恢复放映此页" : "放映时隐藏此页",
    () => setSlideOption(key + ".hidden", doc.fields[key + ".hidden"] === "true" ? "false" : "true"));
  const label = el("label", "演讲者备注");
  const notes = editable(el("textarea"), key + ".notes");
  notes.placeholder = "添加放映时仅供讲者参考的备注…";
  notes.rows = 2;
  label.append(notes);
  panel.append(label, toggle);
  canvas.replaceChildren(board, panel);
  canvas.scrollTop = 0;
  slideResize.observe(board);
}

async function setSlideOption(field, value) {
  await flush();
  await action("apply", {version: doc.version, label: "演示设计",
    changes: [{field, before: doc.fields[field] ?? null, value}]});
}

async function startSlideShow(current, resumeSlide = "") {
  if (startingShow || slideShow || doc?.kind !== "presentation" || document.querySelector("dialog[open]")) return;
  const id = doc.id;
  startingShow = true;
  try {
    await flush();
    if (doc?.id !== id || document.querySelector("dialog[open]")) return;
    const order = doc.slideOrder;
    const ids = order.filter(k => doc.fields[k + ".hidden"] !== "true");
    if (!ids.length) throw Error("请先恢复至少一张幻灯片参与放映。");
    const active = "S" + section;
    const index = resumeSlide ? ids.indexOf(resumeSlide) :
      current ? ids.findIndex(k => order.indexOf(k) >= order.indexOf(active)) : 0;
    if (resumeSlide && index < 0) throw Error("原放映页已被隐藏或移除。");
    slideShow = {file: doc, ids, index: Math.max(0, index)};
    displaySlide(slideShow.index);
    $("presentation").showModal();
    api.setSlideShow(true);
  } catch (error) {
    slideShow = null;
    $("presentation").close();
    throw error;
  } finally {
    startingShow = false;
  }
}

function displaySlide(index) {
  if (!slideShow) return;
  const {file, ids} = slideShow;
  slideShow.index = Math.max(0, Math.min(ids.length - 1, index));
  const page = ids[slideShow.index], stage = $("screen");
  const board = slideBoard(file, page, "projected");
  const old = stage.lastElementChild;
  if (old) slideResize.unobserve(old);
  // Keep the previous opaque slide underneath the fade, including on a slow first frame.
  if (old && file.fields[page + ".transition"] === "fade" && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    old.setAttribute("aria-hidden", "true");
    old.getAnimations().forEach(animation => animation.cancel());
    stage.replaceChildren(old, board);
    const fade = board.animate([{opacity: 0}, {opacity: 1}], {duration: 240, easing: "ease-out"});
    fade.onfinish = () => old.remove();
  } else {
    stage.replaceChildren(board);
  }
  slideResize.observe(board);
  $("showPosition").textContent = (slideShow.index + 1) + " / " + ids.length;
  $("prevSlide").disabled = slideShow.index === 0;
  $("nextSlide").disabled = slideShow.index === ids.length - 1;
  api.rememberPosition?.(file.id, section, page);
}
function bindSlideTable() {
  const dialog = $("slideTableDialog"), inputs = $("tableInputs");
  let target, rows;
  function draw() {
    inputs.replaceChildren();
    inputs.style.gridTemplateColumns = "repeat(" + rows[0].length + ", minmax(0, 1fr))";
    rows.forEach((row, i) => row.forEach((value, j) => {
      const node = el("textarea");
      node.value = value;
      node.rows = 2;
      node.maxLength = 200;
      node.setAttribute("aria-label", "第 " + (i + 1) + " 行，第 " + (j + 1) + " 列");
      node.oninput = () => { rows[i][j] = node.value; };
      inputs.append(node);
    }));
    $("rowPlus").disabled = rows.length === 8;
    $("rowMinus").disabled = rows.length === 1;
    $("colPlus").disabled = rows[0].length === 6;
    $("colMinus").disabled = rows[0].length === 1;
  }
  $("editSlideTable").onclick = () => job(async () => {
    await flush();
    const key = "S" + section + ".table";
    target = {id: doc.id, key, before: doc.fields[key] ?? null};
    rows = target.before ? JSON.parse(target.before) : [["", ""], ["", ""]];
    $("removeSlideTable").hidden = !target.before;
    $("tableError").hidden = true;
    draw();
    dialog.showModal();
    inputs.firstChild.focus();
  });
  $("rowPlus").onclick = () => { rows.push(Array(rows[0].length).fill("")); draw(); };
  $("rowMinus").onclick = () => { rows.pop(); draw(); };
  $("colPlus").onclick = () => { rows.forEach(r => r.push("")); draw(); };
  $("colMinus").onclick = () => { rows.forEach(r => r.pop()); draw(); };
  async function save(value) {
    try {
      if (doc?.id !== target.id || !doc.slideOrder.includes(target.key.split(".")[0]))
        throw Error("文件或页面已切换。");
      await action("apply", {version: doc.version, label: "编辑演示表格",
        changes: [{field: target.key, before: target.before, value}]});
      dialog.close();
    } catch (error) {
      $("tableError").hidden = false;
      $("tableError").textContent = error.message;
    }
  }
  $("saveSlideTable").onclick = () => save(JSON.stringify(rows));
  $("removeSlideTable").onclick = () => save(null);
  $("closeSlideTable").onclick = () => dialog.close();
}

function bindSlideControls() {
  bindSlideTable();
  for (const [id, suffix] of [["slideLayout", ".layout"], ["slideTransition", ".transition"], ["slideTheme", ""]])
    $(id).onchange = () => job(() => setSlideOption(suffix ? "S" + section + suffix : "slideTheme", $(id).value));
  $("play").onclick = () => job(() => startSlideShow(true));
  $("playStart").onclick = () => job(() => startSlideShow(false));
  $("prevSlide").onclick = () => displaySlide(slideShow.index - 1);
  $("nextSlide").onclick = () => displaySlide(slideShow.index + 1);
  $("endShow").onclick = () => $("presentation").close();
  $("presentation").onclose = () => {
    if ($("presentation").open) return;
    if ($("screen").lastElementChild) slideResize.unobserve($("screen").lastElementChild);
    $("screen").replaceChildren();
    slideShow = null;
    api.setSlideShow(false);
  };
  document.addEventListener("keydown", e => {
    if (doc?.kind !== "presentation" || e.isComposing) return;
    if (e.key === "F5") {
      e.preventDefault();
      if (!slideShow && !e.repeat) job(() => startSlideShow(e.shiftKey));
      return;
    }
    if (!slideShow) {
      return;
    }
    const previous = ["ArrowLeft", "ArrowUp", "PageUp", "Backspace"];
    const next = ["ArrowRight", "ArrowDown", "PageDown", " "];
    if (e.key === "Escape") { e.preventDefault(); $("presentation").close(); }
    else if (previous.includes(e.key) || next.includes(e.key) || ["Home", "End"].includes(e.key)) {
      e.preventDefault();
      const target = e.key === "Home" ? 0 : e.key === "End" ? slideShow.ids.length - 1 :
        slideShow.index + (previous.includes(e.key) ? -1 : 1);
      displaySlide(target);
    }
  });
}
