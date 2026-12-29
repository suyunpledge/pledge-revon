import {add,node,labels,button} from './kit.js'
const json=JSON.stringify
export const examples={
 markdown:{kind:'markdown',source:'# 观察简谐运动\n\n**周期**是完成一次往复所需的时间。[查看背景资料](https://zh.wikipedia.org/wiki/简谐运动)\n\n| 时间 t | 位移 x | 方向 |\n|:--|--:|:--|\n|0|1|向左|\n|T / 4|0|向左|\n|T / 2|−1|向右|\n\n> 保持振幅不变，比较频率对周期的影响。'},
 html:{kind:'html',language:'html',source:'<!doctype html><html lang="zh"><meta charset="utf-8"><style>body{background:#152739;color:#def7ff;display:grid;place-items:center;height:100vh;font:16px system-ui}section{text-align:center}input{width:240px}strong{font-size:50px;color:#77edcb;display:block}</style><section>行程费用<strong id="val"></strong><input type="range" min="0" max="20" value="4" id="km"><p id="label"></p></section><script>km.oninput=()=>{val.textContent=(6+2*km.value)+" 元";label.textContent=km.value+" 公里"};km.oninput()</script></html>'},
 math:{kind:'markdown',source:'## 高斯积分\n\n当 $a>0$ 时，积分可以写成\n\n$$\\int_{-\\infty}^{\\infty}e^{-a x^2}\\,dx=\\sqrt{\\frac{\\pi}{a}}$$\n\n一维情形也可从二维极坐标推导。'},
 mermaid:{kind:'mermaid',source:'flowchart LR\n A[提出问题] --> B[采集证据]\n B --> C{可复现？}\n C -->|是| D[形成结论]\n C -->|否| B'},
 chart:{kind:'chart',source:json({tooltip:{trigger:'axis'},legend:{},xAxis:{type:'category',data:['一月','二月','三月','四月','五月','六月','七月']},yAxis:{type:'value'},series:[{name:'实测',type:'line',smooth:true,data:[13,29,21,38,29,54,51]},{name:'估算',type:'bar',data:[11,18,25,32,38,43,47]}]},null,2)},
 card:{kind:'card',source:json({title:'学习计划',type:'object',properties:{topic:{type:'string',title:'学习主题',default:'概率论',minLength:1},level:{type:'string',enum:['入门','提高','深入'],title:'难度'},minutes:{type:'integer',minimum:10,maximum:90,multipleOf:5,default:30,title:'每天用时（分钟）'},review:{type:'boolean',title:'包含错题复习',default:true}},required:['topic']},null,2)},
 three:{kind:'three',source:'{"preset":"assembly"}'},
 board:{kind:'board',source:'<svg xmlns="http://www.w3.org/2000/svg" width="720" height="360" viewBox="0 0 720 360"><g fill="none" stroke="#7cdbef" stroke-width="3"><circle cx="360" cy="180" r="126"/><path d="M234 180H486L360 54Z M360 54V306" stroke="#83e5c0"/></g><g fill="#eefaff" font-size="20"><text x="352" y="37">A</text><text x="206" y="184">B</text><text x="496" y="184">C</text></g></svg>'},
 editor:{kind:'editor',language:'javascript',source:'function average(values) {\n  const sum = values.reduce((a, b) => a + b, 0);\n  return sum / values.length;\n}\nconst samples = [9, 18, 24];\nconsole.log("均值", average(samples));'},
 pdf:{kind:'pdf',source:'{"demo":true}'},
 media:{kind:'media',source:'{"demo":true}'},
 avatar:{kind:'avatar',source:'{"name":"Aurora"}'},
 physics:{kind:'physics',source:'{"gravity":0.9,"count":15}'},
 game:{kind:'game',source:'{"speed":1}'},
 map:{kind:'map',source:json({center:[31,108],zoom:4,markers:[{lat:31.23,lng:121.47,label:'上海'},{lat:39.9,lng:116.4,label:'北京'},{lat:30.59,lng:114.3,label:'武汉'}]})}
}
const tips={
 markdown:'markdown-it · 排版和表格',html:'隔离运行 HTML、CSS 与 JS',math:'KaTeX · 行内与独立公式',mermaid:'Mermaid · 平移与缩放',chart:'ECharts · 筛选和悬浮',card:'JSON Schema · 表单与控件',three:'Three.js · 旋转与拆解',board:'Canvas / SVG · 标注',editor:'Monaco · 编辑与调试',pdf:'PDF.js · 阅读和批注',media:'HTML5 · 播放与进度',avatar:'Live2D / Spine · 角色包',physics:'Matter.js · 重力与碰撞',game:'Canvas / WebGL · 键鼠',map:'Leaflet · 离线地图与标记'
}
const glyphs=['M↓','</>','∑','⑂','▥','☷','◇','✎','{ }','P','▶','✦','◉','✣','⌖']
export function gallery(host,open){
 const box=add(host,'section','gallery')
 add(box,'h1','','交互预览')
 add(box,'p','muted','打开本机文件，或从下方选择一个示例。对话中的对应内容会直接显示在回复里。')
 const grid=add(box,'div','grid')
 Object.entries(examples).forEach(([k,v],i)=>{
  const b=button('',()=>open(v),'sample');b.dataset.demo=k
  add(b,'span','icon',glyphs[i]);const s=add(b,'span','meta')
  add(s,'strong','',k==='math'?'数学公式':labels[k]);add(s,'small','',tips[k]);grid.append(b)
 })
 const quick=add(box,'div','quick')
 const head=add(quick,'div','row')
 add(head,'strong','','粘贴预览')
 const sel=add(head,'select','')
 const choices={markdown:'Markdown',html:'HTML',editor:'JavaScript',mermaid:'Mermaid',chart:'ECharts',math:'KaTeX',card:'JSON Schema',three:'Three.js',board:'SVG',physics:'Matter.js',game:'Canvas 游戏',map:'Leaflet'}
 for(const [v,label] of Object.entries(choices)){const item=add(sel,'option','',label);item.value=v}
 const area=add(quick,'textarea','draft')
 area.maxLength=1500000;area.placeholder='在这里预览自己的 Markdown 或代码。内容只在此窗口处理，不会发到对话。'
 head.append(node('span','grow'),button('填入示例',()=>{area.value=sel.value==='math'?'\\int_0^1 x^2\\,dx = \\frac{1}{3}':examples[sel.value].source}),button('预览内容',()=>{
  if(!area.value.trim()){area.focus();return}
  const language=sel.value==='editor'?'javascript':sel.value
  open({kind:sel.value,language,source:area.value})
 },'primary'))
}
