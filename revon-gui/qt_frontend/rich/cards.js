import {node,add,button,object,range,opt,copy,safeText,toast,send} from './kit.js'
import {Validator} from './vendor/schema.mjs'
export function render(ctx){
 const config=object(ctx.source),schema=config.schema||config
 const list=Object.entries(schema.properties||{})
 if(!list.length||list.length>60)throw Error('请提供 1 至 60 个 properties 字段。')
 if(JSON.stringify(schema).length>60000||JSON.stringify(schema).match(/"\$(?:ref|dynamicRef|recursiveRef)"|"pattern(?:Properties)?"/))throw Error('此表单只接受自包含的普通字段。')
 const validator=new Validator(schema,'7',false)
 const form=add(ctx.box,'form','form'),getters=[]
 add(form,'h3','',safeText(schema.title||config.title||'填写表单'))
 if(schema.description)add(form,'p','muted',safeText(schema.description,600))
 for(const [k,s] of list){
  if(!s||typeof s!=='object')continue
  const field=add(form,'label','field'),caption=add(field,'span','',safeText(s.title||k)+((schema.required||[]).includes(k)?' *':''))
  const type=s.type||'string',widget=s['ui:widget']||s.widget||config.ui?.[k]?.widget
  let input,read
  if(s.enum){
    input=add(field,'select','');opt(input,s.enum.map((item,i)=>[i,safeText(item)]),Math.max(0,s.enum.indexOf(s.default)));read=()=>s.enum[input.selectedIndex]
  }else if(type==='boolean'){
    input=add(field,'input','');input.type='checkbox';input.checked=!!s.default;input.defaultChecked=input.checked;read=()=>input.checked
  }else if(['number','integer'].includes(type)&&(widget==='slider'||(s.maximum!=null&&s.minimum!=null))){
    const output=add(caption,'output','',s.default??s.minimum??0)
    input=range(s.minimum??0,s.maximum??100,s.multipleOf||(type==='integer'?1:.1),s.default??s.minimum??0,v=>output.textContent=v,s.title||k)
    input.defaultValue=input.value;field.append(input);read=()=>input.valueAsNumber
  }else{
    input=add(field,widget==='textarea'?'textarea':'input','')
    const num=type==='integer'||type==='number'
    if(num){input.type='number';input.step=s.multipleOf||(type==='integer'?1:'any');if(s.minimum!=null)input.min=s.minimum;if(s.maximum!=null)input.max=s.maximum}
    input.value=input.defaultValue=s.default??'';input.placeholder=s.description||''
    read=()=>num?(input.value===''?undefined:input.valueAsNumber):input.value||undefined
  }
  input.dataset.key=k;getters.push([k,read,input])
 }
 const actions=add(form,'div','row'),result=add(form,'pre','result')
 result.hidden=true
 const values=()=>Object.fromEntries(getters.map(([key,fn])=>[key,fn()]).filter(([,v])=>v!==undefined))
 function submit(){
  const data=values(),check=validator.validate(data)
  result.hidden=false
  result.classList.toggle('invalid',!check.valid)
  result.textContent=check.valid?JSON.stringify(data,null,2):check.errors.slice(0,6).map(e=>e.instanceLocation+' '+e.error).join('\n')
  if(!check.valid)toast('请检查必填项和取值范围。')
 }
 actions.append(button(safeText(config.submitLabel||'生成结果',16),submit,'primary'),
 button('重置',()=>{form.reset();for(const [,,n] of getters)n.dispatchEvent(new Event('input'));result.hidden=true}),
 button('复制 JSON',()=>copy(JSON.stringify(values(),null,2))),
 button('加入回复',e=>{if(!e.isTrusted)return;submit();if(!result.classList.contains('invalid') && result.textContent.length<=12000)send('composeCard',result.textContent)}))
 form.onsubmit=e=>{e.preventDefault();submit()}
}
