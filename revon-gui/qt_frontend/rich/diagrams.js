import {node,add,button,asset,object,clamp,number,safeText,resize,mount,state,keep,runtime} from './kit.js'
let mermaidCount=0
async function flow(ctx){
 const {box,source}=ctx
 if(source.length>50000||/%%\{|^---|^\s*(click|link|links|callback|href)\s|javascript:/mi.test(source))throw Error('请使用不含外部链接、指令或脚本的 Mermaid 图。')
 await asset('vendor/mermaid.js')
 mermaid.initialize({startOnLoad:false,securityLevel:'strict',theme:'dark',suppressErrorRendering:true,
  maxTextSize:50000,maxEdges:600,flowchart:{htmlLabels:false,useMaxWidth:false},htmlLabels:false,
  themeVariables:{fontFamily:'Segoe UI, Microsoft YaHei UI, sans-serif',primaryColor:'#264966',primaryTextColor:'#e2f4ff',lineColor:'#82b6d9'}})
 const {svg}=await mermaid.render('figure'+(++mermaidCount),source)
 const image=new Image();image.alt='Mermaid 图'
 const doc=new DOMParser().parseFromString(svg,'image/svg+xml'),s=doc.documentElement
 if(s.localName!=='svg')throw Error('图形解析失败')
 s.querySelectorAll('script,object,iframe,image,foreignObject,animate,set').forEach(x=>x.remove())
 for(const n of [s,...s.querySelectorAll('*')])for(const a of [...n.attributes])if(/^on/i.test(a.name)||(/href/i.test(a.name)&&!a.value.startsWith('#')))n.removeAttribute(a.name)
 const view=s.getAttribute('viewBox')?.split(/[ ,]+/).map(Number)||[0,0,600,350]
 const w=clamp(view[2],80,16000),h=clamp(view[3],50,16000)
 s.setAttribute('width',w);s.setAttribute('height',h);s.style.maxWidth='none'
 image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(s))
 image.draggable=false
 const row=ctx.toolbar(),label=node('span','muted'),port=add(box,'div','diagram')
 port.tabIndex=0;port.append(image)
 let zoom=1,x=0,y=0,drag=null
 function draw(){
   const factor=Math.min((port.clientWidth-36)/w,(port.clientHeight-36)/h,2.5)*zoom
   image.style.width=Math.max(1,w*factor)+'px';image.style.height=Math.max(1,h*factor)+'px'
   image.style.transform='translate(calc(-50% + '+x+'px),calc(-50% + '+y+'px))'
   label.textContent=Math.round(zoom*100)+'%'
 }
 function scale(f){zoom=clamp(zoom*f,.15,12);draw()}
 function fit(){zoom=1;x=y=0;draw()}
 row.append(button('−',()=>scale(.8)),label,button('＋',()=>scale(1.25)),button('适应窗口',fit),node('small','','拖动平移，滚轮缩放'))
 port.onwheel=e=>{e.preventDefault();scale(Math.exp(-e.deltaY*.0012))}
 port.onpointerdown=e=>{port.setPointerCapture(e.pointerId);drag=[x-e.clientX,y-e.clientY]}
 port.onpointermove=e=>{if(drag){x=drag[0]+e.clientX;y=drag[1]+e.clientY;draw()}}
 port.onlostpointercapture=()=>drag=null
 port.onkeydown=e=>{if(e.key==='+')scale(1.25);if(e.key==='-')scale(.8);if(e.key==='0')fit()}
 resize(port,draw);fit()
}
async function charts(ctx){
 const opt=object(ctx.source)
 if(!opt.series)throw Error('ECharts 配置需要 series。')
 await asset('vendor/echarts.js')
 if(!ctx.box.isConnected)return
 const row=ctx.toolbar(),port=add(ctx.box,'div','chart')
 const data=Array.isArray(opt.series)?opt.series:[opt.series]
 const xy=!!(opt.xAxis||opt.yAxis)
 if(runtime.card==='chart'){
   // The native card already owns the heading and controls. Leave multi-panel plots intact.
   const simple=xy && ![opt.xAxis,opt.yAxis,opt.grid].some(Array.isArray) &&
                data.every(s=>['line','bar','scatter'].includes(s.type))
   if(!Array.isArray(opt.title)&&!opt.title?.subtext)delete opt.title
   if(simple){
     const legend=data.length>1 || !!opt.legend
     if(!legend)opt.legend={show:false}
     if(legend && !Array.isArray(opt.legend))opt.legend={type:'scroll',top:opt.title?43:1,...opt.legend}
     opt.grid={left:10,right:20,top:(opt.title?52:0)+(legend?36:8)+(opt.yAxis?.name?32:20),bottom:48,containLabel:true}
     if(opt.xAxis?.name)Object.assign(opt.xAxis,{nameLocation:'center',nameGap:29})
     if(opt.xAxis?.name)opt.grid.bottom=61
     if(!opt.dataZoom) opt.dataZoom=[{type:'inside',zoomOnMouseWheel:'ctrl',moveOnMouseWheel:false,preventDefaultMouseMove:false},
       {type:'slider',bottom:3,height:15,borderColor:'#45586d',showDetail:false,brushSelect:false}]
   }
 }
 const configure=o=>{
  if(!o||typeof o!=='object')return
  for(const k of Object.keys(o)){
    if(['renderItem','extraCssText','link','sublink','toolbox','href','backgroundImage','appendTo','triggerEvent'].includes(k)){delete o[k];continue}
    if(k==='tooltip'){o[k]={...o[k],renderMode:'richText',confine:true};delete o[k].formatter}
    if(typeof o[k]==='string'&&o[k].startsWith('image://'))delete o[k]
    else configure(o[k])
  }
 }
 configure(opt)
 opt.backgroundColor='transparent'
 opt.animation=!runtime.reduced && opt.animation!==false
 opt.animationDuration=380
 opt.color ||= ['#6ae1c0','#7caeff','#d3acff','#ffba78','#f38595']
 opt.tooltip={trigger:xy?'axis':'item',...opt.tooltip,renderMode:'richText',confine:true}
 if(data.some(s=>s.name)&&!opt.legend)opt.legend={}
 if(xy&&!opt.dataZoom)opt.dataZoom=[{type:'inside',filterMode:'filter'},{type:'slider',height:20,bottom:8}]
 if(xy&&!opt.grid)opt.grid={left:'9%',right:'6%',top:opt.title?83:52,bottom:70,containLabel:true}
 if(opt.title&&opt.legend&&!Array.isArray(opt.legend))opt.legend.top??=32
 const key=ctx.key+'-chart'
 const chart=echarts.init(port,'dark',{renderer:'canvas',devicePixelRatio:Math.min(2,window.devicePixelRatio||1)})
 mount(port,()=>chart.dispose())
 const view=state[key]&&typeof state[key]==='object'?{...state[key]}:{}
 function remember(){
   if(port.isConnected)keep(key,view)
 }
 const reset=()=>{
   for(const prop of Object.keys(view))delete view[prop]
   chart.clear();chart.setOption(opt,true)
   remember()
 }
 port.resetView=reset
 chart.setOption(opt,true)
 // Only restore interaction state for this exact document. Never rewrite original data.
 if(Array.isArray(view.ranges)&&opt.dataZoom){
   const batch=view.ranges.filter(z=>z&&Number.isFinite(z.start)&&Number.isFinite(z.end)&&z.end>z.start&&z.start>=0&&z.end<=100)
   if(batch.length)chart.dispatchAction({type:'dataZoom',batch},{silent:true})
 }
 if(view.selected&&typeof view.selected==='object'&&opt.legend){
   chart.setOption({legend:{selected:view.selected}})
 }
 chart.on('datazoom',e=>{
   const items=e.batch||[e]
   const ranges=items.map((r,i)=>({dataZoomId:r.dataZoomId,start:r.start,end:r.end,dataZoomIndex:r.dataZoomIndex??i}))
   if(ranges.some(z=>Number.isFinite(z.start)&&Number.isFinite(z.end))){
     view.ranges=ranges.map(({dataZoomIndex,start,end})=>({dataZoomIndex,start,end}))
     remember()
   }
 })
 chart.on('legendselectchanged',e=>{view.selected=e.selected;remember()})
 row.append(button('还原图表',reset),node('small','',xy?'拖动底部滑块筛选范围，悬停查看数值':'悬停查看数值，点击图例筛选'))
 port.chart=chart
 let animation=0
 resize(port,()=>{
   if(animation)return
   animation=requestAnimationFrame(()=>{
     animation=0
     if(port.isConnected && !chart.isDisposed() && port.clientWidth && port.clientHeight &&
       (chart.getWidth()!==port.clientWidth || chart.getHeight()!==port.clientHeight))chart.resize()
   })
 })
}
async function maps(ctx){
 const spec=object(ctx.source)
 await Promise.all([asset('vendor/leaflet.js'),asset('vendor/leaflet.css'),asset('vendor/topo.js')])
 const row=ctx.toolbar()
 const port=add(ctx.box,'div','map')
 const center=spec.center||[29,108]
 const map=L.map(port,{worldCopyJump:true,attributionControl:false,preferCanvas:true,minZoom:1,maxZoom:18,scrollWheelZoom:false})
 const zoom=clamp(number(spec.zoom,4),1,18)
 const home=()=>map.setView(center,zoom)
 home()
 const atlas=await fetch('vendor/world.json').then(r=>r.json())
 if(!port.isConnected){map.remove();return}
 L.geoJSON(topojson.feature(atlas,atlas.objects.countries),{style:{color:'#7598b2',weight:.9,fillColor:'#285271',fillOpacity:.94},onEachFeature:(f,l)=>l.bindTooltip(node('span','',f.properties?.name||''))}).addTo(map)
 const geo=spec.geojson||(spec.type?.startsWith?.('Feature')?spec:null)
 if(geo){
  const layer=L.geoJSON(geo,{style:{color:'#82f6c8',weight:2,fillOpacity:.25},pointToLayer:(f,p)=>L.circleMarker(p,{radius:6,color:'#ffbe7d'}),onEachFeature:(f,l)=>l.bindPopup(node('span','',safeText(f.properties?.name||'标记')))}).addTo(map)
  if(!spec.center&&layer.getBounds().isValid())map.fitBounds(layer.getBounds(),{maxZoom:12,padding:[25,25]})
 }
 const key=ctx.key+'-pins'
 const originals=Array.isArray(state[key+'-source'])?state[key+'-source']:(spec.markers||[]).map(p=>Array.isArray(p)?{lat:p[0],lng:p[1],label:p[2]}:p)
 let points=Array.isArray(state[key])?state[key]:[]
 const group=L.layerGroup().addTo(map)
 const redraw=()=>{
  group.clearLayers()
  for(const [index,p] of [...originals,...points].slice(0,300).entries()){
    const y=+(p.lat??p[0]),x=+(p.lng??p.lon??p[1])
    if(!Number.isFinite(x+y)||Math.abs(y)>90||Math.abs(x)>180)continue
    const title=safeText(p.label||p.name||p[2]||('标记 '+(index+1)))
    const pin=L.marker([y,x],{draggable:true,icon:L.divIcon({className:'pin',html:'<i></i>',iconSize:[20,26],iconAnchor:[10,25]})})
    pin.bindTooltip(node('b','',title)).bindPopup(()=>{const loc=pin.getLatLng();return node('span','',title+' · '+loc.lat.toFixed(4)+', '+loc.lng.toFixed(4))})
    pin.on('dragend',()=>{const pos=pin.getLatLng().wrap();p.lat=pos.lat;p.lng=pos.lng;keep(key+'-source',originals);keep(key,points)})
    group.addLayer(pin)
  }
 }
 redraw()
 let placing=false
 const place=button('添加标记',(_,btn)=>{placing=!placing;btn.classList.toggle('active',placing);port.style.cursor=placing?'crosshair':''})
 map.on('click',e=>{
  if(!placing||points.length>=200)return
  const ll=e.latlng.wrap()
  points.push({lat:ll.lat,lng:ll.lng});keep(key,points);redraw();place.click()
 })
 row.append(place,button('撤销标记',()=>{points.pop();keep(key,points);redraw()}),button('复位',home),node('small','','离线国界 · Natural Earth'))
 port.onwheel=e=>{if(e.ctrlKey){e.preventDefault();map.setZoom(map.getZoom()+(e.deltaY<0?1:-1))}}
 port.map=map
 resize(port,()=>map.invalidateSize());mount(port,()=>map.remove())
}
export async function render(ctx){return ({mermaid:flow,chart:charts,map:maps})[ctx.kind](ctx)}
