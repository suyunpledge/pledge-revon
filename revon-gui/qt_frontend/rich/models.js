import {node,add,button,object,range,number,clamp,mount,resize,cleanJSON} from './kit.js'
import * as T from './vendor/three.mjs'

function part(spec,i){
 const shape=spec.type||spec.shape||'box'
 const size=(spec.size||[1,1,1]).map(x=>clamp(number(x,1),.005,2000))
 const r=size[0]||1,h=size[1]||1
 const geometry=shape==='sphere'?new T.SphereGeometry(r,36,24):
    shape==='cylinder'?new T.CylinderGeometry(r,r,h,48):shape==='cone'?new T.ConeGeometry(r,h,48):
    shape==='torus'?new T.TorusGeometry(r,h,16,60):new T.BoxGeometry(r,h,size[2]||1)
 const mesh=new T.Mesh(geometry,new T.MeshStandardMaterial({color:spec.color||['#78dccc','#808ffc','#fdb876'][i%3],
   roughness:.38,metalness:.24,transparent:spec.opacity<1,opacity:clamp(number(spec.opacity,1),0,1)}))
 mesh.position.fromArray(spec.position||[0,i,0]);if(spec.rotation)mesh.rotation.fromArray(spec.rotation.slice(0,3))
 mesh.name=String(spec.name||'部件 '+(i+1));return mesh
}
function assembly(){
 const parts=[{name:'下壳体',type:'cylinder',position:[0,-.58,0],size:[1.48,.22],color:'#6b86ce'},
 {name:'下密封圈',type:'torus',position:[0,-.39,0],rotation:[Math.PI/2,0,0],size:[1.28,.06],color:'#ffbc77'},
 {name:'内芯',type:'cylinder',position:[0,-.04,0],size:[.78,.57],color:'#54d7c7'},
 {name:'主轴',type:'cylinder',position:[0,.35,0],size:[.24,1.1],color:'#dae6f7'},
 {name:'上密封圈',type:'torus',position:[0,.28,0],rotation:[Math.PI/2,0,0],size:[1.28,.06],color:'#ffbc77'},
 {name:'上盖',type:'cylinder',position:[0,.47,0],size:[1.48,.2],color:'#8eb7f2',opacity:.74}]
 for(let i=0;i<6;i++){
   const a=i*Math.PI/3
   parts.push({name:'固定件 '+(i+1),type:'cylinder',size:[.095,.22],position:[1.12*Math.cos(a),.64,1.12*Math.sin(a)],color:'#cadaef'})
 }
 return parts
}
async function build(ctx){
 const model=new T.Group(),{file}=ctx
 if(file){
  const fmt=file.kind
  if(fmt==='obj')return new T.OBJLoader().parse(new TextDecoder().decode(file.data))
  if(fmt==='stl')model.add(new T.Mesh(new T.STLLoader().parse(file.data),new T.MeshStandardMaterial({color:'#93c7f6'})))
  else{
   const manager=new T.LoadingManager()
   manager.setURLModifier(url=>{if(!/^(?:data:|blob:)/.test(url))throw Error('请使用内嵌资源的 glTF 或 GLB。');return url})
   return (await new T.GLTFLoader(manager).parseAsync(file.data,'')).scene
  }
 }else{
  const data=object(ctx.source)
  if(data.asset&&data.scenes)return (await new T.GLTFLoader().parseAsync(ctx.source,'')).scene
  if(!data.parts&&data.preset!=='assembly')throw Error('请提供 parts 部件数组，或在交互预览中打开 GLB、OBJ、STL。')
  const defs=data.parts||assembly()
  if(!Array.isArray(defs)||!defs.length||defs.length>500)throw Error('需要 1 到 500 个部件。')
  defs.forEach((p,i)=>model.add(part(p,i)))
 }
 return model
}

export async function render(ctx){
 const model=await build(ctx)
 if(!ctx.box.isConnected)return
 const bounds=new T.Box3().setFromObject(model)
 if(bounds.isEmpty())throw Error('模型里没有可显示的网格。')
 const center=bounds.getCenter(new T.Vector3()),radius=bounds.getBoundingSphere(new T.Sphere()).radius
 if(!Number.isFinite(radius)||radius<=0)throw Error('请检查坐标和尺寸。')
 const scene=new T.Scene(),prefix=new T.Group()
 prefix.add(model);prefix.position.copy(center).multiplyScalar(-1);scene.add(prefix)
 const chunks=[]
 model.traverse(m=>{
  if(!m.isMesh)return
  const v=new T.Box3().setFromObject(m).getCenter(new T.Vector3()).sub(center)
  if(v.length()<radius*.02)v.set(0,1,0)
  v.y*=2.25
  const amount=clamp(v.length()/radius,.25,1.6)*radius*.9
  const delta=v.normalize().multiplyScalar(amount)
  if(m.parent){
   const inverse=m.parent.matrixWorld.clone().invert()
   delta.applyMatrix4(inverse).sub(new T.Vector3().applyMatrix4(inverse))
  }
  chunks.push({m,base:m.position.clone(),delta})
 })
 if(!chunks.length)throw Error('当前模型没有网格。')
 scene.add(new T.HemisphereLight(0xd8f2ff,0x6381ad,1.8))
 for(const [x,y,z,p] of [[3,6,5,2.6],[-5,3,-4,2.1]]){
  const light=new T.DirectionalLight(0xf6faff,p);light.position.set(x,y,z);scene.add(light)
 }
 const row=ctx.toolbar(),port=add(ctx.box,'div','scene')
 const camera=new T.PerspectiveCamera(36,1,radius/1000,radius*1000)
 const renderer=new T.WebGLRenderer({antialias:true,alpha:true,powerPreference:'low-power'})
 renderer.setPixelRatio(Math.min(devicePixelRatio,2));port.append(renderer.domElement)
 const controls=new T.OrbitControls(camera,renderer.domElement)
 controls.minDistance=radius*.16;controls.maxDistance=radius*20;controls.zoomToCursor=true
 const paint=()=>renderer.render(scene,camera)
 function fit(){
    const w=Math.max(port.clientWidth,1),h=Math.max(port.clientHeight,1)
    camera.aspect=w/h;camera.updateProjectionMatrix()
    renderer.setSize(w,h);paint()
 }
 const reset=()=>{camera.position.set(3.5,2.7,4.5).normalize().multiplyScalar(radius*3.65);controls.target.set(0,0,0);controls.update();paint()}
 controls.addEventListener('change',paint)
 const label=node('label','','拆解')
 const slider=range(0,1,.01,0,value=>{
   for(const {m,base,delta} of chunks)m.position.copy(base).addScaledVector(delta,value)
   renderer.domElement.dataset.explode=String(value);paint()
 },'拆解模型')
 slider.disabled=chunks.length<2;label.append(slider)
 row.append(label,button('复位',()=>{slider.value=0;slider.oninput();reset()}),button('线框',(_,b)=>{
  const wire=b.classList.toggle('active')
  for(const {m} of chunks)for(const mat of [].concat(m.material)){mat.wireframe=wire;mat.needsUpdate=true}
  paint()
 }),node('small','',chunks.length+' 个部件 · 拖动旋转，滚轮缩放'))
 fit();reset();resize(port,fit)
 mount(port,()=>{
   controls.dispose()
   model.traverse(m=>{if(!m.isMesh)return;m.geometry?.dispose();for(const a of [].concat(m.material)){for(const t of Object.values(a))if(t?.isTexture)t.dispose();a.dispose()}})
   renderer.dispose();renderer.forceContextLoss()
 })
}
