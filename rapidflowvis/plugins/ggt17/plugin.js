const names={v:'v',u:'u',relative:'v−u'};
const colors={v:'#3264b1',u:'#ae5817',relative:'#00786c'};
const method={centered:'中心差分',forward:'首帧前向差分',backward:'末帧后向差分',nonuniform:'非等距三点差分'};
const engines={native:'C++ · Eigen',numpy:'NumPy',frozen:'FMT 原版'};
const origin={archive:'数据包',legacy:'原缓存',cache:'派生缓存',missing:'待补算'};
const fmt=x=>Number(x.toPrecision(5)).toString();

export async function mount(ctx){
  ctx.root.innerHTML=await ctx.asset('panel.html');
  const css=document.createElement('link');
  css.rel='stylesheet';css.href=new URL('panel.css',import.meta.url);
  ctx.root.prepend(css);
  const el=id=>ctx.root.querySelector('[data-id="'+id+'"]');
  const put=(id,text)=>{el(id).textContent=text;};
  const notify=(text,error=false)=>{put('msg',text);el('msg').dataset.error=String(error);};
  const radius=()=>el('radius').valueAsNumber;
  let frame,info,data,controller,lastProbe='';
  let rows=[];
  el('radius').value=ctx.observerRadius();

  function inspect(){
    el('probe').replaceChildren();
    put('mode',ctx.seeds().length?'最近种子':'域中心');
    put('xyz',data?data.probe.point.map(fmt).join('  ·  '):'播种后使用最后一个种子的位置。');
    for(const [key,name] of Object.entries(names)){
      const row=el('probe').insertRow();
      const first=row.insertCell();
      first.textContent=name;first.style.color=colors[key];
      const v=data?.probe[key];
      for(const c of v?[...v,Math.hypot(...v)]:[null,null,null,null]){
        const cell=row.insertCell();
        cell.textContent=c===null?'—':Number(c.toPrecision(4)).toString();
        if(c!==null)cell.title=String(c);
      }
    }
  }
  function controls(){
    const busy=!!controller,steady=!frame||!!(frame.steady||frame.dimension===2);
    for(const id of ['run','radius','reset','batch','apply','relative','observer'])
      el(id).disabled=steady||busy;
    for(const id of ['saveW','saveU'])el(id).disabled=busy||!info?.ready;
    el('cancel').hidden=!busy;
    const selected=ctx.activeObserver()===ctx.item.id&&ctx.observerRadius()===radius();
    put('active',selected?'活动场 · '+ctx.activeField().label:'应用后新增或选中这组向量场');
    put('run',info?.error?'重试本帧':info?.ready?'核对本帧':'求解本帧');
    put('batchHelp',steady?'':'当前列表共 '+rows.length+' 帧，逐帧复用或补算。');
  }
  function describe(s){
    info=s;
    el('badge').dataset.ready=String(!!s?.ready);
    if(!s?.available){
      put('badge',(frame?.steady||frame?.dimension===2)?'稳态场':'检查中');
      put('meta',(frame?.steady||frame?.dimension===2)?'请切换到至少两个时刻的非定常流场。':'');
      put('info','');return;
    }
    put('badge',origin[s.origin]+(s.verified?' · 已校验':''));
    put('meta','原场 #'+s.index+' · t = '+fmt(s.time)+' · '+s.shape.join(' × '));
    const lines=[method[s.scheme]+' ['+s.inputs.join(', ')+']',engines[s.engine]];
    if(s.seconds!=null)lines.push('首次生成 '+s.seconds+' s');
    if(!s.sameGrid)lines.push('标注网格不同，使用原始分辨率');
    if(s.verified===false)lines.push('与标注包哈希不同，仅作派生场使用');
    put('info',lines.filter(Boolean).join(' · '));
    el('info').dataset.error=String(s.verified===false);
    if(s.error)notify(s.error,true);
  }
  function abort(){
    controller?.abort();controller=null;controls();
  }
  function probe(){return ctx.seeds().at(-1);}
  async function job(action,source){
    if(!frame||(frame.steady||frame.dimension===2))return;
    abort();
    const r=radius();
    if(!Number.isInteger(r)||r<1||r>32){notify('半径应为 1 到 32 的整数',true);return;}
    const ctrl=controller=new AbortController();
    const valid=()=>controller===ctrl&&ctx.alive();
    const request=(op,params={},prefix='')=>ctx.call(op,{observerRadius:r,...params},ctrl.signal,
      text=>{if(valid())notify(prefix+text);});
    controls();
    notify(action==='status'?'':action==='export'?'正在导出整帧…':'正在读取速度快照…');
    try{
      if(action==='export'){
        const blob=await request('export',{source});
        if(!valid())return;
        const link=document.createElement('a');
        link.href=URL.createObjectURL(blob);
        link.download=frame.flow+'-'+info.index+'-'+(source==='relative'?'v-minus-u':'u')+'-r'+r+'.npy';
        link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
        notify('已导出 '+link.download);
      }else if(action==='batch'){
        let done=0;
        for(const row of rows){
          const prefix=(done+1)+' / '+rows.length+'  ·  ';
          notify(prefix+row.key);
          const s=await request('prepare',{target:row.key},prefix);
          if(!valid())return;
          if(row.key===frame.key)describe(s);
          done++;
        }
        notify('本流场列表 '+done+' 帧均可用');
      }else if(action==='status'){
        const s=await request('status');
        if(valid())describe(s);
      }else{
        const point=probe();
        const s=await request(action,{probe:point});
        if(!valid())return;
        lastProbe=JSON.stringify(point);
        data=s;describe(s);inspect();notify('');
      }
    }catch(e){
      if(valid()){
        if(action!=='export'&&action!=='batch'){
          describe(null);put('badge','读取失败');info={error:e.message};
        }
        notify(e.message,true);
      }
    }finally{
      if(valid()){
        controller=null;controls();
        if(data&&lastProbe!==JSON.stringify(probe())&&info?.ready)job('run');
      }
    }
  }
  function reset(){
    abort();data=null;describe(null);inspect();notify('');controls();job('status');
  }
  el('reset').onclick=()=>{el('radius').value=11;reset();};
  el('radius').onchange=reset;
  el('run').onclick=()=>job(info?.error?'retry':'run');
  el('batch').onclick=()=>job('batch');
  el('cancel').onclick=()=>{abort();notify('已停止等待，已开始的单帧计算会写完缓存。');};
  el('apply').onclick=()=>{
    if(!el('radius').reportValidity())return;
    ctx.setObserverRadius(radius());controls();
    notify('已更新活动场，固定的图层保留原选择。');
  };
  for(const key of ['relative','observer']){
    el(key).onclick=()=>{
      if(!el('radius').reportValidity())return;
      ctx.useVelocity(key,radius());controls();
      ctx.notice('GGT17 半径 '+radius()+' · 已切换至 '+(key==='relative'?'v−u':'u'));
    };
  }
  el('saveW').onclick=()=>job('export','relative');
  el('saveU').onclick=()=>job('export','observer');
  return {
    frame(f){
      if(frame===f)return;
      frame=f;rows=ctx.frames().filter(r=>r.flow===frame.flow&&!r.steady);
      reset();
    },
    seeds(){if(data&&!controller&&lastProbe!==JSON.stringify(probe()))job('run');},
    observerChanged:controls,
    snapshot:()=>({radius:el('radius').value}),
    restore(s){
      el('radius').value=s.radius??ctx.observerRadius();
      if(!el('radius').value||!el('radius').checkValidity())el('radius').value=ctx.observerRadius();
      reset();
    },
    dispose(){controller?.abort();controller=null;}
  };
}
