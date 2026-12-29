"use strict";

// Editing affordances use the same fields and save queue as the keyboard and AI review paths.
const deskTools = (() => {
  const fonts = {"font-song":"SimSun", "font-hei":"SimHei", "font-kai":"KaiTi", "font-yahei":"Microsoft YaHei",
    "font-calibri":"Calibri", "font-arial":"Arial", "font-times":"Times New Roman", "font-consolas":"Consolas"};
  function syncFont(fmt, locked) {
    const size = [...fmt].find(v=>v.startsWith("hp-")) || "";
    if (size && !Array.from($("sizeMenu").options).some(o=>o.value===size))
      $("sizeMenu").add(new Option(String(+size.slice(3)/2),size));
    $("fontMenu").value = [...fmt].find(v=>fonts[v]) || "";
    $("sizeMenu").value = size;
    $("fontMenu").disabled = $("sizeMenu").disabled = locked;
  }
  function typeStyle(node,value) {
    node.dataset.format=value;
    const parts=value.split(" ");
    const face=parts.find(v=>fonts[v]), pts=parts.find(v=>/^hp-\d{2,3}$/.test(v));
    node.style.fontFamily=face?'"'+fonts[face]+'", "Microsoft YaHei UI", sans-serif':"";
    node.style.fontSize=pts ? (+pts.slice(3)/2)+"pt":"";
    if (!nativeParagraphSizing && node.isConnected) fit(node);
  }

  let searchDoc, term="", hits=[];
  function searchBox(left) {
    if (searchDoc!==doc.id) { term=""; searchDoc=doc.id; }
    const input=el("input");
    input.id="outlineSearch";
    input.type="search";
    input.value=term;
    input.placeholder="搜索文档";
    input.setAttribute("aria-label","在文档导航中搜索正文和标题");
    input.oninput=()=>{term=input.value;refilter();};
    input.onkeydown=e=>{
      if(e.isComposing) return;
      if(e.key==="Enter" && hits.length) {
        e.preventDefault();
        const key=hits[0], query=term.trim().toLowerCase();
        job(async()=>{
          await reveal(key);
          const focus=document.activeElement;
          const start=focus?.value?.toLowerCase().indexOf(query) ?? -1;
          if(start>=0 && focus.dataset.field===key)focus.setSelectionRange(start,start+query.length);
        });
      }
    };
    const result=el("span","","nav-hits");
    result.id="outlineHits"; result.setAttribute("role","status");
    left.append(input,result);
  }
  function refilter() {
    const list=$("outline"), summary=$("outlineHits");
    if(!summary)return;
    const q=term.trim().toLowerCase(), last=list.classList.contains("searching");
    list.classList.toggle("searching",!!q);
    if (!q && !last) {summary.hidden=true;return;}
    hits=[];
    for(const b of list.querySelectorAll("[data-outline]")) {
      const key=b.dataset.outline, value=fieldValue(key);
      const start=q ? value.toLowerCase().indexOf(q) : 0;
      b.hidden=start<0;
      if (start<0) continue;
      if(!q) {
        b.textContent=b.dataset.prefix+(value || b.dataset.empty).slice(0,40);
        continue;
      }
      hits.push(key);
      b.replaceChildren((start>10?"…":"")+value.slice(Math.max(0,start-10),start),
        el("mark",value.slice(start,start+q.length)),value.slice(start+q.length,start+q.length+30));
    }
    summary.hidden=!q;
    summary.textContent=hits.length ? hits.length+" 段匹配" : "没有匹配内容";
  }

  // Grow a visible window of cells only. No rebuilding of the focused input on resize.
  let columns=12, rows=35, frozen=false, fitAll=false, currentFile="";
  const widths=new Map();
  function grow(table) {
    if(!table?.isConnected || doc?.kind!=="spreadsheet" || !table.rows.length)return;
    const canvas=$("canvas");
    const countCols=Math.min(34,703-firstCol,Math.max(12,Math.ceil(canvas.clientWidth/((fitAll?65:86)*canvasZoom))+1));
    const countRows=Math.min(64,10000-firstRow,Math.max(35,Math.ceil(canvas.clientHeight/(24*canvasZoom))+2));
    const head=table.rows[0];
    const before=head.cells.length-1, oldRows=table.rows.length-1;
    columns=Math.max(before,countCols);
    rows=Math.max(oldRows - Number(frozen && firstRow>1),countRows);
    if(before===columns && oldRows>=rows+Number(frozen && firstRow>1))return;
    const frag=document.createDocumentFragment();
    for(let i=before;i<columns;i++){
      const key=colName(firstCol+i);
      const th=el("th",key);
      th.title="双击按内容调整这一列";
      th.ondblclick=()=>fitColumn(table,i+1);
      frag.append(th);
    }
    head.append(frag);
    const numbers=Array.from({length:rows},(_,i)=>firstRow+i);
    if(frozen && firstRow>1) numbers.unshift(1);
    for(const [j,r] of numbers.entries()){
      const row=table.rows[j+1] || table.insertRow();
      if(!row.cells.length)row.append(el("th",String(r)));
      for(let i=row.cells.length-1;i<columns;i++){
        const ref=colName(firstCol+i)+r;
        const input=editable(el("input"),sheetPrefix()+ref);
        input.setAttribute("aria-label",ref);
        row.insertCell().append(input);
        updateCell(input);
      }
    }
    restoreWidths(table);
  }
  function setWidth(table,col,width){
    for (const row of table.rows) {
      const cell=row.cells[col];
      if(cell) cell.style.setProperty("--sheet-col",width+"px");
    }
  }
  function fitColumn(table,col){
    const key=table.rows[0].cells[col].textContent;
    const measure=document.createElement("canvas").getContext("2d");
    measure.font='13px "Segoe UI", "Microsoft YaHei UI", sans-serif';
    let width=65;
    for(let r=1;r<table.rows.length;r++){
      const value=table.rows[r].cells[col]?.querySelector("input")?.value || "";
      width=Math.max(width,Math.ceil(measure.measureText(value.slice(0,128)).width+25));
    }
    width=Math.min(360,width);
    widths.set(sheetPrefix()+key,width);
    setWidth(table,col,width);
  }
  function restoreWidths(table){
    for(let i=1;i<table.rows[0].cells.length;i++){
      const w=widths.get(sheetPrefix()+table.rows[0].cells[i].textContent);
      if(w)setWidth(table,i,w);
      else if(fitAll)fitColumn(table,i);
    }
  }
  function buildGrid(table){
    const header=table.insertRow();
    header.append(el("th",""));
    bindGrid(table);
    grow(table);
  }
  let queued=0;
  function resize(){
    if(queued)return;
    queued=requestAnimationFrame(()=>{
      queued=0;
      grow($("canvas").querySelector(":scope > table"));
    });
  }

  let start=0;
  function sorter() {
    const ids=doc.slideOrder, grid=$("slideGrid");
    grid.replaceChildren();
    const end=Math.min(start+12,ids.length);
    $("sorterRange").textContent=(start+1)+"–"+end+" / "+ids.length;
    $("sorterPrev").disabled=!start;
    $("sorterNext").disabled=end===ids.length;
    ids.slice(start,end).forEach((id,i)=>{
      const item=btn("",async()=>{
        $("slidesOverview").close();
        if(doc?.kind==="presentation" && doc.slideOrder.includes(id))await chooseSlide(id);
      },"sorter-item");
      item.setAttribute("aria-current",String(id==="S"+section));
      const title=doc.fields[id]||"未命名幻灯片";
      const caption=el("span", (start+i+1)+"   "+title+(doc.fields[id+".hidden"]==="true"?" · 已隐藏":""));
      item.title=caption.textContent;
      item.append(slideBoard(doc,id,"mini"),caption);
      grid.append(item);
    });
  }
  function update(){
    const sheet=doc.kind==="spreadsheet";
    if(currentFile!==doc.id){
      currentFile=doc.id;
      frozen=false;
      fitAll=false;
      widths.clear();
      if ($("slidesOverview").open)$("slidesOverview").close();
    }
    $("wordFont").hidden=doc.kind!=="document";
    $("freezeRow").hidden=$("fitColumns").hidden=!sheet;
    $("freezeRow").setAttribute("aria-pressed",String(frozen));
    $("fitColumns").setAttribute("aria-pressed",String(fitAll));
    $("canvas").classList.toggle("frozen",sheet && frozen);
    $("slideOverview").hidden=doc.kind!=="presentation";
    if ($("slidesOverview").open)sorter();
  }
  function bind(){
    for(const pts of [8,9,10,10.5,11,12,14,16,18,20,22,24,26,28,32,36,42,48,54,60,72])
      $("sizeMenu").add(new Option(String(pts),"hp-"+(pts*2)));
    $("fontMenu").onchange=e=>job(()=>ribbon.setFormat(e.target.value||"font-"));
    $("sizeMenu").onchange=e=>job(()=>ribbon.setFormat(e.target.value||"hp-"));
    $("fitColumns").onclick=()=>{
      const table=$("canvas").querySelector(":scope > table");
      if(!table)return;
      fitAll=!fitAll;
      widths.clear();
      for(let c=1;c<table.rows[0].cells.length;c++){
        if(fitAll)fitColumn(table,c);
        else setWidth(table,c,86);
      }
      $("fitColumns").setAttribute("aria-pressed",String(fitAll));
      resize();
    };
    $("freezeRow").onclick=()=>job(async()=>{
      const id=doc.id;
      await flush();
      if (doc?.id!==id)return;
      frozen=!frozen;
      redraw();
    });
    for(const [button,key] of [["formulaCancel","Escape"],["formulaCommit","Enter"]]){
      $(button).onmousedown=e=>e.preventDefault();
      $(button).onclick=()=>{
        if(composing || doc?.kind!=="spreadsheet")return;
        const input=$("formulaInput");
        if(document.activeElement!==input)input.focus();
        input.dispatchEvent(new KeyboardEvent("keydown",{key,bubbles:true,cancelable:true}));
        if(key==="Enter")job(flush);
      };
    }
    $("slideOverview").onclick=()=>job(async()=>{
      const id=doc.id;
      await flush();
      if(doc?.id!==id || !doc.slideOrder.length)return;
      start=Math.max(0,Math.floor(doc.slideOrder.indexOf("S"+section)/12)*12);
      sorter();
      $("slidesOverview").showModal();
      $("slideGrid").querySelector("[aria-current=true]")?.focus();
    });
    $("sorterClose").onclick=()=>$("slidesOverview").close();
    $("slidesOverview").onclose=()=>$("slideGrid").replaceChildren();
    $("sorterNext").onclick=()=>{start+=12;sorter();};
    $("sorterPrev").onclick=()=>{start=Math.max(0,start-12);sorter();};
    new ResizeObserver(resize).observe($("canvas"));
  }
  return {bind,update,refilter,typeStyle,syncFont,searchBox,resize,buildGrid,get columns(){return columns;},get rows(){return rows;}};
})();
