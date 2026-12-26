const fmt=v=>String(+v.toPrecision(5));
const schemes={centered:'中心差分',forward:'前向差分',backward:'后向差分',nonuniform:'非等距三点差分'};

export async function mount(ctx){
  ctx.root.innerHTML=await ctx.asset('panel.html');
  const css=document.createElement('link');
  css.rel='stylesheet';css.href=new URL('panel.css',import.meta.url);ctx.root.prepend(css);
  const el=id=>ctx.root.querySelector('[data-id="'+id+'"]');
  const put=(id,text)=>{el(id).textContent=text;};
  const defaults=ctx.item.observerDefaults,keys=Object.keys(defaults);
  let frame,info,controller,timer,probeKey;
  const point=()=>ctx.seeds().at(-1);
  function message(text,error=false){
    put('msg',text);el('msg').dataset.error=String(error);
  }
  function options(report=false){
    const result={};
    for(const key of keys){
      const e=el(key);
      if(e.value===''||!e.checkValidity()){
        if(report){e.closest('details')?.setAttribute('open','');e.reportValidity();}
        return null;
      }
      result[key]=e.type==='checkbox'?e.checked:Number(e.value);
    }
    return result;
  }
  function fill(data){
    for(const k of keys){
      const input=el(k),value=data[k]??defaults[k];
      if(input.type==='checkbox')input.checked=value===true;
      else{
        input.value=value;
        if(!input.value||!input.checkValidity())input.value=defaults[k];
      }
    }
  }
  function controls(){
    const busy=!!controller,steady=!frame||(frame.steady||frame.dimension===2),s=options();
    const active=ctx.activeObserver()===ctx.item.id;
    const applied=ctx.observerOptions();
    const same=active&&s&&keys.every(k=>applied[k]===s[k]);
    const population=s?(2*s.radius+1)**3:0;
    const count=s?Math.min(population,s.samples||Infinity):0;
    put('budget',s?count+' / '+population+' 点'+(count===population?' · 完整邻域':' · 蒙特卡洛'):'参数超出范围');
    el('active').dataset.selected=String(!!same);
    put('active',steady?'请选择非定常流场。':same?'活动场 · '+ctx.activeField().label:
      active?'当前活动场使用另一组 MLS 参数。':'应用后新增或选中这组向量场。');
    for(const id of ['probe','run','apply','relative'])el(id).disabled=steady||busy;
    for(const id of ['saveW','saveU'])el(id).disabled=busy||!info?.ready;
    el('cancel').hidden=!busy;
    put('probe',point()?'检查最近种子':'检查域中心');
    put('run',info?.error?'重试本帧':info?.ready?'核对本帧':'求解本帧');
    const badge=el('badge');badge.dataset.ready=String(!!info?.ready);
    badge.textContent=steady?'稳态场':info?.ready?'已缓存':info?.error?'失败':info?'按需计算':'—';
    put('info',info?.available?'#'+info.index+' · '+info.shape.join(' × ')+' · '+
        schemes[info.scheme]+' · '+(info.engine==='native'?'C++':'NumPy'):'');
    put('timing',info?.ready?'首次整帧计算 '+info.seconds+' s · 数组顺序 [Z,Y,X,3]':
      '箭头与局部 PV 按需计算。积分会补算整帧。'+(count>512?'大邻域整帧计算可能耗时较长。':''));
  }
  function clearProbe(){
    probeKey=null;el('result').hidden=true;
    put('point','检查最近种子对应的网格点，并与完整邻域求解比较。');
  }
  function inspect(data){
    el('result').hidden=false;
    put('point','网格点 '+data.point.map(fmt).join(', ')+' · IVD '+fmt(data.ivd));
    for(const [key,id] of [['spatial','nSpatial'],['effective','nEffective']]){
      el(key).max=data.count;el(key).value=data[key];el(key).title='有效点数 / '+data.count;
      put(id,data[key].toFixed(1));
    }
    put('support','有效候选 '+data.count+' · 权重 ≥ 0.5 的点 '+data.half+' · 加权均方根半径 '+fmt(data.rms));
    // Four 3-component contributions are the bare minimum for 12 unknowns.
    // Effective sample count is a warning indicator, not a matrix rank test.
    el('warning').hidden=data.effective>=4&&data.used>=4;
    put('warning',data.used<4?'实际样本少于 4 个，无法独立约束 12 个参数。请增加采样数。':
      '权重集中在不足 4 个等效点，解可能对正则项敏感。可降低 IVD 增益或权重衰减后复查。');
    el('values').replaceChildren();
    for(const [k,label] of [['v','v'],['u','u'],['relative','v−u'],['fullU','全量 u']]){
      const row=el('values').insertRow();row.insertCell().textContent=label;
      for(const v of data[k]){
        const c=row.insertCell();c.textContent=String(+v.toPrecision(4));c.title=String(v);
      }
    }
    put('difference','实际采样 '+data.used+' / '+data.count+' · |u − 全量 u| = '+fmt(data.delta));
    el('difference').title='物理 λw = '+fmt(data.weight)+'，IVD 增益 = '+fmt(data.gain);
  }
  function abort(){
    clearTimeout(timer);controller?.abort();controller=null;
  }
  async function job(action,source){
    abort();
    if(!frame||(frame.steady||frame.dimension===2))return;
    const s=options(true);if(!s)return;
    const ctrl=controller=new AbortController(),valid=()=>controller===ctrl&&ctx.alive();
    const probe=point(),key=JSON.stringify(probe);
    controls();message(action==='status'?'':action==='probe'?'正在计算 IVD 与局部权重…':'正在读取本帧…');
    try{
      const result=await ctx.call(action,{options:s,probe,source},ctrl.signal,text=>{if(valid())message(text);});
      if(!valid())return;
      message('');
      if(action==='probe'){
        if(key===JSON.stringify(point())){probeKey=key;inspect(result);}
        else message('种子已改变，请重新检查。');
      }else if(action==='export'){
        const a=document.createElement('a');
        a.href=URL.createObjectURL(result);
        a.download=frame.flow+'-'+info.index+'-mls-ivd-'+(source==='observer'?'u':'v-minus-u')+
          '-r'+s.radius+'-n'+s.samples+'-seed'+s.seed+'-w'+s.weight+'-g'+s.gain+'-t'+s.ridge+(s.normalize?'-norm':'')+'.npy';
        a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
        message('已导出 '+a.download);
      }else{
        info=result;if(info.error)message(info.error,true);
      }
    }catch(e){
      if(valid()){
        if(action==='run'||action==='retry')info={error:e.message};
        message(e.message,true);
      }
    }finally{if(valid()){controller=null;controls();}}
  }
  function reset(delay=0){
    abort();info=null;message('');clearProbe();controls();
    if(frame&&!(frame.steady||frame.dimension===2)&&options())timer=setTimeout(()=>job('status'),delay);
  }
  for(const k of keys)el(k).oninput=()=>reset(300);
  el('reset').onclick=()=>{fill(defaults);reset();};
  el('probe').onclick=()=>job('probe');
  el('run').onclick=()=>job(info?.error?'retry':'run');
  el('cancel').onclick=()=>{abort();controls();message('已停止等待，已开始的整帧任务会继续写入缓存。');};
  el('saveW').onclick=()=>job('export','relative');
  el('saveU').onclick=()=>job('export','observer');
  for(const id of ['apply','relative'])el(id).onclick=()=>{
    const s=options(true);if(!s)return;
    ctx.setObserver(s,id==='relative'?'relative':undefined);
    controls();ctx.notice('活动场 · '+ctx.activeField().label);
  };
  fill(ctx.observerOptions());
  return {
    frame(f){frame=f;reset();},
    seeds(){if(probeKey!==JSON.stringify(point()))clearProbe();controls();},
    observerChanged:controls,
    snapshot:()=>options()||defaults,
    restore(data){fill(data);reset();},
    dispose:abort
  };
}
