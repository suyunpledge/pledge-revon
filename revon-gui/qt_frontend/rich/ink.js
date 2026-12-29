import {node,add,button,range,download,toast,state,keep,resize,mount,object,safeText,objectURL} from './kit.js'
export function annotate(row,port,key,baseImage,config={}){
 const canvas=add(port,'canvas','ink')
 const g=canvas.getContext('2d')
 let parts=Array.isArray(state[key])?state[key]:[],current=null,mode='pen',color='#58e3c1',stroke=3
 const label=node('input','note');label.type='text';label.placeholder='批注后点击画布';label.maxLength=120;label.hidden=true
 const tools=[]
 for(const [what,caption] of [['pen','画笔'],['circle','圈选'],['line','直线'],['text','批注']]){
   const b=button(caption,()=>{mode=what;label.hidden=mode!=='text';tools.forEach(t=>t.classList.toggle('active',t===b));if(!label.hidden)label.focus()},what===mode?'active':'')
   tools.push(b);row.append(b)
 }
 const palette=add(row,'input','palette');palette.type='color';palette.value=color;palette.title='颜色';palette.oninput=()=>color=palette.value
 row.append(range(1,12,1,3,n=>stroke=n,'线宽'),label)
 function point(e){const r=canvas.getBoundingClientRect();return [+(Math.min(1,Math.max(0,(e.clientX-r.left)/r.width))).toFixed(5),+(Math.min(1,Math.max(0,(e.clientY-r.top)/r.height))).toFixed(5)]}
 function draw(ctx,item,w,h){
   if(!item.points?.length)return
   const [a,b]=item.points[0],[c,d]=item.points.at(-1)
   ctx.lineWidth=Math.max(1,item.stroke*w/820);ctx.strokeStyle=item.color;ctx.fillStyle=item.color;ctx.lineCap='round';ctx.lineJoin='round'
   ctx.beginPath()
   if(item.mode==='text'){
    ctx.font='500 '+Math.max(13,w*.025)+'px "Microsoft YaHei UI", sans-serif'
    ctx.fillText(item.text,a*w,b*h,Math.max(5,(1-a)*w));return
   }
   if(item.mode==='circle')ctx.ellipse((a+c)/2*w,(b+d)/2*h,Math.abs(c-a)/2*w,Math.abs(d-b)/2*h,0,0,Math.PI*2)
   else {
     ctx.moveTo(a*w,b*h)
     if(item.mode==='line')ctx.lineTo(c*w,d*h)
     else {for(const p of item.points)ctx.lineTo(p[0]*w,p[1]*h);ctx.lineTo(c*w+.1,d*h+.1)}
   }
   ctx.stroke()
 }
 function paint(){
   const w=canvas.width,h=canvas.height;g.clearRect(0,0,w,h)
   for(const p of parts)draw(g,p,w,h)
   if(current)draw(g,current,w,h)
   canvas.dataset.count=parts.length
 }
 function fit(){const dpr=Math.min(2,devicePixelRatio);canvas.width=Math.min(5000,Math.max(1,port.clientWidth*dpr));canvas.height=Math.min(6800,Math.max(1,port.clientHeight*dpr));paint()}
 function save(){keep(key,parts,true);paint()}
 canvas.onpointerdown=e=>{
   if(current||e.button!==0)return
   if(mode==='text'&&!label.value.trim()){label.focus();toast('请先填写批注');return}
   canvas.setPointerCapture(e.pointerId)
   current={mode,points:[point(e)],color,stroke,text:mode==='text'?label.value:''}
   paint()
 }
 canvas.onpointermove=e=>{
  if(!current||!canvas.hasPointerCapture(e.pointerId))return
  const p=point(e)
  if(mode==='pen'&&current.points.length<1200)current.points.push(p)
  else if(mode!=='text')current.points[1]=p
  paint()
 }
 canvas.onpointerup=e=>{
   if(!current||!canvas.hasPointerCapture(e.pointerId))return
   if(JSON.stringify(parts).length>900000){toast('批注已达本页上限，请先导出。');current=null;paint();return}
   parts.push(current);current=null;save()
 }
 canvas.onpointercancel=()=>{current=null;paint()}
 row.append(button('撤销',()=>{parts.pop();save()}),button('清空',()=>{parts=[];save()}),button('导出 PNG',()=>{
   const out=node('canvas');out.width=canvas.width;out.height=canvas.height
   const c=out.getContext('2d');c.fillStyle=config.white?'#fff':'#112836';c.fillRect(0,0,out.width,out.height)
   if(baseImage?.width)c.drawImage(baseImage,0,0,out.width,out.height)
   c.drawImage(canvas,0,0)
   download('批注.png',out.toDataURL().split(',')[1],'image/png')
 }))
 fit();resize(port,fit);return {canvas,fit}
}
export async function render(ctx){
 const row=ctx.toolbar(),port=add(ctx.box,'div','pad')
 let source=ctx.source.trim()
 if(source.startsWith('{'))source=object(source).svg||''
 if(source&&source.startsWith('<')){
  const cleaned=DOMPurify.sanitize(source,{USE_PROFILES:{svg:true,svgFilters:true},
       FORBID_TAGS:['script','foreignObject','image','use','animate','set','style'],FORBID_ATTR:['href','xlink:href','style']})
  const img=add(port,'img','base')
  img.src=objectURL(new Blob([cleaned],{type:'image/svg+xml'}),port)
  try{await img.decode()}catch{throw Error('无法解析 SVG 画布。')}
  const bg=add(port,'canvas','boardbg')
  function fit(){
    bg.width=port.clientWidth*2;bg.height=port.clientHeight*2
    const scale=Math.min(bg.width/img.naturalWidth,bg.height/img.naturalHeight)
    const w=img.naturalWidth*scale,h=img.naturalHeight*scale
    bg.getContext('2d').drawImage(img,(bg.width-w)/2,(bg.height-h)/2,w,h)
  }
  img.hidden=true;fit();resize(port,fit)
  annotate(row,port,ctx.key+'-board',bg)
 }else if(source && ctx.language==='canvas' && !source.startsWith('{')){
  const {render}=await import('./code.js')
  ctx.box.replaceChildren();return render({...ctx,kind:'editor',language:'javascript',source:'const canvas = document.createElement("canvas");\ndocument.body.append(canvas);\ncanvas.width=700;canvas.height=400;\n'+source})
 }else annotate(row,port,ctx.key+'-board')
}
