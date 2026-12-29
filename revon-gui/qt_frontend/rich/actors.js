import {add,node,asset,mount,send,button,object,range,resize,opt,objectURL,cleanJSON,runtime,toast} from './kit.js'

let localCore=null
const decode=bytes=>new TextDecoder().decode(bytes)
async function unpack(file){
 await asset('vendor/fflate.js')
 let count=0,total=0
 const files=fflate.unzipSync(new Uint8Array(file.data),{filter(f){
   if(f.name.includes('..')||f.name.startsWith('/')||f.name.includes('\\')||!/\.(json|atlas|png|webp|jpe?g|moc3|skel|wav|ogg|mp3)$/i.test(f.name))return false
   if(++count>650||(total+=f.originalSize)>160*1024*1024)throw Error('角色包解压后过大。')
   return true
 }})
 return files
}
function sound(files,box,row,lip){
 const key=Object.keys(files).find(k=>/\.(wav|ogg|mp3)$/i.test(k))
 if(!key)return
 const media=add(box,'audio','speech');media.controls=true
 media.src=objectURL(new Blob([files[key]]),box)
 const ctx=new AudioContext(),source=ctx.createMediaElementSource(media),meter=ctx.createAnalyser()
 source.connect(meter);meter.connect(ctx.destination);meter.fftSize=512
 const a=new Uint8Array(meter.fftSize)
 let id
 function read(){meter.getByteTimeDomainData(a);const rms=Math.sqrt(a.reduce((s,x)=>s+(x-128)**2,0)/a.length);lip(Math.min(1,rms/26));id=requestAnimationFrame(read)}
 media.onplay=()=>{ctx.resume();cancelAnimationFrame(id);read()}
 media.onpause=()=>{cancelAnimationFrame(id);lip(0)}
 mount(media,()=>{media.pause();ctx.close();cancelAnimationFrame(id)})
}
function demoSpine(){
 const boxes=[[9,4,383,502],[395,6,375,500],[780,5,371,501],[1156,8,379,498],[11,511,371,504],[390,512,347,505],[738,511,410,507],[1155,512,378,505]]
 const defs={},names=['惊喜','微笑','眨眼','欢呼','好奇','思考','惊讶','抱尾']
 let atlas='fox.png\nsize: 1536,1024\nfilter: Linear,Linear\n'
 boxes.forEach(([x,y,w,h],i)=>{atlas+='pose'+i+'\nbounds: '+[x,y,w,h].join(',')+'\n';defs[names[i]]={type:'region',path:'pose'+i,width:w,height:h}})
 const skeleton={skeleton:{spine:'4.3.17',width:400,height:510},bones:[{name:'root'},{name:'actor',parent:'root'},{name:'mouth',parent:'actor',x:30,y:26}],
  slots:[{name:'body',bone:'actor',attachment:names[0]}],
  skins:[{name:'default',attachments:{body:defs}}],
  animations:{
   '待机':{bones:{actor:{translate:[{time:0,y:0},{time:1.35,y:5},{time:2.7,y:0}]}}},
   '点头':{bones:{actor:{rotate:[{time:0,value:0},{time:.4,value:5},{time:.85,value:-3},{time:1.4,value:0}]}}},
   '跳跃':{bones:{actor:{translate:[{time:0,y:0},{time:.13,y:-8},{time:.37,y:44},{time:.62,y:0},{time:1.1,y:0}]}}}
  }}
 return {skeleton,atlas,names}
}
async function spineView(ctx,files){
 await asset('vendor/skeleton.js')
 const demo=!files
 const keys=Object.keys(files||{})
 const atlasName=keys.find(k=>k.endsWith('.atlas')),modelName=keys.find(k=>k.endsWith('.skel'))||keys.find(k=>k.endsWith('.json')&&!k.includes('__MACOSX'))
 if(!demo&&(!atlasName||!modelName))throw Error('请使用含 skeleton.json 或 .skel、.atlas 和贴图的 Spine ZIP。')
 const sample=demoSpine()
 const atlas=new spine.TextureAtlas(demo?sample.atlas:decode(files[atlasName]))
 for(const page of atlas.pages){
   const img=new Image()
   if(demo)img.src=location.protocol==='revonview:'?'/aurora.png':'/aurora.png'
   else{
     const path=keys.find(k=>k===page.name||k.endsWith('/'+page.name))
     if(!path)throw Error('缺少 Spine 图集贴图 '+page.name)
     img.src=objectURL(new Blob([files[path]]),ctx.box)
   }
   await img.decode();page.setTexture(new spine.CanvasTexture(img))
 }
 const atlasLoader=new spine.AtlasAttachmentLoader(atlas)
 const data=!demo&&modelName.endsWith('.skel')?new spine.SkeletonBinary(atlasLoader).readSkeletonData(files[modelName]):
   new spine.SkeletonJson(atlasLoader).readSkeletonData(demo?sample.skeleton:cleanJSON(decode(files[modelName])))
 const sk=new spine.Skeleton(data),anim=new spine.AnimationState(new spine.AnimationStateData(data))
 const row=ctx.toolbar(),port=add(ctx.box,'div','avatarStage')
 const canvas=add(port,'canvas',''),g=canvas.getContext('2d')
 canvas.width=860;canvas.height=670
 const draw=new spine.SkeletonRenderer(g);draw.triangleRendering=!demo
 let running=!runtime.reduced,opening=0,talking=false,frameId,prev=0,t=0,face=0
 const motions=data.animations.map(a=>a.name)
 const action=opt(add(row,'select',''),motions)
 action.title='动作'
 function change(){if(action.value)anim.setAnimation(0,action.value,true)}
 action.onchange=change;change()
 const expressions=opt(add(row,'select',''),demo?sample.names:data.skins.map(s=>s.name))
 expressions.title='表情 / 皮肤'
 expressions.onchange=()=>{face=expressions.selectedIndex;if(demo)sk.setAttachment('body',expressions.value);else sk.setSkinByName(expressions.value)}
 const jaw=sk.bones.find(b=>/mouth|jaw|唇|嘴/i.test(b.data.name))
 row.append(button('暂停',(_,b)=>{running=!running;b.textContent=running?'暂停':'播放'}),
  button('口型演示',(_,b)=>{talking=b.classList.toggle('active');opening=0}),
  range(0,1,.01,0,v=>{opening=v;talking=false},'嘴部开合'))
 sk.updateWorldTransform(spine.Physics.update)
 const bounds=sk.getBoundsRect()
 if(!Number.isFinite(bounds.width+bounds.height)||bounds.width+bounds.height<=0)throw Error('骨骼没有可见贴图。请检查 Spine 版本和皮肤。')
 const scale=Math.min(790/bounds.width,545/bounds.height)
 if(files)sound(files,ctx.box,row,v=>{opening=v;talking=false})
 function paint(ms){
  if(!canvas.isConnected)return
  const dt=running?Math.min(.05,(ms-prev)/1000):0;prev=ms;t+=dt
  anim.update(dt);anim.apply(sk);sk.update(dt)
  const lip=talking?Math.abs(Math.sin(10*t)*Math.cos(3*t)):opening
  if(jaw&&!demo)jaw.pose.scaleY=jaw.data.setupPose.scaleY*(.45+lip)
  sk.updateWorldTransform(spine.Physics.update)
  g.clearRect(0,0,860,670);g.save();g.translate(430,350);g.scale(scale,-scale)
  g.translate(-bounds.x-bounds.width/2,-bounds.y-bounds.height/2);draw.draw(sk)
  if(demo&&lip>.02){
    const coords=[[28,25],[14,-5],[21,23],[9,20],[24,9],[9,-2],[24,20],[7,4]]
    const b=sk.findBone('actor').appliedPose
    g.transform(b.a,b.c,b.b,b.d,b.worldX,b.worldY)
    const [x,y]=coords[face]
    g.fillStyle='#9b3459';g.beginPath();g.ellipse(x,y,9,3+lip*9,0,0,7);g.fill()
    g.fillStyle='#ffafbd';g.beginPath();g.ellipse(x,y-lip*4,6,lip*4,0,0,7);g.fill()
  }
  g.restore();canvas.dataset.pose=face;canvas.dataset.frame=(t*10|0)
  frameId=requestAnimationFrame(paint)
 }
 paint(0)
 mount(port,()=>{cancelAnimationFrame(frameId);atlas.dispose()})
 add(row,'small','',demo?'Spine 4.3 · Aurora':jaw?'Spine · 嘴部骨骼已连接':'Spine · 角色未提供嘴部骨骼')
}
// Core is supplied separately by the owner, never by model text or a character archive.
// All three scripts and the model execute in the opaque sandbox, never the shell.
async function live(ctx,files){
 if(!localCore){
  add(ctx.box,'div','notice','Live2D 需要自备 Web Core。请先选择授权的 live2dcubismcore.min.js，再重新打开模型 ZIP。')
  return
 }
 const row=ctx.toolbar(),port=add(ctx.box,'div','avatarStage')
 const scripts=await Promise.all(['pixi.js','cubism4.js'].map(n=>fetch('vendor/'+n).then(r=>r.text())))
 const boot=async function(){
   const {sources,files}=window.localAvatar
   for(const s of sources){
      const script=document.createElement('script')
      script.src=URL.createObjectURL(new Blob([s],{type:'text/javascript'}))
      await new Promise((ok,fail)=>{script.onload=ok;script.onerror=fail;document.head.append(script)})
   }
   const list=Object.entries(files).map(([path,data])=>{
     const file=new File([data],path.split('/').at(-1))
     Object.defineProperty(file,'webkitRelativePath',{value:path})
     return file
   })
   const app=new PIXI.Application({resizeTo:window,autoStart:true,backgroundAlpha:0,antialias:true})
   document.body.append(app.view)
   const actor=await PIXI.live2d.Live2DModel.from(list)
   app.stage.addChild(actor);actor.anchor.set(.5,.5)
   function size(){actor.position.set(innerWidth/2,innerHeight/2);actor.scale.set(1);actor.scale.set(Math.min(innerWidth/actor.width,innerHeight/actor.height)*.94)}
   size();addEventListener('resize',size)
   const defs=actor.internalModel.motionManager.definitions||{}
   const keys=Object.keys(defs)
   let lip=0
   actor.internalModel.on('beforeModelUpdate',()=>actor.internalModel.coreModel.setParameterValueById('ParamMouthOpenY',lip))
   addEventListener('message',e=>{
     if(e.source!==parent)return
     if(e.data?.action==='motion'&&keys.length)actor.motion(keys[e.data.index%keys.length],undefined,3)
     if(e.data?.action==='face')actor.expression()
     if(e.data?.action==='lip')lip=Math.max(0,Math.min(1,Number(e.data.value)))
   })
   console.info('Live2D · 就绪')
 }
 const note=add(ctx.box,'div','notice','准备 Live2D 模型…')
 const frame=sandbox(port,{bundle:{files,sources:[scripts[0],localCore,scripts[1]]},
   html:'<body style="background:#152639"></body>',js:'('+boot.toString()+')().catch(e=>console.error(String(e)))'},
   (type,msg)=>{if(type==='error'||type==='info')note.textContent=msg.slice(0,240)})
 let index=0
 const post=(action,value=0)=>frame.contentWindow.postMessage({action,value,index:index++},'*')
 row.append(button('切换动作',()=>post('motion')),button('切换表情',()=>post('face')),node('small','','口型'),range(0,1,.01,0,v=>post('lip',v),'口型'))
 sound(files,ctx.box,row,v=>post('lip',v))
}
export async function render(ctx){
 const {file}=ctx
 const head=ctx.toolbar()
 head.append(button('打开角色 ZIP',()=>send('file')),button('选择本地 Web Core',()=>send('file')))
 add(head,'small','',localCore?'Live2D Core 已选中 · 仅本次窗口有效':'Spine 4.3 / Live2D Cubism · 可附一段本机音频')
 if(file?.kind==='core'){
   if(file.data.byteLength>8*1024*1024)throw Error('Core 文件过大')
   const code=decode(file.data)
   if(!code.includes('Live2DCubismCore'))throw Error('不是可识别的 Cubism Web Core')
   localCore=code
   add(ctx.box,'div','notice','已选择本地运行库。请继续打开含 model3.json、moc3、贴图和动作的模型 ZIP。')
   return
 }
 const files=file?await unpack(file):null
 if(files&&Object.keys(files).some(k=>/\.model3\.json$/i.test(k)))await live(ctx,files)
 else if(ctx.language==='live2d'&&!files)add(ctx.box,'div','notice','请选择本机授权的 Cubism Web Core 和角色 ZIP。')
 else await spineView(ctx,files)
}
