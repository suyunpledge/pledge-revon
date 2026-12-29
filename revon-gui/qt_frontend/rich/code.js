import {node,add,button,asset,keep,state,copy,download,sandbox,mount,objectURL,toast,safeText,runtime} from './kit.js'
let editorLib
async function monaco(){
 if(!editorLib)editorLib=(async()=>{
  await asset('vendor/monaco.css')
  const workers=new Map()
  globalThis.MonacoEnvironment={async getWorker(_,lang){
    const file=['javascript','typescript'].includes(lang)?'ts':lang==='json'?'json':'editor'
    if(!workers.has(file))workers.set(file,fetch('vendor/'+file+'.worker.js').then(r=>r.blob()).then(b=>URL.createObjectURL(b)))
    return new Worker(await workers.get(file))
  }}
  const {api}=await import('./vendor/monaco.mjs')
  api.languages.json.jsonDefaults.setDiagnosticsOptions({validate:true,enableSchemaRequest:false})
  return api
 })().catch(err=>{editorLib=null;throw err})
 return editorLib
}
function trace(source){
 const ast=acorn.parse(source,{ecmaVersion:'latest',locations:true})
 const names=[],body=[]
 for(const stmt of ast.body){
   if(stmt.type==='VariableDeclaration')for(const d of stmt.declarations)if(d.id.type==='Identifier')names.push(d.id.name)
   body.push(source.slice(stmt.start,stmt.end)+'\n;await __revonStep('+stmt.loc.start.line+',{'+names.slice(-16).join(',')+'});')
 }
 return '(async()=>{const __revonStep=(line,vars)=>new Promise(done=>{console.debug("▶ "+line,vars);function go(e){if(e.source===parent&&e.data==="continue-step"){window.removeEventListener("message",go);done()}}window.addEventListener("message",go)});\n'+body.join('\n')+'\nconsole.info("调试完成")})().catch(e=>console.error(e.message));'
}
export async function render(ctx){
 const {controls,box}=ctx
 const html=ctx.kind==='html'||ctx.language==='html'
 const lang=html?'html':['monaco','editor','code','','js',undefined].includes(ctx.language)?'javascript':ctx.language
 const runnable=html||['javascript','css'].includes(lang)
 const inlineScript=lang==='javascript' && runtime.card==='artifact'
 const key=ctx.key+'-code'
 const initial=typeof state[key]==='string'?state[key]:ctx.source
 const row=ctx.toolbar(),zone=add(box,'div','workarea')
 const edit=add(zone,'div','editor'),output=add(zone,'div','runner')
 const info=add(box,'div','codeinfo')
 const log=add(box,'pre','logs nested')
 log.hidden=true;output.hidden=true
 let editor,api,frame,markers,loading,plain,debugging=false,runId=0,failed=false
 function text(){return editor?editor.getValue():plain?plain.value:initial}
 function mode(which){
   edit.hidden=which==='view';output.hidden=which==='code'
   zone.classList.toggle('split',which==='split')
   if(editor)requestAnimationFrame(()=>editor?.layout())
 }
 function consoleLine(type,line){
   if(type==='loaded'){if(html&&!failed)info.textContent='运行中 · 隔离页面';return}
   if(type==='error')failed=true
   log.hidden=false
   const s=add(log,'span',type,line+'\n')
   while(log.childNodes.length>100)log.firstChild.remove()
   log.scrollTop=log.scrollHeight
   if(type==='debug'&&line.startsWith('▶ ')){
      const lineNumber=Number(line.split(' ')[1])
      if(Number.isInteger(lineNumber)&&lineNumber>0&&editor&&lineNumber<=editor.getModel().getLineCount()){
       editor.revealLineInCenterIfOutsideViewport(lineNumber)
       markers.set([{range:new api.Range(lineNumber,1,lineNumber,1),options:{isWholeLine:true,className:'debug-line'}}])
       info.textContent='暂停在第 '+lineNumber+' 行 · 查看变量后点击「下一步」'
       stepBtn.disabled=false
      }
   }
   if(type==='error'||line==='调试完成'){stepBtn.disabled=true;markers?.clear();info.textContent=type==='error'?'运行错误':'执行结束'}
 }
 function stop(){
   runId++
   output.replaceChildren();frame=null;debugging=false;stepBtn.disabled=true;markers?.clear()
   mode('code');info.textContent='已停止 · 仅在本地编辑'
 }
 async function activate(){
   if(editor||plain)return editor||plain
   if(loading)return loading
   edit.hidden=false
   loading=monaco().then(lib=>{
     if(!edit.isConnected)return
     api=lib
     editor=lib.editor.create(edit,{value:initial,language:lang,theme:'vs-dark',fontSize:14,lineHeight:22,
       automaticLayout:true,minimap:{enabled:false},wordWrap:'on',tabSize:2,links:false,contextmenu:false,
       scrollBeyondLastLine:false,padding:{top:12,bottom:12},fontFamily:'Consolas, Microsoft YaHei UI, monospace',
       glyphMargin:false,renderLineHighlight:'line',fixedOverflowWidgets:true,accessibilitySupport:'auto'})
     markers=editor.createDecorationsCollection([])
     edit.instance=editor
     editor.onDidChangeModelContent(()=>{if(edit.isConnected)keep(key,editor.getValue())})
     editor.addCommand(lib.KeyMod.CtrlCmd|lib.KeyCode.Enter,()=>{if(runnable)run(false)})
     editor.addCommand(lib.KeyMod.CtrlCmd|lib.KeyCode.KeyS,save)
     mount(edit,()=>{const model=editor?.getModel();editor?.dispose();model?.dispose();editor=null})
     return editor
   }).catch(()=>{
     if(!edit.isConnected)return
     const previous=text()
     const model=editor?.getModel()
     editor?.dispose();model?.dispose();editor=null;api=null;markers=null
     edit.replaceChildren()
     plain=add(edit,'textarea','plain-code')
     plain.setAttribute('aria-label','简易代码编辑器')
     plain.value=previous;plain.spellcheck=false
     plain.oninput=()=>{if(edit.isConnected)keep(key,plain.value)}
     plain.onkeydown=e=>{
       if(!e.ctrlKey && !e.metaKey)return
       if(e.key==='Enter'&&runnable){e.preventDefault();run(false).catch(err=>consoleLine('error',err.message))}
       if(e.key==='s'){e.preventDefault();save()}
     }
     info.textContent='高级编辑器暂时不可用，已切换为文本编辑。'
     return plain
   })
   return loading
 }
 function save(){
   const ext=({javascript:'js',typescript:'ts',python:'py',markdown:'md'})[lang]||lang
   download('代码.'+ext,text())
 }
 async function run(debug){
   const id=++runId
   failed=false
   log.replaceChildren();log.hidden=true;output.replaceChildren();markers?.clear()
   let source=text()
   if(debug||(!html&&!inlineScript))await activate()
   if(!box.isConnected || id!==runId)return
   if(lang==='javascript'){
     await asset('vendor/acorn.js')
     if(!box.isConnected || id!==runId)return
     const model=editor?.getModel()
     if(model)api.editor.setModelMarkers(model,'revon',[])
     try{ if(debug)source=trace(source);else acorn.parse(source,{ecmaVersion:'latest',locations:true}) }
     catch(e){
       const line=e.loc?.line||1,col=(e.loc?.column||0)+1
       if(model)api.editor.setModelMarkers(model,'revon',[{startLineNumber:line,endLineNumber:line,startColumn:col,endColumn:col+1,severity:api.MarkerSeverity.Error,message:e.message}])
       editor?.revealLineInCenter(line)
       if(!editor&&!plain)showStart()
       consoleLine('error',e.message+' · 第 '+line+' 行');return
     }
   }
   debugging=debug
   const payload=html?{html:source}:lang==='css'?{html:'<style>'+source+'</style><main><h1>CSS 预览</h1><p>段落样式与文字效果</p><button>示例按钮</button></main>'}:{js:source}
   mode(!editor&&!plain?'view':'split')
   output.classList.toggle('console-only',lang==='javascript'&&!/canvas|document|window\.|image|WebGL/i.test(source))
   if(output.classList.contains('console-only'))zone.classList.remove('split')
   info.textContent='运行中 · 本地隔离环境'
   frame=sandbox(output,payload,(type,line)=>{if(id===runId)consoleLine(type,line)})
   stepBtn.disabled=true
 }
 const stepBtn=button('下一步',()=>{if(debugging&&frame){stepBtn.disabled=true;frame.contentWindow.postMessage('continue-step','*')}})
 stepBtn.disabled=true
 if(runnable)row.append(button(html?'运行网页':'运行',()=>run(false),'primary'))
 if(lang==='javascript')row.append(button('逐句调试',()=>run(true)),stepBtn)
 if(inlineScript)row.append(button('编辑',async()=>{mode('code');await activate()}))
 if(html)row.append(button('编辑',async()=>{mode('code');await activate()}),button('只看页面',()=>{if(frame)mode('view');else run(false)}))
 if(runnable)row.append(button('停止',async()=>{
   stop()
   if((html||inlineScript) && runtime.card && !runtime.stage){
     log.hidden=true;showStart()
   }else await activate()
 },'stop-page'))
 row.append(button('复制代码',()=>copy(text())),button('另存为',save))
 function showStart(){
  mode('view')
  const prompt=add(output,'div','splash')
  add(prompt,'strong','',inlineScript?'JavaScript · 交互应用':'HTML · 交互页面')
  add(prompt,'p','','仅在隔离环境中运行，不访问本机文件或网络。')
  if(inlineScript)prompt.append(button('编辑',async()=>{mode('code');await activate()}))
  prompt.append(button(inlineScript?'运行':'运行页面',()=>run(false),'primary'))
  info.textContent='未运行 · 可先查看源码'
 }
 if(html||inlineScript){showStart()}else{
  mode('code');info.textContent=lang==='javascript'?'Ctrl + Enter 运行 · 逐句调试在顶层语句后暂停':'Monaco · 编辑副本，不改动原文件'
  await activate()
 }
}
