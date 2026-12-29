import {root,asset,node,add,button,copy,toast,clear,begin,flush,refresh,send,runtime,state,keep,object,cleanJSON,observe,active,labels,clamp} from './kit.js'
import {examples,gallery} from './examples.js'
const aliases={
 html:'html',htm:'html',web:'html',iframe:'html',app:'html',css:'css',
 math:'math',tex:'math',latex:'math',katex:'math',mmd:'mermaid',mermaid:'mermaid',echarts:'chart',chart:'chart',
 'json-schema':'card',schema:'card',card:'card',form:'card','ui-card':'card',three:'three','three.js':'three',threejs:'three','3d':'three',gltf:'three',glb:'three',obj:'three',stl:'three',
 canvas:'board',svg:'board',whiteboard:'board',board:'board',monaco:'editor',code:'editor',editor:'editor',pdf:'pdf',audio:'media',video:'media',media:'media',
 live2d:'avatar',spine:'avatar',avatar:'avatar',matter:'physics','matter.js':'physics',physics:'physics',game:'game',webgl:'game','canvas-game':'game',
 leaflet:'map',geojson:'map',map:'map',jpg:'image',jpeg:'image',webp:'image',png:'image',md:'markdown',markdown:'markdown'
}
const langs={js:'javascript',ts:'typescript',py:'python',cpp:'cpp',c:'c',xml:'xml',sh:'shell',bash:'shell',md:'markdown',htm:'html'}
const escape=s=>md.utils.escapeHtml(s)
const md=window.markdownit({html:false,linkify:true,breaks:true,typographer:false,maxNesting:40})
// Save raw delimiters before Markdown consumes TeX backslashes or underscores.
md.inline.ruler.before('escape','katex',(st,silent)=>{
 const src=st.src,pos=st.pos
 let delim=['$$','\\[','\\(','$'].find(d=>src.startsWith(d,pos))
 if(!delim||delim==='$'&&/\s/.test(src[pos+1]||''))return false
 const stop=({'\\[':'\\]','\\(':'\\)'})[delim]||delim
 let end=src.indexOf(stop,pos+delim.length)
 while(end!==-1&&src[end-1]==='\\')end=src.indexOf(stop,end+1)
 if(end<0||end===pos+delim.length||(delim==='$'&&/\s/.test(src[end-1])))return false
 if(!silent){let t=st.push('tex','',0);t.content=src.slice(pos+delim.length,end);t.block=delim==='$$'||delim==='\\['}
 st.pos=end+stop.length;return true
})
md.renderer.rules.tex=(tokens,i)=>'<span class="'+(tokens[i].block?'formula display':'formula')+'">'+escape(tokens[i].content)+'</span>'
md.renderer.rules.image=(tokens,i)=>{const t=tokens[i],url=t.attrGet('src')||''
 return /^data:image\/(?:png|gif|jpe?g|webp);base64,/i.test(url)?'<img alt="" src="'+escape(url)+'">':'<a href="'+escape(url)+'">'+escape(t.content||'打开图片')+'</a>'}
md.renderer.rules.fence=(tokens,i,opts,env)=>{
 const t=tokens[i]; const id=env.fences.push([t.info.trim().split(/\s/)[0].toLowerCase(),t.content])-1
 return '<div class="slot" data-index="'+id+'"></div>'
}
const parts={
 mermaid:()=>import('./diagrams.js'),chart:()=>import('./diagrams.js'),card:()=>import('./cards.js'),
 physics:()=>import('./motion.js'),game:()=>import('./motion.js'),map:()=>import('./diagrams.js'),
 three:()=>import('./models.js'),board:()=>import('./ink.js'),image:()=>import('./documents.js'),
 pdf:()=>import('./documents.js'),media:()=>import('./documents.js'),editor:()=>import('./code.js'),
 html:()=>import('./code.js'),avatar:()=>import('./actors.js')
}
async function typeset(el,source,display){
 try{
  await Promise.all([asset('vendor/katex.min.js'),asset('vendor/katex.min.css')]);await asset('vendor/mhchem.min.js')
  if(source.length>20000)throw Error('公式过长')
  katex.render(source,el,{displayMode:display,throwOnError:true,maxSize:50,maxExpand:500,trust:false,strict:'ignore',output:'htmlAndMathml'})
 }catch(e){el.textContent=source;el.classList.add('math-error');el.title=e.message}
 refresh()
}
function markdown(el,source,key='msg'){
 const env={fences:[]}
 const frag=DOMPurify.sanitize(md.render(source,env),{RETURN_DOM_FRAGMENT:true,ALLOWED_TAGS:['p','em','strong','a','del','s','h1','h2','h3','h4','h5','h6','blockquote','ul','ol','li','br','hr','span','div','pre','code','table','thead','tbody','tr','th','td','img'],ALLOWED_ATTR:['href','title','src','alt','class','data-index','start','style'],ALLOW_DATA_ATTR:false})
 el.replaceChildren(frag)
 el.querySelectorAll('a').forEach(a=>{
  let url;try{url=new URL(a.getAttribute('href'))}catch{}
  if(!url||!['http:','https:'].includes(url.protocol)||url.username||url.password){a.removeAttribute('href');return}
  a.dataset.url=url.href
  a.onclick=e=>{e.preventDefault();if(e.isTrusted)send('link',url.href)}
 })
 el.querySelectorAll('table').forEach(t=>{const wrap=node('div','table-scroll');t.replaceWith(wrap);wrap.append(t)})
 el.querySelectorAll('.formula').forEach(span=>typeset(span,span.textContent,span.classList.contains('display')))
 el.querySelectorAll('.slot').forEach((s,i)=>{
  const [lang,code]=env.fences[Number(s.dataset.index)]||['','']
  const type=aliases[lang]||'editor'
  if(type==='math'){s.className='formula display';typeset(s,code,true);return}
  const kind=type==='css'||type==='markdown'?'editor':type
  block(s,{id:key+i,kind,source:code,language:langs[lang]||lang,compact:kind==='editor'&&lang!=='monaco'&&lang!=='editor'})
 })
}
function block(el,desc){
 const {kind,id,source='',file=null,compact=false}=desc
 el.className='tile'
 el.dataset.kind=kind
 const cap=add(el,'div','cap')
 add(cap,'span','tag',kind==='editor'&&desc.language?desc.language:labels[kind]||kind)
 const controls=add(cap,'div','tools')
 let box=add(el,'div','box')
 const src=add(el,'pre','source',source)
 src.hidden=true
 if(source){
   if(kind!=='editor'&&kind!=='html')controls.append(button('复制',()=>copy(source)))
   else if(kind==='editor' && compact)controls.append(button('复制',()=>copy(source)))
   if(kind!=='editor') controls.append(button('源码',(_,b)=>{
     const opening=src.hidden;src.hidden=!opening;box.hidden=opening
     b.textContent=opening?'预览':'源码';window.dispatchEvent(new Event('resize'));refresh()
   }))
 }
 controls.append(button('放大',()=>send('expand',id),'expand'))
 const rev=runtime.rev
 let attempt=0,importFailed=false
 async function launch(){
  if(!active(rev)||!el.isConnected)return
  const seq=++attempt
  delete el.dataset.error;delete el.dataset.ready
  // A delayed module from an old attempt can only touch its detached container.
  const slot=node('div','box')
  box.replaceWith(slot);box=slot
  src.hidden=true
  const ctx={...desc,el,box:slot,controls,key:id,toolbar:()=>add(slot,'div','row')}
  const pending=add(slot,'div','loading','正在准备'+(labels[kind]||'预览')+'…')
  let limit
  function current(){return active(rev)&&seq===attempt&&slot.isConnected}
  try {
    await Promise.race([
      (async()=>{
        let module
        try{module=await parts[kind]();importFailed=false}
        catch(err){importFailed=true;throw err}
        if(!current())return
        pending.remove()
        await module.render(ctx)
      })(),
      new Promise((_,reject)=>{limit=setTimeout(()=>reject(Error('加载超时')),file?60000:20000)})
    ])
    if(!current())return
    el.dataset.ready='true'
  }catch(e){
    if(!current())return
    console.warn('render '+kind+' '+String(e.message||e).slice(0,230))
    const errorBox=node('div','box')
    slot.replaceWith(errorBox);box=errorBox
    const notice=add(box,'div','render-error')
    notice.role='status'
    const copyArea=add(notice,'div','summary')
    add(copyArea,'strong','',(labels[kind]||'内容')+'暂时无法显示')
    const msg=String(e?.message||'').slice(0,200)
    add(copyArea,'small','',/加载|fetch|import|timeout/i.test(msg)?'本地组件加载失败，可以重试。':msg||'请检查内容格式。')
    const row=add(notice,'div','actions')
    if(source)row.append(button('查看原文',(_,btn)=>{
      src.hidden=!src.hidden;btn.textContent=src.hidden?'查看原文':'收起原文';refresh()
    }))
    // Failed ES imports stay cached for this document. Only those need a fresh view.
    row.append(button('重试',()=>importFailed?send('reloadView'):launch(),'primary retry-tile'))
    el.dataset.error='true'
  }finally{clearTimeout(limit)}
  refresh()
 }
 if(compact) {
   src.hidden=false;box.hidden=true
   controls.prepend(button('编辑',(_,btn)=>{btn.remove();src.hidden=true;box.hidden=false;launch()}))
 } else {
   add(box,'div','loading','正在准备'+(labels[kind]||'预览')+'…')
   observe(el,launch)
 }
}
function present(desc){
 if(desc.kind==='markdown')markdown(add(root,'article','prose'),desc.source,desc.id)
 else if(desc.kind==='math')typeset(add(root,'div','formula display'),desc.source,true)
 else block(add(root,'section',''),desc)
}
async function openFile(file,rev){
 const res=await fetch('/file/'+file.token)
 if(!res.ok)throw Error('本机文件未加载')
 const data=await res.arrayBuffer()
 if(!active(rev))return
 const ext=file.kind
 const f={name:file.name,kind:ext,data}
 let kind=aliases[ext]||'editor'
 if(/^(mp3|wav|ogg|flac|m4a|mp4|mov|webm|m4v|ogv)$/.test(ext))kind='media'
 if(ext==='zip')kind='avatar'
 if(/^live2dcubismcore(?:\.min)?\.js$/i.test(file.name)){kind='avatar';f.kind='core'}
 if(['pdf','avatar','media','three','image'].includes(kind))return present({kind,id:'file',file:f,source:''})
 if(data.byteLength>4000000)throw Error('文本文件过大，请分段打开。')
 let source=new TextDecoder().decode(data)
 if(ext==='json'){
  let o; try{o=object(source)}catch{}
  if(o?.type==='FeatureCollection'||o?.type==='Feature')kind='map'
  else if(Array.isArray(o?.series))kind='chart'
  else if(o?.properties||o?.schema)kind='card'
 }
 if(ext==='css')kind='editor'
 present({id:'file',kind,language:langs[ext]||ext,source})
}
async function show(opts){
 const cfg=begin(opts)
 document.documentElement.dataset.ready='false'
 document.body.classList.toggle('inline-card',!!opts.card)
 document.body.classList.toggle('stage',!!opts.stage)
 document.body.classList.toggle('dark',true)
 document.body.classList.toggle('still',!!opts.reduced)
 try{
   if(opts.file?.token)await openFile(opts.file,cfg.rev)
   else if(opts.gallery){
    gallery(root,(value)=>{const draft=document.querySelector('.draft')?.value||'',choice=document.querySelector('.quick select')?.value
     clear();const home=add(root,'div','row trail');home.append(button('‹ 全部示例',()=>{show(opts);const a=document.querySelector('.draft');if(a)a.value=draft;const s=document.querySelector('.quick select');if(s&&choice)s.value=choice}))
     add(home,'strong','',labels[value.kind]);present({...value,id:'demo'+value.kind});window.scrollTo(0,0);refresh()})
   }else{
    let text=String(opts.text||'')
    if(/^\s*(?:<!doctype\s+html|<(?:html|body|main|section|canvas|style|div)\b)/i.test(text))present({kind:'html',language:'html',source:text,id:'page'})
    else if(/^\s*<svg\b/i.test(text))present({kind:'board',language:'svg',source:text,id:'svg'})
    else markdown(add(root,'article','prose'),text)
   }
 }catch(e){
   if(!active(cfg.rev))return
   const notice=add(root,'div','render-error')
   add(notice,'span','',String(e?.message||'预览未完成').slice(0,200))
   notice.append(button('重试',()=>show(opts),'primary retry-tile'))
   if(opts.text)add(root,'pre','source',opts.text)
 }
 if(!active(cfg.rev))return
 cfg.ready=true
 document.documentElement.dataset.ready='true'
 refresh()
}
function resizeStage(stage){
 document.body.classList.toggle('stage',stage)
 runtime.stage=stage;window.dispatchEvent(new Event('resize'));refresh()
}
function resetChart(){
 root.querySelector('.chart')?.resetView?.()
}
window.RevonView={show,flush,resizeStage,resetChart,clear,examples,openExample:k=>{clear();present({...examples[k],id:k});refresh()}}
new ResizeObserver(refresh).observe(root)
window.addEventListener('wheel',e=>{
 if(runtime.stage||e.ctrlKey||e.shiftKey||Math.abs(e.deltaX)>Math.abs(e.deltaY))return
 const t=e.target?.closest?.('.monaco-editor,.leaflet-container,.scene,.diagram,.chart,.pad,.pdf,.source,.nested')
 if(runtime.card==='chart' && t?.matches('.chart')){
   e.preventDefault();send('wheel',clamp(e.deltaY*(e.deltaMode?24:1),-600,600));return
 }
 if(t&&(t.scrollHeight>t.clientHeight+1||!t.matches('.pdf,.source,.nested')))return
 const doc=document.scrollingElement
 if((e.deltaY>0&&doc.scrollTop+innerHeight<doc.scrollHeight-2)||(e.deltaY<0&&doc.scrollTop>1))return
 e.preventDefault();send('wheel',clamp(e.deltaY*(e.deltaMode?24:1),-600,600))
},{passive:false})
document.title='renderer-ready'
window.addEventListener('saved',e=>toast(e.detail?'副本已保存':'未保存，请检查扩展名和文件大小。'))
