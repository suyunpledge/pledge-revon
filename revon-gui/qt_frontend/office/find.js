"use strict";

function bindFind() {
  const dialog = $("findDialog"), input = $("findQuery"), replacement = $("replaceWith");
  const message = $("findStatus"), matches = $("findMatches"), all = $("replaceAll");
  let serial = 0, timer, result, busy = false;

  function current(data) {
    return dialog.open && data && result === data && data.id === doc?.id && data.version === doc.version;
  }
  async function replace(data, keys) {
    if (busy || !keys.length) return;
    if (!current(data)) return search();
    const value = replacement.value;
    const changes = [];
    let chars = 0;
    for (const field of keys) {
      const before = doc.fields[field];
      const parts = before.split(data.query);
      const size = before.length + (value.length - data.query.length) * (parts.length - 1);
      chars += size;
      if (size > 32000 || chars > 6000000) {
        message.textContent = "替换后内容过长，请缩短文字或分批替换。";
        return;
      }
      const after = parts.join(value);
      if (doc.kind === "spreadsheet" && after.startsWith("=")) {
        message.textContent = "批量替换不能创建公式，请直接编辑 " + field + "。";
        return;
      }
      if (before !== after) changes.push({field, before, value: after});
    }
    if (!changes.length) return;
    busy = all.disabled = true;
    try {
      await action("apply", {version: data.version, label: "替换文字", changes});
      dialog.close();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      busy = false;
    }
  }
  function show(data) {
    const total = data.matches;
    all.disabled = !data.keys.length || replacement.value === data.query;
    all.textContent = (replacement.value ? "全部替换" : "删除匹配文字") + (total ? " · " + total : "");
    message.textContent = total ? data.field_count + " 个位置，共 " + total + " 处匹配"
      + (data.keys.length ? "" : "，超过 1200 个位置，请缩小查找范围") : "没有找到匹配文字";
    if (data.field_count > 20) message.textContent += " · 预览前 20 个位置";
    matches.replaceChildren();
    for (const hit of data.hits) {
      const row = el("div"), offset = hit.value.indexOf(data.query);
      const jump = btn("", async () => {
        if (!current(data)) return search();
        dialog.close();
        await reveal(hit.field);
        const node = document.activeElement;
        if (node?.dataset.field === hit.field && node.setSelectionRange) {
          const start = node.value.indexOf(data.query);
          if (start >= 0) node.setSelectionRange(start, start + data.query.length);
        }
      }, "ghost match");
      const line = el("span");
      line.append(hit.value.slice(Math.max(0, offset - 18), offset), el("mark", data.query),
        hit.value.slice(offset + data.query.length, offset + data.query.length + 80));
      jump.append(el("small", fieldLabel(hit.field) + " · " + hit.count + " 处"), line);
      jump.title = "定位到" + fieldLabel(hit.field);
      const one = btn(replacement.value ? "替换此项" : "删除匹配", () => replace(data, [hit.field]), "ghost");
      one.disabled = replacement.value === data.query;
      row.append(jump, one);
      matches.append(row);
    }
    all.onclick = () => replace(data, data.keys);
  }
  function search() {
    const ticket = ++serial;
    clearTimeout(timer);
    result = null;
    all.disabled = true;
    all.textContent = "全部替换";
    matches.replaceChildren();
    const query = input.value;
    if (!query) {
      message.textContent = {document:"查找文档段落", spreadsheet:"查找所有工作表的文字和数值，跳过公式",
        presentation:"查找幻灯片标题、正文和演讲者备注"}[doc.kind];
      return;
    }
    message.textContent = "正在查找…";
    const args = {id:doc.id, version:doc.version, query};
    timer = setTimeout(async () => {
      try {
        const data = await rpc("find", args);
        if (ticket !== serial || !dialog.open) return;
        result = {...args, ...data};
        if (current(result)) show(result);
        else message.textContent = "文件已更新，请重新查找。";
      } catch (e) {
        if (ticket === serial) message.textContent = e.message;
      }
    }, 100);
  }
  $("findText").onclick = () => job(async () => {
    const id = doc.id;
    await flush();
    if (id !== doc?.id) return;
    input.value = replacement.value = "";
    dialog.showModal();
    input.focus();
    search();
  });
  $("findClose").onclick = () => dialog.close();
  dialog.onclose = () => { ++serial; clearTimeout(timer); result = null; };
  input.oninput = search;
  replacement.oninput = () => { if (current(result)) show(result); };
  document.addEventListener("keydown", e => {
    if (!doc || e.isComposing || document.querySelector("dialog[open]") || !(e.ctrlKey || e.metaKey)) return;
    if (["f", "h"].includes(e.key.toLowerCase())) {
      e.preventDefault();
      $("findText").click();
    }
  });
}
