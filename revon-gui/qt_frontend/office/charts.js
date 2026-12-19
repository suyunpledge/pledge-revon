"use strict";

function chartKey() { return "T" + section + ".chart"; }

function chartChangeText(edit) {
  if (!/^[TSP]\d+\.chart$/.test(edit.field)) return null;
  const describe = raw => {
    if (!raw) return "无图表";
    const data = JSON.parse(raw), c = data.spec || data;
    return [data.source ? data.chart + " v" + data.version : "", c.title, c.expression ? "y = " + c.expression : c.xRange + " / " + c.yRange,
      c.xTitle, c.yTitle, c.style === "column" ? "柱形" : c.style === "scatter" ? "散点" : "连线", c.color,
      c.labels ? "显示数值" : "隐藏数值", c.expression ? (c.min ?? -5) + " 至 " + (c.max ?? 5) : ""]
      .filter(Boolean).join(" · ");
  };
  return describe(edit.before) + " → " + describe(edit.value);
}

function addChartReviews(card, proposal) {
  for (const {field} of proposal.changes) {
    if (!/^[TSP]\d+\.chart$/.test(field)) continue;
    card.append(btn("预览" + fieldLabel(field), async () => {
      await flush();
      const id = doc.id, version = doc.version;
      const result = await rpc("reviewChart", {id, version, proposal:proposal.id, field});
      if (doc?.id !== id || doc.version !== version) return;
      const panel = $("reviewCharts");
      panel.replaceChildren();
      $("reviewHeading").textContent = fieldLabel(field) + " · 仅预览这条建议";
      for (const [scene, title] of [[result.before, "当前"], [result.after, "接受后"]]) {
        if (!scene) continue;
        const box = el("div", undefined, "chart-sample");
        box.append(el("p", title + " · " + auditText(scene)), chartGraphic(scene));
        panel.append(box);
      }
      if (!result.after) panel.append(el("p", "接受后将移除此图表"));
      $("reviewDialog").showModal();
    }, "ghost preview-change"));
  }
}

function svgNode(tag, attributes = {}) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attributes)) n.setAttribute(k, v);
  return n;
}

function chartGraphic(scene) {
  const {spec, plot, texts, points} = scene;
  const color = spec.color || "#3679b8";
  const svg = svgNode("svg", {viewBox: scene.viewBox.join(" "), role: "img", tabindex: "0",
    "aria-label": spec.title || "工作表图表"});
  const [left, top, right, bottom] = plot;
  for (let i = 0; i < 5; i++) {
    const y = top + i * (bottom - top) / 4;
    svg.append(svgNode("path", {d: "M" + left + " " + y + "H" + right, stroke: "#e4ebf0", fill: "none"}));
  }
  if (scene.zeroY != null)
    svg.append(svgNode("path", {d: "M" + left + " " + scene.zeroY + "H" + right, stroke: "#92a5b7"}));
  svg.append(svgNode("path", {d: "M" + left + " " + top + "V" + bottom + "H" + right,
    fill: "none", stroke: "#93a1b0"}));
  let path = "", start = true;
  for (const p of points) {
    if (p.cx === undefined) { start = true; continue; }
    path += (start ? "M" : "L") + p.cx + " " + p.cy;
    start = false;
  }
  if (!["scatter", "column"].includes(spec.style) && path) svg.append(svgNode("path",
    {d: path, fill: "none", stroke: color, "stroke-width": 2}));
  for (const p of points) {
    if (p.cx === undefined) continue;
    const dot = p.bar ? svgNode("rect", {x: p.bar[0], y: p.bar[1], width: p.bar[2],
      height: Math.max(.8, p.bar[3]), rx: Math.min(3, p.bar[3] / 5), fill: color, "data-mark": p.id}) : svgNode("circle", {cx: p.cx, cy: p.cy, r: 3, fill: color, "data-mark": p.id});
    const hint = svgNode("title");
    hint.textContent = [p.xCell, p.category ?? p.x, p.yCell, p.yFormula, p.y].filter(v => v != null).join(" · ");
    dot.append(hint);
    svg.append(dot);
  }
  for (const t of texts) {
    const node = svgNode("text", {x: t.cx, y: t.cy, "text-anchor": t.align, "data-mark": t.id});
    if (t.rotation) node.setAttribute("transform", "rotate(" + t.rotation + " " + t.cx + " " + t.cy + ")");
    node.textContent = t.text;
    if (t.id.startsWith("cat")) {
      const text = svgNode("title");
      text.textContent = points[Number(t.id.slice(3))].category;
      node.append(text);
    }
    svg.append(node);
  }
  svg.removeAttribute("tabindex");
  svg.classList.add("chart-graphic");
  return svg;
}

function refreshChart() {
  const host = $("sheetChart");
  if (!host || doc?.kind !== "spreadsheet") return;
  const field = chartKey(), id = doc.id, version = doc.version;
  $("chartDesign").textContent = doc.fields[field] ? "图表设计" : "插入图表";
  if (!doc.fields[field]) {
    host.replaceChildren();
    delete host.dataset.version;
    return;
  }
  if (host.dataset.version === String(version)) return;
  job(async () => {
    const scene = doc.chartScene?.field === field ? doc.chartScene : await rpc("chart", { id, field });
    if (!host.isConnected || doc?.id !== id || field !== chartKey() || doc.version !== scene.version) return;
    doc.chartScene = scene;
    const svg = chartGraphic(scene);
    svg.setAttribute("tabindex", "0");
    svg.onfocus = () => { clearRange(); selected = field; status(); };
    svg.onclick = e => {
      const mark = e.target.closest("[data-mark]")?.dataset.mark;
      clearRange();
      selected = field + (mark ? " / " + mark : "");
      status();
    };
    host.replaceChildren(svg);
    host.dataset.version = String(scene.version);
  });
}

// Called on demand by the host. CSS pixels are relative to this editor viewport.
window.inspectOfficeChart = function(id, version, field, offset) {
  const host = $("sheetChart"), canvas = $("canvas");
  if (document.hidden || !host || doc?.id !== id || field !== chartKey() || doc.version !== version ||
      host.dataset.version !== String(version) || !host.firstChild || sending || drafts.size ||
      composing || document.querySelector("dialog[open]")) return null;
  const clip = canvas.getBoundingClientRect(), rects = {}, labels = {}, inCanvas = [];
  const box = r => [r.x, r.y, r.width, r.height].map(n => Math.round(n * 100) / 100);
  for (const node of host.querySelectorAll("[data-mark]")) {
    const key = node.dataset.mark, m = /^(?:[pv]|cat)(\d+)$/.exec(key);
    if (node.tagName.toLowerCase() === "text") labels[key] = box(node.getBoundingClientRect());
    if (m && (+m[1] < offset || +m[1] >= offset + 12)) continue;
    const rect = node.getBoundingClientRect();
    rects[key] = box(rect);
    if (rect.right > clip.left && rect.left < clip.left + canvas.clientWidth &&
        rect.bottom > clip.top && rect.top < clip.top + canvas.clientHeight) inCanvas.push(key);
  }
  return {unit: "CSS px", origin: "Office viewport top-left", rect_format: "x,y,width,height",
    measurement: "editor layout; desktop window occlusion is not measured",
    canvas_clip: [clip.left, clip.top, canvas.clientWidth, canvas.clientHeight],
    chart: box(host.firstChild.getBoundingClientRect()), marks: rects, labels, intersects_canvas: inCanvas};
};

function auditText(scene) {
  const a = scene.audit, notes = ["已绘制 " + a.plotted + " / " + scene.points.length + " 个数据点"];
  if (a.missing.length) notes.push("已跳过缺失或无效值");
  if (a.suppressed) notes.push("已避让 " + a.suppressed + " 个标签");
  if (a.issue_count) notes.push("有文字可能重叠或超出边界，请缩短标题");
  return notes.join(" · ");
}

async function suggestChart() {
  const selected = activeRegion();
  if (selected) return selected.recommendation;
  // A new chart starts with the two adjacent columns in the current data block.
  const match = addressParts($("cellAddress").value.trim().toUpperCase());
  const col = match ? columnNumber(match[1]) : 1;
  const prefix = sheetPrefix();
  for (const left of new Set([col, Math.max(1, col - 1), 1])) {
    if (left > 701) continue;
    const a = colName(left), b = colName(left + 1);
    const rows = Object.keys(doc.fields).filter(key => key.startsWith(prefix))
      .map(key => addressParts(key.slice(prefix.length)))
      .filter(m => m && (m[1] === a || m[1] === b)).map(m => +m[2]);
    if (!rows.length || Math.max(...rows) - Math.min(...rows) > 100) continue;
    const range = prefix + a + Math.min(...rows) + ":" + b + Math.max(...rows);
    const info = await rpc("analyze", {id:doc.id, version:doc.version, range});
    if (info.recommendation) return info.recommendation;
  }
}

function bindChartDesign() {
  $("reviewClose").onclick = () => $("reviewDialog").close();
  const dialog = $("chartDialog"), form = $("chartForm"), controls = form.elements;
  const control = k => controls.namedItem(k);
  const apply = form.querySelector("button.primary");
  let edit, timer, request = 0;
  function toggleSource() {
    const fn = controls.source.value === "function";
    for (const [id, hidden] of [["rangeSource", fn], ["functionSource", !fn]]) {
      $(id).hidden = hidden;
      $(id).disabled = hidden;
    }
    control("style").querySelector("[value=column]").disabled = fn;
    if (fn && control("style").value === "column") control("style").value = "line";
  }
  function populate(spec) {
    for (const [name, fallback] of Object.entries({title: "", xTitle: "", yTitle: "", expression: "x^2",
      min: -5, max: 5, xRange: "A2:A12", yRange: "B2:B12", style: "line", color: "#287f79"}))
      control(name).value = spec[name] ?? fallback;
    controls.labels.checked = !!spec.labels;
    controls.source.value = spec.expression ? "function" : "cells";
    toggleSource();
  }
  function settings() {
    const spec = {};
    for (const k of ["title", "xTitle", "yTitle", "style", "color"]) spec[k] = control(k).value;
    spec.labels = controls.labels.checked;
    if (controls.source.value === "function") {
      spec.expression = controls.expression.value.trim();
      spec.min = controls.min.valueAsNumber;
      spec.max = controls.max.valueAsNumber;
    } else {
      spec.xRange = controls.xRange.value.trim().toUpperCase();
      spec.yRange = controls.yRange.value.trim().toUpperCase();
    }
    return JSON.stringify(spec);
  }
  function errors(message) {
    $("chartError").textContent = message;
    $("chartError").hidden = !message;
  }
  function preview() {
    toggleSource();
    apply.disabled = true;
    const current = ++request;
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        const scene = await rpc("previewChart", {...edit, spec: settings()});
        if (!dialog.open || current !== request) return;
        $("chartPreview").replaceChildren(chartGraphic(scene));
        $("chartAudit").textContent = auditText(scene);
        apply.disabled = !scene.audit.plotted;
        errors("");
      } catch (e) {
        if (!dialog.open || current !== request) return;
        $("chartPreview").replaceChildren();
        $("chartAudit").textContent = "";
        errors(e.message);
      }
    }, 120);
  }
  form.oninput = preview;
  controls.source.onchange = preview;
  dialog.onclose = () => { ++request; clearTimeout(timer); };
  $("chartDesign").onclick = () => job(async () => {
    await flush();
    const field = chartKey(), id = doc.id, version = doc.version;
    const raw = doc.fields[field] ?? null;
    const rec = raw && !activeRegion() ? null : await suggestChart();
    if (doc?.id !== id || field !== chartKey() || doc.version !== version) return;
    edit = {id, field, raw, version};
    $("recommendChart").hidden = !rec;
    if (rec) {
      $("recommendChart").textContent = "推荐 · " + rec.reason;
      $("recommendChart").onclick = () => { populate(JSON.parse(rec.value)); preview(); };
    }
    populate(JSON.parse(raw || rec?.value || "{}"));
    $("removeChart").hidden = !raw;
    $("chartPreview").replaceChildren();
    $("chartAudit").textContent = "正在读取工作表…";
    errors("");
    dialog.showModal();
    preview();
  });
  async function save(value) {
    try {
      if (value && apply.disabled) return;
      apply.disabled = $("removeChart").disabled = true;
      if (doc?.id !== edit.id || doc.version !== edit.version) throw Error("文件已更新，请重新打开图表设计。");
      await action("apply", {version: edit.version, label: value ? "图表设计" : "移除图表",
        changes: [{field: edit.field, before: edit.raw, value}]});
      dialog.close();
      $("canvas").scrollTo({top:0,left:0});
    } catch (error) {
      errors(error.message);
    } finally {
      $("removeChart").disabled = false;
    }
  }
  form.onsubmit = e => { e.preventDefault(); save(settings()); };
  $("removeChart").onclick = () => save(null);
  $("closeChart").onclick = () => dialog.close();
}

let embedEdit, embedRequest = 0;
async function openEmbed(field) {
  await flush();
  const id = doc.id, version = doc.version;
  const before = doc.fields[field] ?? null;
  const saved = before && JSON.parse(before);
  const sources = await rpc("chartSources");
  if (doc?.id !== id || doc.version !== version) return;
  embedEdit = {id, version, field, before};
  const list = $("embedSources");
  list.replaceChildren();
  const active = sources.find(s => saved && s.source === saved.source && s.chart === saved.chart);
  if (saved && !active) list.add(new Option(saved.source ? "原工作表不可用 · 保留当前快照" : "导入的图表 · 独立快照", ""));
  for (const row of sources) {
    const ref = JSON.stringify({source:row.source,chart:row.chart,version:row.version});
    list.add(new Option(row.title + "  /  " + row.name + "  ·  " + row.chart.split(".")[0] + "  v" + row.version,
      ref, false, row === active));
  }
  $("embedHeading").textContent = (before ? "更新图表" : "插入图表") + " · " + fieldLabel(field).replace(/图表$/, "");
  $("embedRemove").hidden = !before;
  $("embedDialog").showModal();
  await previewEmbed();
}
async function previewEmbed() {
  const current = ++embedRequest;
  const ref = $("embedSources").value;
  const preview = $("embedPreview"), status = $("embedStatus"), save = $("embedSave");
  save.disabled = true;
  preview.replaceChildren();
  if (!ref) {
    const existing = doc.embedded?.[embedEdit.field];
    if (existing) preview.append(chartGraphic(existing));
    status.textContent = existing ? "保留已保存图表，或从其他工作表选择新图表。" : "请先在工作区的表格里插入图表。";
    return;
  }
  status.textContent = "正在读取工作表…";
  try {
    const scene = await rpc("sourcePreview", {ref});
    if (current !== embedRequest || !$("embedDialog").open) return;
    preview.append(chartGraphic(scene));
    const old = embedEdit.before && JSON.parse(embedEdit.before);
    const same = old && old.source === scene.source.source && old.chart === scene.source.chart;
    save.textContent = !old ? "插入" : same ? "更新" : "替换";
    save.disabled = same && old.version === scene.source.version;
    status.textContent = (same ? "当前快照 v" + old.version + " · 来源 v" + scene.source.version : "保存当前快照，源表变更后可手动更新")
      + " · " + auditText(scene);
  } catch (e) {
    if (current === embedRequest) status.textContent = e.message;
  }
}
function bindEmbed() {
  $("embedChart").onclick = () => {
    const paragraph = /^P[0-9]+/.exec(selected)?.[0] || "P" + (parts("P")[0] || 1);
    job(() => openEmbed((doc.kind === "presentation" ? "S" + section : paragraph) + ".chart"));
  };
  $("embedSources").onchange = previewEmbed;
  $("embedClose").onclick = () => $("embedDialog").close();
  async function submit(value) {
    const {id, field, version, before} = embedEdit;
    try {
      if (id !== doc?.id || version !== doc.version) throw Error("文件已更新，请重新选择图表。");
      $("embedSave").disabled = true;
      await action("apply", {version, label: value ? "插入工作表图表" : "移除图表", changes:[{field,before,value}]});
      $("embedDialog").close();
    } catch (e) {
      $("embedStatus").textContent = e.message;
    }
  }
  $("embedSave").onclick = () => submit($("embedSources").value);
  $("embedRemove").onclick = () => submit(null);
}
