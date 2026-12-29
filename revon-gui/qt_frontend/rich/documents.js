import {node,add,button,asset,object,number,range,clamp,send,objectURL,resize,mount,keep,state} from './kit.js'
import {annotate} from './ink.js'

async function doc(ctx){
 const spec=ctx.file?{}:object(ctx.source)
 if(!ctx.file && !spec.demo && !spec.data){ctx.box.append(button('选择本机 PDF',()=>send('file')));return}
 const pdfjs=await import('./vendor/pdf.min.mjs')
 pdfjs.GlobalWorkerOptions.workerSrc=new URL('./vendor/pdf.worker.min.mjs',location.href).href
 // Use an isolated module worker even when Qt's custom origin cannot create URL workers directly.
 const workerCode=await fetch('vendor/pdf.worker.min.mjs').then(r=>r.text())
 const workerURL=objectURL(new Blob([workerCode],{type:'text/javascript'}),ctx.box)
 const portWorker=new Worker(workerURL,{type:'module'})
 const worker=new pdfjs.PDFWorker({port:portWorker})
 mount(ctx.box,()=>{worker.destroy();portWorker.terminate()})
 const source=ctx.file?new Uint8Array(ctx.file.data):spec.demo?new Uint8Array(await fetch('demo.pdf').then(r=>r.arrayBuffer())):
    Uint8Array.from(atob(spec.data.replace(/^data:application\/pdf;base64,/,'')),c=>c.charCodeAt(0))
 const vendor=new URL('./vendor/',location.href).href
 const task=pdfjs.getDocument({data:source,worker,disableFontFace:false,useSystemFonts:true,isEvalSupported:false,
   maxImageSize:32*1024*1024,cMapUrl:vendor+'cmaps/',cMapPacked:true,standardFontDataUrl:vendor+'standard_fonts/',wasmUrl:vendor+'wasm/'})
 const doc=await task.promise
 if(!ctx.box.isConnected){await task.destroy();return}
 const row=ctx.toolbar(),keys=ctx.key+'-pdf'
 const pageNum=node('input','page');pageNum.type='number';pageNum.min=1;pageNum.max=doc.numPages
 let active=clamp(number(state[keys],1),1,doc.numPages),scale=1,generation=0,current
 const back=button('上一页',()=>show(active-1)),next=button('下一页',()=>show(active+1)),factor=node('span','muted')
 row.append(back,pageNum,node('span','','/ '+doc.numPages),next,button('−',()=>{scale=clamp(scale/1.25,.5,3);show(active)}),factor,button('＋',()=>{scale=clamp(scale*1.25,.5,3);show(active)}),button('适宽',()=>{scale=1;show(active)}))
 const inkRow=ctx.toolbar()
 const port=add(ctx.box,'div','pdf nested')
 const paper=add(port,'div','paper')
 pageNum.onchange=()=>show(Math.round(pageNum.valueAsNumber||1))
 async function show(which){
   const rev=++generation
   current?.cancel()
   active=clamp(which,1,doc.numPages)
   back.disabled=active===1;next.disabled=active===doc.numPages
   factor.textContent=Math.round(scale*100)+'%';pageNum.value=active;keep(keys,active)
   const page=await doc.getPage(active)
   if(rev!==generation)return
   const orig=page.getViewport({scale:1})
   let w=Math.max(240,port.clientWidth-32)*scale
   const ratio=Math.min(2,Math.max(1,devicePixelRatio),3500/w,4700*orig.width/(w*orig.height))
   const viewport=page.getViewport({scale:w/orig.width*ratio})
   const canvas=node('canvas','pdfpage');canvas.width=viewport.width;canvas.height=viewport.height
   current=page.render({canvasContext:canvas.getContext('2d'),viewport,canvas})
   try{await current.promise}catch(e){if(rev===generation)throw e;return}
   if(rev!==generation)return
   const offset=port.scrollTop
   paper.style.width=w+'px';paper.style.height=(w*orig.height/orig.width)+'px'
   paper.replaceChildren(canvas);inkRow.replaceChildren()
   annotate(inkRow,paper,keys+'-'+active,canvas,{white:true})
   port.scrollTop=which===Number(paper.dataset.page)?offset:0;paper.dataset.page=active
 }
 await show(active)
 let width=port.clientWidth,timer
 resize(port,()=>{if(width!==port.clientWidth){width=port.clientWidth;clearTimeout(timer);timer=setTimeout(()=>show(active),120)}})
 mount(port,()=>{generation++;clearTimeout(timer);current?.cancel();task.destroy().catch(()=>{})})
}
const mimes={wav:'audio/wav',flac:'audio/flac',mp3:'audio/mpeg',m4a:'audio/mp4',ogg:'audio/ogg',ogv:'video/ogg',webm:'video/webm',mp4:'video/mp4',mov:'video/quicktime',m4v:'video/mp4',jpg:'image/jpeg',jpeg:'image/jpeg',png:'image/png',webp:'image/webp'}
export async function render(ctx){
 if(ctx.kind==='pdf')return doc(ctx)
 const {box,file}=ctx
 if(ctx.kind==='image'&&file){
   const img=add(box,'img','picture');img.alt=file.name;img.src=objectURL(new Blob([file.data],{type:mimes[file.kind]}),box);return
 }
 const o=file?{}:object(ctx.source),type=file?mimes[file.kind]:o.demo?'video/webm':String(o.type||'video/mp4')
 if(!file&&!o.demo&&!o.data){box.append(button('选取音视频文件',()=>send('file')));return}
 const media=add(box,type.startsWith('audio/')?'audio':'video','player')
 media.controls=true;media.playsInline=true;media.preload='metadata'
 const row=ctx.toolbar()
 const msg=add(row,'span','muted','正在读取媒体信息…')
 const fmt=n=>Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0')
 media.ontimeupdate=media.onloadedmetadata=()=>{msg.textContent=fmt(media.currentTime)+' / '+(isFinite(media.duration)?fmt(media.duration):'直播')}
 media.onerror=()=>{msg.textContent='当前内核不支持该格式。可尝试 WebM、WAV 或 Ogg。'}
 const rate=add(row,'select','')
 for(const v of [.5,.75,1,1.25,1.5,2]){let p=add(rate,'option','',v+'×');p.value=v}
 rate.value='1';rate.onchange=()=>media.playbackRate=+rate.value
 row.append(button('后退 5 秒',()=>media.currentTime-=5),button('前进 5 秒',()=>media.currentTime+=5))
 if(file)media.src=objectURL(new Blob([file.data],{type}),box)
 else if(o.demo)media.src='demo.webm'
 else if(/^data:(video|audio)\//i.test(o.data))media.src=o.data
 else throw Error('请使用本机文件或内嵌媒体。')
 mount(box,()=>{media.pause();media.removeAttribute('src');media.load()})
}
