'use strict';
// Manifest descriptors are data. Only modules declared by a trusted local package run here.
const extensions=(()=>{
  const catalog=new Map(),running=new Map();
  const labels=()=>[...running.values()].find(p=>p.api?.labels)?.api.labels;
  const alive=p=>running.get(p.item.id)===p;
  const observerId=()=>vectorFields.active().group?.method;
  const optionsFor=id=>vectorFields.preferred(id)?.options||catalog.get(id)?.observerDefaults||{};
  function activeFieldChanged(){
    running.forEach(p=>{
      invoke(p,'observerChanged',vectorFields.active().group?.options.radius);
      invoke(p,'activeFieldChanged',structuredClone(vectorFields.active()));
    });
  }
  async function openSettings(id,options){
    const settings={...options};
    if(running.has(id)){
      docks.show(id);
      invoke(running.get(id),'restore',settings);
    }else await open(id,'float',settings);
  }
  async function observerReady(key,observer,signal){
    const result=await fetch('/api/plugins/'+observer.id+'/status',{
      method:'POST',signal,headers:{'X-Task6-Editor-Token':state.manifest.editor_token,'Content-Type':'application/json'},
      body:JSON.stringify({key,options:observer.options,
        observerRadius:catalog.get(observer.id)?.legacyRadius?observer.options:undefined})
    });
    const info=await result.json();
    if(!result.ok)throw Error(info.error||'无法检查参考系缓存');
    return info.ready;
  }
  function context(p){
    const {item,root,ctrl}=p;
    const ctxShow=()=>docks.show(item.id);
    const prefix='/plugins/'+item.package+'/';
    async function call(action,body={},signal=ctrl.signal,pending=notice){
      const frame=state.frame;
      const {observer,observerRadius}=body.source||item.provides==='observer'?body:vectorFields.active().query;
      const payload=JSON.stringify({observer,observerRadius,...body,key:state.key});
      const url='/api/plugins/'+(item.provider||item.id)+'/'+encodeURIComponent(action);
      for(;;){
        if(!alive(p)||signal.aborted)throw new DOMException('已取消','AbortError');
        const res=await fetch(url,{method:'POST',signal,headers:{'Content-Type':'application/json',
          'X-Task6-Editor-Token':state.manifest.editor_token},body:payload});
        if(res.ok&&res.headers.get('Content-Type')==='application/x-npy')return res.blob();
        const result=await res.json();
        if(!res.ok)throw Error(result.error||res.statusText);
        if(res.status!==202){
          if(item.provides==='observer'&&frame===state.frame&&alive(p)&&!signal.aborted)
            vectorFields.record(item.id,action,result,body.target||frame.key);
          return result;
        }
        pending(result.pending);await new Promise(resolve=>setTimeout(resolve,1800));
      }
    }
    return {root,item,call,signal:ctrl.signal,alive:()=>alive(p),show:ctxShow,
      field:()=>state.frame,seeds:()=>flowLab.getSeeds(),render:()=>renderMain().catch(report),
      lineTrace,markerTrace,notice,download,
      activeField:()=>structuredClone(vectorFields.active()),
      vectorFields:()=>structuredClone(vectorFields.entries()),
      activateField:id=>vectorFields.activate(id),
      observerRadius:()=>optionsFor(item.legacyRadius?item.id:state.manifest.defaultObserver).radius||11,
      frames:()=>state.manifest.frames,
      activeObserver:observerId,
      observerOptions:()=>({...optionsFor(item.id)}),
      registerObserver:options=>vectorFields.register(item.id,options),
      setObserverRadius:radius=>vectorFields.register(item.id,radius,{apply:true}),
      useVelocity:(source,radius)=>vectorFields.register(item.id,radius,{source,apply:true,integrate:true}),
      setObserver:(options,source)=>vectorFields.register(item.id,options,{source,apply:true,integrate:!!source}),
      legend(text,colour){
        if(!p.legend){
          p.legend=node('button','layer-link');
          p.legend.onclick=ctxShow;$('legend').append(p.legend);
        }
        p.legend.hidden=!text;
        const dot=node('i','ft-dot');dot.style.background=colour;
        p.legend.replaceChildren(dot,text||'');
      },
      focus(points,h){
        if(!points.length||!state.frame)return;
        const pad=Math.max(3*(h||state.frame.h),1.e-8);
        state.focusBounds=fitBounds([points],.28).map(([a,b],i)=>{
          const [lo,hi]=state.frame.bounds_xyz[i],c=(a+b)/2;
          return [Math.max(lo,Math.min(c-pad,a)),Math.min(hi,Math.max(c+pad,b))];
        });
        state.revision++;renderMain().catch(report);
      },
      async asset(name){
        const r=await fetch(prefix+encodeURIComponent(name),{signal:ctrl.signal});
        if(!r.ok)throw Error('插件资源缺失 '+name);
        return r.text();
      }
    };
  }
  function refresh(){
    $('pluginCount').textContent='已加载 '+running.size+' 个插件';
    if(state.frame)renderFrameList();
    running.forEach(p=>invoke(p,'update'));
    planes.syncPlane();flowLab.controls();renderMain().catch(report);
    if($('catalog').open)list();
  }
  function unload(id){
    if(state.editBusy){notice('草稿保存中，请稍后关闭窗口');return;}
    const p=running.get(id);if(!p)return;
    running.delete(id);p.ctrl.abort();p.legend?.remove();
    try{p.api?.dispose?.();}
    finally{docks.remove(id,true);refresh();notice('已卸载 '+p.item.title);}
  }
  async function open(id,side='float',settings){
    if(running.has(id)){docks.show(id);return;}
    const item=catalog.get(id);
    if(!item||item.unavailable)throw Error(item?.unavailable||'插件未注册 '+id);
    const root=node('div','plugin-body');
    const p={item,root,ctrl:new AbortController()};
    const ctx=context(p);
    docks.add({id,title:item.title,short:item.short,content:root,close:()=>unload(id)});
    running.set(id,p);docks.move(id,side);
    root.textContent='正在加载…';
    try{
      const factory=item.module?(await import('/plugins/'+item.package+'/'+item.module)).mount:mountControls;
      if(!alive(p))return;
      root.replaceChildren();
      p.api=await factory(ctx);
      if(!alive(p))return;
      if(state.frame)await p.api?.frame?.(state.frame);
      if(!alive(p))return;
      if(settings)p.api?.restore?.(settings);
      refresh();notice('已加载 '+item.title);
    }catch(e){
      if(!alive(p))return;
      unload(id);throw e;
    }
  }
  function list(){
    const root=$('inventory'),filter=$('filter').value.toLowerCase().trim();
    root.replaceChildren();
    for(const d of catalog.values()){
      if(![d.title,d.short,d.group,d.id,d.description].join(' ').toLowerCase().includes(filter))continue;
      const row=node('article'),copy=node('div'),badge=node('span','category',d.group||'扩展');
      badge.style.color=d.color;
      copy.append(node('strong','',d.title),node('p','',d.unavailable||d.description));
      const active=running.has(d.id),button=node('button',active?'':'primary',active?'显示':'导入');
      button.dataset.import=d.id;button.disabled=!!d.unavailable;
      button.onclick=async()=>{
        $('catalog').close();
        try{await open(d.id);}catch(e){report(e);}
      };
      row.append(badge,copy,button);
      if(active){
        const del=node('button','dismiss','×');del.title='卸载 '+d.title;
        del.onclick=()=>unload(d.id);row.append(del);
      }
      root.append(row);
    }
    if(!root.children.length)root.textContent='没有匹配的插件。';
  }
  function registerPreset(spec){
    const provider=catalog.get(spec.provider);
    if(spec.api!==1||!provider||provider.module||provider.provider||provider.unavailable||
       !/^[a-z][a-z0-9-]{0,47}$/.test(spec.id)||['flow','sources'].includes(spec.id)||
       typeof spec.title!=='string'||!spec.title.trim()||spec.title.length>70||
       !spec.defaults||typeof spec.defaults!=='object')throw Error('无效的插件预设或求解器未安装');
    if(catalog.has(spec.id)&&!catalog.get(spec.id).provider)throw Error('插件 ID 重复');
    const preset={api:1,provider:provider.id,id:spec.id,title:spec.title,defaults:spec.defaults};
    catalog.set(spec.id,{...provider,...preset,preset,short:spec.title,group:'预设',description:'基于 '+provider.title});
    return spec.id;
  }
  async function importFile(file){
    if(!file||file.size>256*1024)throw Error('请选择小于 256 KB 的 JSON 插件清单');
    const spec=JSON.parse((await file.text()).replace(/^\uFEFF/,''));
    if(spec.api!==1)throw Error('需要 API 版本 1');
    if(spec.provider)return open(registerPreset(spec));
    const ids=spec.variants?.map(v=>v.id)||[spec.id];
    if(!ids.length||!ids.every(id=>catalog.get(id)?.package===spec.id))
      throw Error('未安装该插件包。请将可信包放入 plugin_dirs 并重启服务。');
    for(const id of ids)await open(id);
  }
  function showCatalog(){
    $('filter').value='';
    $('pluginMessage').textContent=state.manifest.errors.join(' · ')||
      '支持已安装插件的 plugin.json 和基于现有求解器的参数预设。';
    list();$('catalog').showModal();$('filter').focus();
  }
  function init(){
    for(const item of state.manifest.plugins)catalog.set(item.id,item);
    vectorFields.init();
    $('manageFields').onclick=vectorFields.show;
    $('importPlugin').onclick=$('pluginCount').onclick=showCatalog;
    $('closeCatalog').onclick=()=>$('catalog').close();
    $('filter').oninput=list;
    $('loadPlugin').onclick=()=>$('pluginFile').click();
    $('pluginFile').onchange=async e=>{
      try{await importFile(e.target.files[0]);$('catalog').close();}
      catch(err){$('pluginMessage').textContent=err.message;}
      finally{e.target.value='';}
    };
    refresh();
  }
  function invoke(p,name,arg){
    try{return p.api?.[name]?.(arg);}catch(e){if(alive(p))notice(p.item.title+' · '+e.message);}
  }
  async function onFrame(f){
    await Promise.all([...running.values()].map(async p=>{
      try{await p.api?.frame?.(f);}
      catch(e){if(alive(p)&&state.frame===f)status(p.item.title+' · '+e.message,'error');}
    }));
  }
  const snapshot=()=>[...running.values()].map(p=>({id:p.item.id,preset:p.item.preset,settings:p.api?.snapshot?.()}));
  async function restore(items,defaults=false){
    for(const id of [...running.keys()])unload(id);
    const errors=[];
    for(const {id,preset,settings} of items){
      try{
        if(preset)registerPreset(preset);
        await open(id,defaults?'right':'float',settings);
      }catch(e){errors.push(e.message);}
    }
    if(defaults)docks.show('flow');
    return errors;
  }
  const update=()=>running.forEach(p=>invoke(p,'update'));
  return {update,init,observerReady,activeFieldChanged,openSettings,open,unload,showCatalog,snapshot,restore,onFrame,get labels(){return labels();},
    onSeeds:list=>running.forEach(p=>invoke(p,'seeds',list)),
    draw:traces=>running.forEach(p=>invoke(p,'draw',traces))};
})();
