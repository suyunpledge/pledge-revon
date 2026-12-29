import {add,node,button,asset,object,clamp,number,mount,resize,range,sandbox,runtime} from './kit.js'

function clock(port,paint){
 let id=0,last=performance.now(),on=true,visible=true
 function frame(now){
  const delta=Math.min(.04,(now-last)/1000);last=now
  if(on&&visible&&port.isConnected&&!document.hidden)paint(delta)
  id=requestAnimationFrame(frame)
 }
 const io=new IntersectionObserver(e=>{visible=e[0].isIntersecting});io.observe(port)
 id=requestAnimationFrame(frame)
 mount(port,()=>{cancelAnimationFrame(id);io.disconnect()})
 return enabled=>{on=enabled}
}
async function physics(ctx){
 await asset('vendor/matter.js')
 const o=object(ctx.source),M=window.Matter
 const row=ctx.toolbar(),port=add(ctx.box,'div','stagebox'),canvas=add(port,'canvas','sim')
 const g=canvas.getContext('2d'),w=840,h=460
 canvas.width=w*2;canvas.height=h*2;g.scale(2,2)
 const engine=M.Engine.create({enableSleeping:true})
 const world=engine.world
 let count=0,paused=false,grab=null
 const wall={isStatic:true,render:{fillStyle:'#486884'}}
 const edges=[M.Bodies.rectangle(w/2,h+7,w,38,wall),M.Bodies.rectangle(-8,h/2,32,h,wall),M.Bodies.rectangle(w+8,h/2,32,h,wall)]
 const colors=['#77dfcd','#ffd188','#a8aeff','#68c3f3','#e89fbf']
 function body(def,i){
  const style={restitution:clamp(number(def.restitution,.61),0,1),friction:.38,isStatic:!!def.static,render:{fillStyle:def.color||colors[i%5]}}
  const x=clamp(number(def.x,100+(i*83)%650),0,w),y=clamp(number(def.y,55+Math.floor(i/8)*68),-h,h-20)
  const b=def.type==='box'?M.Bodies.rectangle(x,y,clamp(number(def.width,49),5,w),clamp(number(def.height,49),5,h),style):
    M.Bodies.circle(x,y,clamp(number(def.radius,22),4,180),style)
  M.Body.setAngle(b,number(def.angle));M.Composite.add(world,b);count++
 }
 function reset(){
  grab=null;M.Composite.clear(world,false);M.Engine.clear(engine);count=0
  M.Composite.add(world,edges)
  if(Array.isArray(o.bodies))o.bodies.slice(0,180).forEach(body)
  else{
   body({x:278,y:270,width:250,height:15,angle:.25,type:'box',static:true,color:'#567999'},0)
   body({x:567,y:196,width:228,height:15,angle:-.32,type:'box',static:true,color:'#567999'},1)
   for(let i=0;i<clamp(number(o.count,12),1,120);i++)body({type:i%3===0?'box':'circle'},i)
  }
  draw()
 }
 function draw(){
  g.clearRect(0,0,w,h)
  g.fillStyle='#7290aa55'
  for(let x=20;x<w;x+=30)for(let y=20;y<h;y+=30)g.fillRect(x,y,1.5,1.5)
  for(const b of M.Composite.allBodies(world)){
   g.beginPath()
   if(b.circleRadius)g.arc(b.position.x,b.position.y,b.circleRadius,0,Math.PI*2)
   else b.vertices.forEach((p,i)=>i?g.lineTo(p.x,p.y):g.moveTo(p.x,p.y))
   g.closePath();g.fillStyle=b.render.fillStyle;g.fill()
   g.lineWidth=1.5;g.strokeStyle='#e5f9ff55';g.stroke()
   if(!b.isStatic){g.beginPath();g.arc(b.position.x+Math.cos(b.angle)*8,b.position.y+Math.sin(b.angle)*8,3,0,7);g.fillStyle='#16354999';g.fill()}
  }
  canvas.dataset.bodies=count
 }
 function point(e){const r=canvas.getBoundingClientRect();return {x:(e.clientX-r.left)/r.width*w,y:(e.clientY-r.top)/r.height*h}}
 canvas.onpointerdown=e=>{
  const p=point(e),b=M.Query.point(M.Composite.allBodies(world),p).find(b=>!b.isStatic)
  canvas.setPointerCapture(e.pointerId)
  if(b){grab=M.Constraint.create({pointA:p,bodyB:b,length:0,stiffness:.2});M.Sleeping.set(b,false);M.Composite.add(world,grab)}
  else if(count<180)body(p,count)
  draw()
 }
 canvas.onpointermove=e=>{if(grab){grab.pointA=point(e);M.Sleeping.set(grab.bodyB,false);if(paused){M.Body.setPosition(grab.bodyB,point(e));draw()}}}
 canvas.onlostpointercapture=()=>{if(grab)M.Composite.remove(world,grab);grab=null}
 engine.gravity.y=clamp(number(o.gravity,.95),-2,3)
 let accumulator=0
 const toggle=clock(port,dt=>{accumulator+=dt;while(accumulator>=1/60){M.Engine.update(engine,1000/60);accumulator-=1/60}draw()})
 const label=node('span','muted','重力 '+engine.gravity.y)
 row.append(button('暂停',(_,b)=>{paused=!paused;toggle(!paused);b.textContent=paused?'继续':'暂停'}),
   button('单步',()=>{M.Engine.update(engine,1000/60);draw()}),button('重置',reset),label,
   range(-2,3,.05,engine.gravity.y,v=>{engine.gravity.y=v;label.textContent='重力 '+v;for(const b of world.bodies)M.Sleeping.set(b,false)},'重力'),
   node('small','','拖动物体 · 点击空白处添加'))
 reset();mount(port,()=>{M.Composite.clear(world,false);M.Engine.clear(engine)})
}
function game(ctx){
 const row=ctx.toolbar(),source=ctx.source.trim()
 if(!source.startsWith('{')&&source){
  const box=add(ctx.box,'div','runner')
  const launch=()=>sandbox(box,source.startsWith('<')?{html:source}:{html:'<body><canvas id="game" width="800" height="450"></canvas></body>',js:source},(type,line)=>{if(type==='error')box.dataset.error=line})
  row.append(button('开始游戏',launch,'primary'),button('停止',()=>box.replaceChildren()),node('small','','在隔离页面中运行 · 点击画面获取键盘焦点'))
  return
 }
 const cfg=object(source),port=add(ctx.box,'div','stagebox'),canvas=add(port,'canvas','sim')
 canvas.width=1600;canvas.height=880;canvas.tabIndex=0;canvas.setAttribute('aria-label','拾光航线，方向键或鼠标控制')
 const g=canvas.getContext('2d');g.scale(2,2)
 const label=node('strong',''),hint=node('small','','方向键 / WASD 或拖动 · 收集光点，避开橙色障碍')
 let hero,goal,rocks,stars,t,lives,score,running=false,target=null,immunity=0
 const keys=new Set()
 function reset(){
  hero={x:95,y:228};goal={x:660,y:166};lives=3;score=0;t=0;immunity=0;target=null
  rocks=Array.from({length:5},(_,i)=>({x:226+i*100,y:0,r:13+i%3*4}))
  stars=Array.from({length:97},()=>[Math.random()*800,Math.random()*440,Math.random()*2+.3])
 }
 function circle(x,y,r,color){g.fillStyle=color;g.beginPath();g.arc(x,y,r,0,7);g.fill()}
 function paint(dt){
  if(running&&lives>0){
   t+=dt*clamp(number(cfg.speed,1),.4,3);immunity=Math.max(0,immunity-dt)
   const axis=(a,b)=>Number(keys.has(a)||keys.has(b))
   if(keys.size){hero.x+=dt*270*(axis('ArrowRight','d')-axis('ArrowLeft','a'));hero.y+=dt*270*(axis('ArrowDown','s')-axis('ArrowUp','w'))}
   else if(target){const dx=target.x-hero.x,dy=target.y-hero.y,v=Math.min(1,315*dt/(Math.hypot(dx,dy)||1));hero.x+=dx*v;hero.y+=dy*v}
   hero.x=clamp(hero.x,14,786);hero.y=clamp(hero.y,14,426)
   if(Math.hypot(goal.x-hero.x,goal.y-hero.y)<28){score++;goal={x:goal.x>400?85:715,y:50+Math.random()*340}}
  }
  label.textContent='拾光航线   '+score+' 分  ·  '+lives+' 次机会'
  canvas.dataset.score=score;canvas.dataset.x=Math.round(hero.x)
  g.clearRect(0,0,800,440)
  for(const [x,y,r] of stars)circle(x,y,r,'#c0def888')
  rocks.forEach((b,i)=>{
   b.y=220+Math.sin(t*(1+i*.15)+i*1.5)*180
   if(running&&lives&&!immunity&&Math.hypot(b.x-hero.x,b.y-hero.y)<b.r+10){lives--;immunity=1.4;if(!lives){running=false;start.textContent='再来一局'}}
   circle(b.x,b.y,b.r+9,'#ff84411f');circle(b.x,b.y,b.r,'#ffc18a');circle(b.x-2,b.y,8,'#ad552c')
  })
  circle(goal.x,goal.y,28+3*Math.sin(t*4),'#4de3d238');circle(goal.x,goal.y,12,'#75ffd3')
  circle(hero.x,hero.y,21,'#84c1fe34');circle(hero.x,hero.y,12,immunity?'#ffe8b8':'#90bfff');circle(hero.x,hero.y,5,'white')
  if(!running){g.fillStyle='#edf8ff';g.textAlign='center';g.font='bold 24px Microsoft YaHei UI';g.fillText(lives?'点击画面开始或继续':'本局结束 · '+score+' 分',400,220)}
 }
 function begin(){if(!lives)reset();running=true;start.textContent='暂停';canvas.focus({preventScroll:true})}
 const start=button('开始',()=>{if(!running)begin();else{running=false;start.textContent='继续'}},'primary')
 row.append(start,button('重置',()=>{reset();begin()}),label,hint)
 canvas.onkeydown=e=>{if(['ArrowRight','ArrowLeft','ArrowDown','ArrowUp','w','a','s','d'].includes(e.key)){e.preventDefault();target=null;keys.add(e.key);begin()}}
 canvas.onkeyup=e=>keys.delete(e.key)
 canvas.onblur=()=>{keys.clear();if(running){running=false;start.textContent='继续'}}
 const follow=e=>{const r=canvas.getBoundingClientRect();target={x:(e.clientX-r.left)*800/r.width,y:(e.clientY-r.top)*440/r.height}}
 canvas.onpointerdown=e=>{begin();canvas.setPointerCapture(e.pointerId);follow(e)}
 canvas.onpointermove=e=>{if(running&&e.buttons)follow(e)}
 reset();paint(0);clock(port,paint)
}
export function render(ctx){return ctx.kind==='physics'?physics(ctx):game(ctx)}
