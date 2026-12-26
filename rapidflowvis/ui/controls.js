'use strict';
// Shared declarative controls and physical-section query protocol.
function mountControls(ctx){
  const {item,root}=ctx,inputs=new Map();
  const form=node('form','solver tool-content'),fields=node('div','solver-grid');
  const summary=node('div','ft-hint'),stats=node('dl','results'),msg=node('div','ft-hint');
  const run=node('button','primary run','运行计算'),clear=node('button','','清除'),save=node('button','','导出结果');
  const actions=node('div','ft-row'),focus=node('button','','聚焦');
  focus.type='button';focus.disabled=true;
  save.type=clear.type='button';actions.append(run,focus,save,clear);
  const section=item.controls.some(s=>s.kind==='sections');
  const check=(name,label,value)=>({kind:'check',name,label,value});
  const number=(name,label,value,min,max,step)=>({kind:'number',name,label,value,min,max,step});
  const select=(name,label,options)=>({kind:'select',name,label,options});
  const xyz=[...('XYZ')];
  const shared=[
    select('source','向量场',{}),
    select('anchor','查询中心',{auto:'自动选取',seed:'最近种子',core:'核线中点',center:'物理域中心',manual:'手动坐标'}),
    ...xyz.map(x=>number(x,x,0,null,null,'any')),
    select('axis','截面法向',{auto:'核线切向 / Z',x:'X',y:'Y',z:'Z'}),
    number('radius','搜索半径 (h)',4,.25,6,'any'),number('count','截面数',9,1,31,1),
    number('step','截面间距 (h)',1,.1,2,'any')
  ];
  let result=null,controller=null,frame=null;
  function field(spec){
    const {kind,name,label,options}=spec;
    if(!/^[a-zA-Z][\w-]*$/.test(name)||inputs.has(name))throw Error('无效或重复的控件名 '+name);
    const wrap=node('label',kind==='check'?'toggle':'control','');
    const input=node(kind==='select'?'select':'input');input.name=name;
    if(kind==='select')for(const [v,text] of Object.entries(options))input.add(new Option(text,v));
    else if(kind==='check')input.type='checkbox';
    else if(kind==='number'){
      input.type='number';input.required=true;
      for(const k of ['min','max','step'])if(spec[k]!=null)input[k]=spec[k];
    }else if(kind==='color')input.type='color';
    else throw Error('未注册的控件 '+kind);
    input.setAttribute('aria-label',label);
    inputs.set(name,input);
    if(kind==='check')wrap.append(input,label);else wrap.append(label,input);
    fields.append(wrap);
    assign(input,item.defaults?.[name]??spec.value);
  }
  function assign(input,value){
    if(value==null)return;
    if(input.type==='checkbox')input.checked=value===true;
    else if(!input.options||[...input.options].some(o=>o.value===value&&!o.disabled))input.value=value;
  }
  function params(){
    return Object.fromEntries([...inputs].map(([key,i])=>[key,i.type==='checkbox'?i.checked:i.type==='number'?i.valueAsNumber:i.value]));
  }
  for(const spec of item.controls){
    if(spec.kind==='sections')shared.forEach(field);else field(spec);
  }
  if(section)vectorFields.bind(inputs.get('source'),item.id);
  const color=node('input'),visible=node('input'),display=node('label','toggle');
  color.type='color';color.value=item.color||'#08786f';color.title='结果颜色';
  visible.type='checkbox';visible.checked=true;
  display.append(visible,'显示结果',color);
  form.append(node('p','solver-intro',item.description),fields,summary,display,actions,msg,stats);
  root.append(form);
  function query(p){
    if(!frame)throw Error('请先选择流场帧。');
    const seeds=ctx.seeds(),index=Math.max(0,state.core);
    const line=frame.corelines?.[index],middle=Math.floor((line?.length||0)/2);
    const kind=p.anchor==='auto'?(seeds.length?'seed':line?'core':'center'):p.anchor;
    const points={seed:seeds.at(-1),core:line?.[middle],center:frame.bounds_xyz.map(b=>(b[0]+b[1])/2),
      manual:xyz.map(x=>p[x])};
    const point=points[kind];
    if(!point)throw Error(kind==='seed'?'请先在视图中播种。':'请先加载核线标注插件并选择一条核线。');
    let normal={x:[1,0,0],y:[0,1,0],z:[0,0,1]}[p.axis]||[0,0,1];
    if(p.axis==='auto'&&kind==='core'&&line.length>=2)
      normal=line[Math.min(middle+1,line.length-1)].map((v,k)=>v-line[Math.max(0,middle-1)][k]);
    const label={seed:'种子 #'+seeds.length,core:'核线 #'+frame.ui_core_ids[index],center:'域中心',manual:'指定位置'}[kind];
    summary.textContent=label+'  ·  '+point.map(v=>Number(v.toPrecision(5))).join('，');
    return {point,normal};
  }
  function update(){
    if(!section||!frame||controller)return;
    const p=params();
    for(const k of xyz){
      const i=inputs.get(k);i.disabled=i.parentNode.hidden=p.anchor!=='manual';
    }
    if(result){summary.textContent='已计算位置 · '+result.query.point.map(v=>Number(v.toPrecision(5))).join('，');return;}
    try{query(p);}catch(e){summary.textContent=e.message;}
  }
  function legend(){
    const n=result?.points?.filter(Boolean).length||result?.segments?.length;
    ctx.legend(n&&visible.checked?(item.short||item.title)+' · '+n:'',color.value);
  }
  function done(){
    run.textContent='运行计算';controller=null;
    save.disabled=clear.disabled=!result;
    focus.disabled=!result?.points?.some(Boolean)&&!result?.segments?.length;legend();
    for(const control of inputs.values())control.disabled=false;
    update();
  }
  function reset(){
    controller?.abort();result=null;msg.textContent='';stats.replaceChildren();done();ctx.render();
  }
  form.onsubmit=async e=>{
    e.preventDefault();
    if(controller){reset();return;}
    const ctrl=controller=new AbortController();
    result=null;stats.replaceChildren();focus.disabled=save.disabled=clear.disabled=true;legend();
    msg.dataset.error='false';msg.textContent='正在计算…';run.textContent='取消';
    ctx.render();
    try{
      const p=params(),body={params:p,...(section?query(p):{})};
      if(section){
        const f=vectorFields.selected(inputs.get('source'));
        p.source=f.source;
        Object.assign(body,f.query,{fieldId:f.id,fieldLabel:f.label});
      }
      for(const control of inputs.values())control.disabled=true;
      const value=await ctx.call('run',body,ctrl.signal,text=>msg.textContent=text);
      if(controller!==ctrl)return;
      result={id:item.id,key:frame.key,query:body,...value};
      for(const [key,val] of Object.entries(value.stats||{})){
        const number=typeof val==='number'?Number(val.toPrecision(6)):val;
        stats.append(node('dt','',key),node('dd','',String(number)));
      }
      visible.checked=true;msg.textContent=value.message||'计算完成 · 仅在视图中叠加';
      ctx.render();
    }catch(err){
      if(controller===ctrl){msg.dataset.error='true';msg.textContent=err.message;}
    }finally{if(controller===ctrl)done();}
  };
  fields.onchange=()=>{if(controller||result)reset();else update();};
  visible.onchange=color.oninput=()=>{legend();ctx.render();};clear.onclick=reset;
  focus.onclick=()=>{
    visible.checked=true;legend();
    ctx.focus([...(result.points||[]).filter(Boolean),...(result.segments||[]).flat()],result.h);
  };
  save.onclick=()=>download(item.id+'-'+frame.key.replace(':','-'),result);
  function onFrame(f){
    frame=f;
    if(section){
      xyz.forEach((k,i)=>{const [a,b]=f.bounds_xyz[i];inputs.get(k).value=item.defaults?.[k]??(a+b)/2;});
    }
    reset();
  }
  function draw(traces){
    if(!visible.checked||!result||frame!==state.frame)return;
    const points=result.points?.filter(Boolean)||[],segments=result.segments;
    if(points.length)traces.push({...markerTrace(points,color.value,8,item.short),uid:item.id+'-hits'});
    if(segments?.length)traces.push({...lineTrace(segments,color.value,4,item.short+' 线段'),uid:item.id+'-segments'});
  }
  function restore(s){
    for(const [k,i] of inputs)if(!section||k!=='source')assign(i,s.params?.[k]);
    if(s.color)color.value=s.color;visible.checked=s.visible!==false;update();
  }
  return {frame:onFrame,seeds:update,update,draw,dispose:()=>controller?.abort(),restore,
    snapshot:()=>({params:params(),color:color.value,visible:visible.checked})};
}
