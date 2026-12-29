export const root=document.querySelector('#root')
export const clamp=(x,a,b)=>Math.max(a,Math.min(b,x))
export const number=(v,def=0)=>Number.isFinite(+v)?Number(v):def
export function node(tag,cls='',txt=null){const n=document.createElement(tag);if(cls)n.className=cls;if(txt!==null)n.textContent=String(txt);return n}
export function add(parent,tag,cls,txt){const n=node(tag,cls,txt);parent.append(n);return n}
export function button(caption,fn,cls=''){
 const b=node('button',cls,caption);b.type='button';b.addEventListener('click',evt=>{
 try{const r=fn(evt,b);if(r?.catch)r.catch(ex=>toast(ex.message))}catch(e){toast(e.message)}
 });return b
}
export function opt(select,values,active){
 for(const v of values){let [key,label]=Array.isArray(v)?v:[v,v];const o=add(select,'option','',label);o.value=key}
 if(active!==undefined)select.value=active
 return select
}
export function range(min,max,step,value,fn,label='调节'){
 const n=node('input');n.type='range';n.min=min;n.max=max;n.step=step;n.value=value;n.setAttribute('aria-label',label)
 n.oninput=()=>fn(n.valueAsNumber);return n
}
const resources=new Map()
export function asset(url){
 if(!resources.has(url))resources.set(url,new Promise((resolve,reject)=>{
   const css=url.endsWith('css'),tag=node(css?'link':'script')
   if(css){tag.rel='stylesheet';tag.href=url}else tag.src=url
   const fail=()=>{
     clearTimeout(timeout);tag.onload=tag.onerror=null
     tag.remove();resources.delete(url);reject(Error('未能加载 '+url))
   }
   const timeout=setTimeout(fail,15000)
   tag.onload=()=>{clearTimeout(timeout);tag.onload=tag.onerror=null;resolve()}
   tag.onerror=fail
   document.head.append(tag)
 }))
 return resources.get(url)
}
export function cleanJSON(s){
 return JSON.parse(s,(key,v)=>['__proto__','prototype','constructor'].includes(key)?undefined:v)
}
export function object(s) {
 const o=typeof s==='string'?cleanJSON(s.trim()||'{}'):s
 if(!o||typeof o!=='object'||Array.isArray(o))throw Error('请提供 JSON 对象。')
 return o
}
export function toast(t){
 document.querySelector('#toast')?.remove()
 const n=add(document.body,'div','toast',String(t||'操作未完成').slice(0,200));n.id='toast';n.role='status'
 setTimeout(()=>n.remove(),3400)
}
export let state={},runtime={};let dispose=[],events=[],rev=0,dirty=false,durable=false,raf=0,serial=0
export function refresh(){
 if(raf)return
 raf=requestAnimationFrame(()=>{raf=0;document.title='rv'+(++serial)})
}
export function send(action,value=''){
 if(events.length<32)events.push({action,value})
 refresh()
}
export function flush(){
 if(!runtime.ready)return ''
 const ret={height:Math.ceil(root.getBoundingClientRect().height)+1,events:events.splice(0),ready:true,sequence:runtime.sequence}
 if(dirty){ret.cache=JSON.stringify(state);ret.durable=durable;dirty=false}
 return JSON.stringify(ret)
}
export function keep(key,value,persist=false){
 state[key]=value;dirty=true;durable=durable||persist;refresh()
}
export function cleanup(f){dispose.push(f)}
export function clear(){
 for(const fn of dispose.splice(0))try{fn()}catch{}
 root.replaceChildren()
}
export function begin(opts){
 clear();events=[];rev++
 try{state=cleanJSON(opts.cache||'{}')||{}}catch{state={}}
 dirty=false;durable=false;runtime={...opts,rev,ready:false};return runtime
}
export function active(id){return runtime.rev===id}
export function mount(box,disposeFn) {
 if(!box.isConnected){disposeFn();return}
 const watch=new MutationObserver(()=>{if(!box.isConnected){watch.disconnect();disposeFn()}})
 watch.observe(root,{childList:true,subtree:true})
}
export function resize(box,fn){const observer=new ResizeObserver(()=>{if(box.isConnected)fn()});observer.observe(box);mount(box,()=>observer.disconnect())}
export function sleep(ms){return new Promise(r=>setTimeout(r,ms))}
export function download(name,content,type='text/plain'){
 if(typeof content!=='string'||content.length>3000000)throw Error('导出内容过大。')
 send('save',{name,content,type})
}
export function sandbox(box,payload,onlog=()=>{}){
 const f=node('iframe','sandbox')
 f.setAttribute('sandbox','allow-scripts')
 f.setAttribute('allow','camera \'none\'; microphone \'none\'; geolocation \'none\'; clipboard-read \'none\'; clipboard-write \'none\'; display-capture \'none\'')
 f.setAttribute('referrerpolicy','no-referrer')
 f.title='隔离运行的内容'
 let port,active=true,started=false
 const timer=setTimeout(()=>{
   if(!active||started)return
   window.removeEventListener('message',ready)
   onlog('error','隔离页面未能启动，请停止后再运行。')
 },14000)
 const ready=e=>{
   if(!active||e.source!==f.contentWindow||e.origin!=='null'||e.data?.type!=='frame-ready')return
   window.removeEventListener('message',ready)
   const ch=new MessageChannel();port=ch.port1
   port.onmessage=e=>{
     const d=e.data
     if(!active || !f.isConnected || !d || !['log','warn','info','debug','error','loaded'].includes(d.type))return
     if(d.type==='loaded'||d.type==='error'){started=true;clearTimeout(timer)}
     onlog(d.type,String(d.text??'').slice(0,4000))
   }
   f.contentWindow.postMessage({type:'render',...payload},'*',[ch.port2])
 }
 window.addEventListener('message',ready)
 f.src=location.protocol==='revonview:'?'revonview://play/frame.html':'./frame.html'
 box.replaceChildren(f)
 mount(f,()=>{active=false;clearTimeout(timer);window.removeEventListener('message',ready);port?.close()})
 return f
}
export function observe(box,handler){
 if(!('IntersectionObserver' in window)){handler();return}
 const io=new IntersectionObserver(rows=>{if(rows.some(x=>x.isIntersecting)){io.disconnect();handler()}},{rootMargin:'300px 0px'})
 io.observe(box);mount(box,()=>io.disconnect())
}
export function safeText(v,max=160){return String(v??'').slice(0,max)}
export function objectURL(blob,box){const url=URL.createObjectURL(blob);mount(box,()=>URL.revokeObjectURL(url));return url}
export function copy(text){send('copy',String(text).slice(0,1500000))}
export const labels={html:'网页',mermaid:'流程图',math:'公式',chart:'图表',card:'交互卡片',three:'三维模型',board:'白板',editor:'代码编辑器',pdf:'PDF 阅读器',media:'音视频',avatar:'虚拟角色',physics:'物理模拟',game:'小游戏',map:'地图',image:'图片',markdown:'Markdown'}
