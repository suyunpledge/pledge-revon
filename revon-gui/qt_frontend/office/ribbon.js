"use strict";
// One command set drives tabs, keyboard search and overflow actions. All writes
// still go through the editor's versioned, undoable transactions.
const ribbon = (() => {
  let current = "开始", folded = false, fileId = "", rows = [], mode = null;
  const flags = ["bold", "italic", "underline"], alignment = ["left", "center", "right", "both"];
  const paragraphKey = () => /^P\d+/.exec(selected)?.[0] ||
    ("P" + (parts("P").find(n=>!["header","footer","note"].includes(doc.fields["P"+n+".style"])) || 1));
  const styles = {paragraph:"正文",heading:"标题",bullet:"项目符号",numbered:"编号列表",quote:"引用",
    header:"页眉",footer:"页脚",note:"注释",table:"表格"};

  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg"), use = document.createElementNS(ns, "use");
    svg.setAttribute("class", "i");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", "#i-" + name);
    svg.append(use);
    return svg;
  }

  function syncFormat() {
    if (doc?.kind !== "document") return;
    const key = paragraphKey(), fmt = new Set(fieldValue(key+".format").split(" "));
    if (!alignment.some(x => fmt.has(x))) fmt.add("left");
    const style = fieldValue(key+".style") || "paragraph";
    for (const b of $("paragraphFormat").children) {
      if (!b.dataset.format) continue;
      b.setAttribute("aria-pressed", String(fmt.has(b.dataset.format)));
      b.disabled = style === "table";
    }
    for (const b of $("styleButtons").querySelectorAll("[data-style]")) b.disabled = style === "table";
    deskTools.syncFont(fmt, style === "table");
    $("style").value = style;
    syncStyleButtons(style);
  }

  async function setFormat(word) {
    if (!doc || doc.kind !== "document") return;
    const key = paragraphKey();
    if (fieldValue(key+".style") === "table") return;
    const card = $("canvas").querySelector('[data-field="'+key+'"]');
    const fmt = new Set(fieldValue(key+".format").split(" "));
    if (word.startsWith("font-") || word.startsWith("hp-")) {
      const prefix = word.startsWith("font-") ? "font-" : "hp-";
      for (const item of fmt) if (item.startsWith(prefix)) fmt.delete(item);
      if (word !== prefix) fmt.add(word);
    } else if (alignment.includes(word)) {
      alignment.forEach(x => fmt.delete(x));
      fmt.add(word);
    } else if (fmt.has(word)) fmt.delete(word);
    else fmt.add(word);
    const value = [...flags,...alignment].filter(x=>fmt.has(x)).concat(
      [...fmt].filter(x=>x.startsWith("font-") || x.startsWith("hp-")).sort()).join(" ");
    if (fieldValue(key+".format") !== value) queueEdit(key+".format", value);
    if (card) deskTools.typeStyle(card,value);
    syncFormat();
    await flush();
  }

  function setStyle(style) {
    if (fieldValue(paragraphKey()+".style") === "table") return tableEditor(paragraphKey());
    $("style").value = style;
    $("style").onchange();
  }

  function selectTab(label, focus=false) {
    current = label;
    const home = label === "开始", band = $("commandBand"), panel = home ? $("toolbar") : band;
    $("toolbar").hidden = !home || folded;
    band.hidden = home || folded;
    for (const tab of $("ribbonTabs").children) {
      const active = tab.textContent === label;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      if (active) {
        panel.setAttribute("aria-labelledby", tab.id);
        if (focus) tab.focus({preventScroll:true});
        tab.scrollIntoView({block:"nearest",inline:"nearest"});
      }
    }
    if (!home) {
      band.replaceChildren();
      for (const item of commands().filter(c => c.tab === label)) {
        const b = btn(item.label, item.run, "ghost");
        b.title = item.label + (item.key ? " ("+item.key+")" : "");
        if (label === "设计") {
          const theme = ({"暖白":"paper","深海":"midnight","青瓷":"sage"})[item.label];
          const layout = ({"标题正文":"content","封面":"cover","双栏":"columns"})[item.label];
          if (theme) {
            b.dataset.theme = theme;
            b.setAttribute("aria-pressed",String(theme === (doc.fields.slideTheme || "paper")));
          } else if (layout) {
            b.setAttribute("aria-pressed",String(layout === (doc.fields["S"+section+".layout"] || "content")));
          }
        }
        if (item.icon) b.prepend(icon(item.icon));
        band.append(b);
      }
    } else if (!folded) layoutToolbar?.();
  }

  function setFold(value) {
    folded = value;
    const b = $("foldRibbon");
    b.setAttribute("aria-expanded", String(!folded));
    const text = folded ? "展开功能区" : "折叠功能区";
    b.setAttribute("aria-label", text);
    b.title = text + " (Ctrl+F1)";
    selectTab(current);
  }

  function toggleOutline() {
    const hidden = $("editor").classList.toggle("no-outline");
    $("toggleOutline").setAttribute("aria-pressed", String(!hidden));
  }

  function editSheetName() {
    $("outline").querySelector(".on")?.ondblclick?.();
  }

  function review(slot) {
    if ($("collab").hidden) $("aiToggle").click();
    if (slot === "history") $("history").parentElement.open = true;
    const area = $(slot);
    area.scrollIntoView({block:"nearest"});
    if (slot === "ask") area.querySelector("textarea")?.focus();
    else if (slot === "proposals" && !doc.pending.length) notice("当前没有待审建议。");
  }

  function commands() {
    const items = [];
    const add = (tab,label,run,icon,key) => items.push({tab,label,run,icon,key});
    const click = id => () => $(id).click();
    add("开始","保存副本更改",click("saveNow"),"save","Ctrl+S");
    add("开始","撤销我的编辑",click("undo"),"undo");
    add("开始","导出文件",click("export"),"export");
    add("开始","查找和替换",click("findText"),"search","Ctrl+F");
    add("插入",$("add").textContent,click("add"),"new");
    if (doc.kind === "document") {
      add("插入","表格",()=>tableEditor(),"grid");
      add("插入","表格图表",click("embedChart"),"chart");
      for (const [name,label] of Object.entries(styles)) {
        if (name !== "table") add("段落",label,()=>setStyle(name));
      }
      for (const [name,label] of Object.entries({bold:"段落加粗",italic:"斜体",underline:"下划线",left:"左对齐",center:"居中",right:"右对齐",both:"两端对齐"}))
        add("开始",label,()=>setFormat(name));
    } else if (doc.kind === "spreadsheet") {
      add("插入","图表与数据源",click("chartDesign"),"chart");
      add("插入","重命名工作表",editSheetName,"grid");
      for (const [name,label] of Object.entries({SUM:"求和",AVERAGE:"平均值",COUNT:"计数",MIN:"最小值",MAX:"最大值"})) {
        add("公式",label+" "+name,()=>{
          $("quickFormula").value = name;
          $("quickFormula").onchange();
        });
      }
      add("开始","跳转到单元格",()=>{ $("cellAddress").focus(); $("cellAddress").select(); });
    } else {
      add("插入","复制当前页",()=>arrangeSlide("duplicate"));
      add("插入","表格",click("editSlideTable"),"grid");
      add("插入","表格图表",click("embedChart"),"chart");
      for (const [key,text] of [["paper","暖白"],["midnight","深海"],["sage","青瓷"]])
        add("设计",text,()=>setSlideOption("slideTheme",key));
      for (const [key,text] of [["content","标题正文"],["cover","封面"],["columns","双栏"]])
        add("设计",text,()=>setSlideOption("S"+section+".layout",key));
      add("放映","幻灯片浏览",click("slideOverview"),"grid");
      add("放映","从头开始",click("playStart"),"play","F5");
      add("放映","从当前页开始",click("play"),"play","Shift+F5");
      add("放映","淡入切换",()=>setSlideOption("S"+section+".transition","fade"));
      add("放映","无切换",()=>setSlideOption("S"+section+".transition","none"));
      add("放映","演讲者备注",()=>{
        if ($("editor").classList.contains("notes-closed")) $("toggleNotes").click();
        $("canvas").querySelector(".slide-notes textarea")?.focus();
      },"lines");
    }
    add("审阅","待审建议",()=>review("proposals"),"spark");
    add("审阅","编辑历史",()=>review("history"),"lines");
    add("审阅","向 Revon 提问",()=>review("ask"),"spark");
    add("审阅","查找和替换",click("findText"),"search","Ctrl+F");
    if (doc.kind !== "spreadsheet") {
      add("视图","导航窗格",toggleOutline,"panel");
    } else {
      add("视图","适应列宽",click("fitColumns"));
      add("视图","冻结首行",click("freezeRow"));
      add("视图","返回 A1",()=>{ $("cellAddress").value = "A1"; $("goCell").click(); },"grid");
      add("视图","定位区域",()=>{ $("cellAddress").focus(); $("cellAddress").select(); },"search");
    }
    add("视图","缩小",click("zoomOut"));
    add("视图","实际大小",click("zoomReset"));
    add("视图","放大",click("zoomIn"));
    add("视图","协作面板",click("aiToggle"),"spark");
    add("视图","折叠功能区",()=>setFold(!folded),"chevron","Ctrl+F1");
    return items;
  }

  function search() {
    const query = $("commandQuery").value.toLowerCase().trim();
    const host = $("commandResults");
    host.replaceChildren();
    for (const item of commands()) {
      if (!(item.label+" "+item.tab+" "+(item.key||"")).toLowerCase().includes(query)) continue;
      const b = btn("",()=>{
        $("officeCommands").close();
        return item.run();
      },"ghost");
      b.append(el("span",item.label), el("small",item.tab));
      if (item.key) b.append(el("kbd",item.key));
      host.append(b);
    }
    if (!host.childElementCount) host.append(el("p","没有匹配的命令"));
  }

  function update() {
    $("paragraphFormat").hidden = doc.kind !== "document";
    $("toggleOutline").hidden = doc.kind === "spreadsheet";
    $("toggleNotes").hidden = doc.kind !== "presentation";
    if (fileId !== doc.id) {
      fileId = doc.id;
      $("editor").classList.remove("no-outline","notes-closed");
      $("toggleNotes").setAttribute("aria-pressed","true");
      $("toggleOutline").setAttribute("aria-pressed","true");
      $("ribbonTabs").replaceChildren();
      const names = new Set(commands().map(c=>c.tab));
      let i = 0;
      for (const label of names) {
        const tab = btn(label,()=>{
          if (folded) setFold(false);
          selectTab(label);
        },"ghost");
        tab.setAttribute("role","tab");
        tab.id = "ribbonTab"+(++i);
        tab.setAttribute("aria-controls", label === "开始" ? "toolbar" : "commandBand");
        $("ribbonTabs").append(tab);
      }
      selectTab("开始");
    }
    syncFormat();
    if (current === "设计") selectTab(current);
    if (doc.kind === "spreadsheet") {
      $("outline").querySelector(".on")?.scrollIntoView({inline:"nearest",block:"nearest"});
    }
  }

  function bind() {
    $("ribbonTabs").onkeydown = e=>{
      const tabs = [...$("ribbonTabs").children];
      let index = tabs.indexOf(e.target);
      if (index < 0) return;
      if (e.key === "ArrowRight") index++;
      else if (e.key === "ArrowLeft") index--;
      else if (e.key === "Home") index=0;
      else if (e.key === "End") index=tabs.length-1;
      else return;
      e.preventDefault();
      selectTab(tabs[(index+tabs.length)%tabs.length].textContent,true);
    };
    $("toggleOutline").onclick = toggleOutline;
    $("toggleNotes").onclick = ()=>{
      const hidden = $("editor").classList.toggle("notes-closed");
      $("toggleNotes").setAttribute("aria-pressed",String(!hidden));
    };
    $("foldRibbon").onclick = ()=>setFold(!folded);
    $("zoomSlider").oninput = e=>applyZoom(+e.target.value / 100);
    $("commandSearch").onclick = ()=>{
      $("commandQuery").value = "";
      search();
      $("officeCommands").showModal();
      $("commandQuery").focus();
    };
    $("closeCommands").onclick = ()=>$("officeCommands").close();
    $("commandQuery").oninput = search;
    $("officeCommands").onkeydown = e=>{
      if (e.isComposing) return;
      const results = [...$("commandResults").querySelectorAll("button")];
      if (e.key === "Enter" && e.target === $("commandQuery")) {
        e.preventDefault(); results[0]?.click(); return;
      }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      const i = results.indexOf(e.target) + (e.key === "ArrowDown" ? 1 : -1);
      (results[i] || $("commandQuery")).focus();
    };
    $("saveNow").onclick = ()=>runOnce($("saveNow"),async ()=>{
      await flush();
      if (!drafts.size && !conflicted && !saveError) status();
    });
    for (const b of document.querySelectorAll("[data-format]")) b.onclick=()=>job(()=>setFormat(b.dataset.format));
    document.addEventListener("keydown",e=>{
      if (!doc || slideShow || composing || e.isComposing || document.querySelector("dialog[open]")) return;
      if (e.ctrlKey && e.key === "F1") { e.preventDefault(); setFold(!folded); }
      if (e.altKey && !e.ctrlKey && e.key.toLowerCase()==="q") { e.preventDefault(); $("commandSearch").click(); }
    });
    bindTable();
  }

  function drawRows() {
    const host = $("wordTableBody"), t = el("table");
    const width = Math.max(...rows.map(row=>row.length));
    for (const [ri,row] of rows.entries()) {
      const tr = t.insertRow();
      while (row.length < width) row.push("");
      for (const [ci,cell] of row.entries()) {
        const node = el("input");
        node.setAttribute("aria-label","第 "+(ri+1)+" 行，第 "+(ci+1)+" 列");
        node.value = cell;
        node.maxLength = 32000;
        node.oninput = ()=>{row[ci]=node.value.replace(/[\t\r\n]/g," ");};
        tr.insertCell().append(node);
      }
    }
    host.replaceChildren(t);
    $("wordTableSize").textContent = rows.length+" 行 × "+width+" 列";
    $("wordRow").disabled = (rows.length+1)*width > 4096;
    $("wordColumn").disabled = width >= 64 || (width+1)*rows.length > 4096;
  }

  function tableRows(text) {
    const a = text.split("\n").map(line=>line.split("\t"));
    const width = a.reduce((n,row)=>Math.max(n,row.length),0);
    return a.length*width > 4096 || width > 64 ? null : a;
  }

  async function tableEditor(key) {
    const id = doc.id;
    await flush();
    if (doc?.id !== id || doc.kind !== "document") return;
    const before = key ? fieldValue(key) : null;
    rows = key ? tableRows(before) : [["项目","数值","说明"],["","",""],["","",""]];
    if (!rows) throw Error("表格过大，请先在文本中拆分。");
    mode = {id,version:doc.version,key,before};
    $("wordTableHeading").textContent = key ? "编辑表格" : "在文末插入表格";
    drawRows();
    $("wordTableDialog").showModal();
    $("wordTableBody").querySelector("input")?.select();
  }

  function bindTable() {
    const dialog = $("wordTableDialog");
    $("wordCancel").onclick = ()=>dialog.close();
    dialog.onclose = ()=>{ mode=null; rows=[]; $("wordTableBody").replaceChildren(); };
    $("wordRow").onclick = ()=>{ rows.push([]); drawRows(); $("wordTableBody").querySelector("tr:last-child input")?.focus(); };
    $("wordColumn").onclick = ()=>{ rows.forEach(r=>r.push("")); drawRows(); $("wordTableBody").querySelector("tr:first-child td:last-child input")?.focus(); };
    $("wordApply").onclick = ()=>runOnce($("wordApply"),async ()=>{
      if (!mode || doc?.id !== mode.id || doc.version !== mode.version) {
        $("wordTableSize").textContent = "文档有更新，请取消后重新打开表格。";
        return;
      }
      const text = rows.map(r=>r.join("\t")).join("\n");
      if (text.length > 32000) {
        $("wordTableSize").textContent = "表格内容超过 32,000 字符，请拆分。"; return;
      }
      const key = mode.key || "P"+(Math.max(0,...parts("P"))+1);
      if (text !== mode.before) {
        const changes = [{field:key,before:mode.before,value:text}];
        if (!mode.key) changes.push({field:key+".style",before:null,value:"table"});
        try {
          await action("apply",{version:mode.version,changes,label:mode.key?"编辑文档表格":"插入文档表格"});
        } catch (e) {
          $("wordTableSize").textContent = e.message; return;
        }
      }
      dialog.close();
      if (doc?.kind === "document") await reveal(key);
    });
  }

  function paragraph(input, key, style, number) {
    deskTools.typeStyle(input,fieldValue(key+".format"));
    if (style === "numbered") {
      const row = el("div",undefined,"word-num");
      row.append(el("span",number+"."),input);
      return row;
    }
    if (style !== "table") return input;
    const data = tableRows(input.value);
    if (!data) return input;
    const wrapper = el("div",undefined,"word-table"), table = el("table");
    wrapper.tabIndex = 0;
    wrapper.dataset.field = key;
    wrapper.setAttribute("role","button");
    wrapper.setAttribute("aria-label","编辑第 "+key.slice(1)+" 段表格");
    wrapper.onfocus=()=>{
      selected=key;
      $("outline").querySelector("[aria-current]")?.removeAttribute("aria-current");
      $("outline").querySelector('[data-outline="'+key+'"]')?.setAttribute("aria-current","location");
      syncFormat();
      status();
    };
    wrapper.onclick=()=>job(()=>tableEditor(key));
    wrapper.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();wrapper.click();}};
    for (const row of data) {
      const tr = table.insertRow();
      for (const value of row) tr.insertCell().textContent=value;
    }
    wrapper.append(table);
    return wrapper;
  }

  let navId, navHeadings = false;
  function outline(left) {
    if (navId !== doc.id) {
      navId = doc.id;
      navHeadings = parts("P").some(n=>doc.fields["P"+n+".style"]==="heading");
    }
    const filter = el("div",undefined,"outline-filter");
    filter.setAttribute("role","group");
    filter.setAttribute("aria-label","大纲显示方式");
    const all = btn("全部",()=>set(false),"ghost");
    const headings = btn("标题",()=>set(true),"ghost");
    function set(only){
      navHeadings = only;
      left.classList.toggle("titles-only",only);
      all.setAttribute("aria-pressed",String(!only));
      headings.setAttribute("aria-pressed",String(only));
    }
    headings.disabled = !parts("P").some(n=>doc.fields["P"+n+".style"]==="heading");
    set(navHeadings && !headings.disabled);
    filter.append(all,headings);
    deskTools.searchBox(left);
    left.append(filter);
  }

  function read(info) {
    const dialog = $("readingRoom"), body=$("readText"), input=$("readPage"), search=$("readKeyword");
    let current=1, ended=false, serial=0, last="", lastOffset=-1, text="";
    $("readName").textContent=info.title;
    $("readCount").textContent="/ "+info.pages;
    input.max=info.pages;
    search.value="";
    body.replaceChildren();
    const status=$("readStatus");
    const note="共 "+info.chars.toLocaleString()+" 字符，已分段阅读。超过单份编辑容量，未改动原文件。";
    const draw=(query,offset)=>{
      body.textContent=text;
      last=query;
      lastOffset=offset;
      if (query && offset>=0) {
        const mark=el("mark",text.slice(offset,offset+query.length));
        body.replaceChildren(text.slice(0,offset),mark,text.slice(offset+query.length));
        mark.scrollIntoView({block:"center"});
        status.textContent="匹配位于第 "+current+" 段。";
      } else {
        body.parentElement.scrollTop=0;
        status.textContent=note;
      }
      input.value=current;
      $("readPrev").disabled=current===1;
      $("readNext").disabled=current===info.pages;
    };
    async function load(page, query="") {
      const id=++serial;
      const target=Math.max(1,Math.min(info.pages,Math.trunc(Number(page))||1));
      status.textContent=query?"正在查找…":"正在读取…";
      try {
        const data=await rpc("readPage",{reader:info.reader,page:target,query});
        if (ended || id!==serial) return;
        if (query && data.matched===false) {
          status.textContent="后文没有匹配项。再次查找从开头开始。";
          last="";
          return;
        }
        current=data.page;
        text=data.text;
        draw(query,query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1);
      } catch(e) {
        if (!ended && id===serial) status.textContent=e.message;
      }
    }
    const find=()=>{
      const q=search.value.trim();
      if (!q) return load(current);
      if (q===last) {
        const next=text.toLowerCase().indexOf(q.toLowerCase(),lastOffset+q.length);
        if (next>=0) return draw(q,next);
        if (current===info.pages) { last=""; status.textContent="已到文末。再次查找从开头开始。"; return; }
      }
      load(q===last ? current+1 : 1,q);
    };
    $("closeReader").onclick=close;
    dialog.oncancel=e=>{ e.preventDefault(); close(); };
    $("readPrev").onclick=()=>load(current-1);
    $("readNext").onclick=()=>load(current+1);
    $("readFind").onclick=find;
    search.onkeydown=e=>{ if(e.key==="Enter" && !e.isComposing) {e.preventDefault();find();} };
    input.onchange=()=>load(input.value);
    input.onkeydown=e=>{ if(e.key==="Enter" && !e.isComposing){e.preventDefault();input.blur();} };
    function close() {
      if (ended) return;
      ended=true;
      dialog.close();
      text="";
      body.replaceChildren();
      api.setReaderOpen?.(false);
      rpc("closeReader",{reader:info.reader}).catch(()=>{});
    }
    dialog.onclose=close;
    api.setReaderOpen?.(true);
    dialog.showModal();
    load(1);
  }
  return {bind, update, paragraph, paragraphKey, syncFormat, setFormat, outline, read};
})();
