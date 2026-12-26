'use strict';
// Keep selections local to a workspace. Every request carries a complete,
// immutable source description so other tabs and in-flight jobs are isolated.
const vectorFields=(()=>{
  const flows=new Map();
  let methods=[],frame=null,list=new VectorFieldList([]),editing=null;
  const names={radius:'邻域半径',samples:'采样上限',weight:'权重衰减',gain:'IVD 增益',
    ridge:'正则项',normalize:'归一化',seed:'随机种子'};
  const bound=()=>[...document.querySelectorAll('select[data-field-binding]')];
  const selected=el=>list.resolve(el?.value||'active');
  const active=()=>list.resolve();
  const preferred=id=>active().group?.method===id?active().group:list.groups.findLast(g=>g.method===id);
  const choice=key=>list.find(key)?key:'active';
  function fill(el){
    const key=el.dataset.fieldBinding;
    const previous=choice(list.pins?.[key]);
    const follow=new Option('跟随 · '+active().label,'active');
    el.replaceChildren(follow,...list.entries().map(f=>new Option('固定 · '+f.label,f.id)));
    el.value=previous;
    el.title=el.selectedOptions[0].text;
  }
  function bind(el,key){
    if(!el.dataset.fieldBinding){
      el.dataset.fieldBinding=key;
      el.addEventListener('change',()=>{
        if(!list.pins)return;
        list.pins[key]=el.value;
        el.title=el.selectedOptions[0]?.text||'';
      },true);
    }
    fill(el);
  }
  // Invalidate only consumers whose *resolved* field has changed. Rebuilding
  // the choices, renaming a pair or adding a result must never trigger a solve.
  function change(fn){
    const previous=active(),before=bound().map(el=>[el,selected(el)]);
    fn();
    render();
    before.forEach(([el])=>fill(el));
    if(active().id!==previous.id){
      flowLab.activeFieldChanged();
      extensions.activeFieldChanged();
    }
    for(const [el,old] of before){
      const current=selected(el);
      if(current.id!==old.id)el.dispatchEvent(new Event('change',{bubbles:true}));
      else if(current.label!==old.label)flowLab.relabel(el.id,old.label,current.label);
    }
    if(previous.id!==active().id)notice('活动场 · '+active().label);
  }
  function activate(id){
    if(!list.find(id)||list.active===id)return;
    change(()=>{list.active=id;});
  }
  function register(method,options,{source,apply=false,integrate=false}={}){
    if(!frame||frame.steady||!list.method(method))throw Error('当前流场不支持参考系求解');
    if(source&&!['observer','relative'].includes(source))throw Error('未知的向量场分量');
    let group=list.match(method,options);
    if(!group||apply){
      change(()=>{
        group??=list.add(method,options);
        if(!apply)return;
        const target=source||(active().source==='observer'?'observer':'relative');
        list.active=list.pair(group).find(f=>f.source===target).id;
        if(integrate)list.pins.curveSource='active';
      });
    }
    if(integrate)docks.show('flow');
    return group;
  }
  function record(method,action,result,key){
    if(!result?.ready||frame?.steady||!list.method(method))return;
    const options=list.method(method).legacyRadius?result.radius:result.options;
    if(options==null)return;
    const g=list.match(method,options);
    if(!g&&!['run','retry','prepare'].includes(action))return;
    const group=g||register(method,options);
    ready(group,key);
  }
  function ready(group,key=frame?.key){
    if(!group||!key||!list.groups.includes(group))return;
    if(!group.ready)group.ready=new Set();
    if(!group.ready.has(key)){
      group.ready.add(key);
      if(key===frame.key)render();
    }
  }
  function onFrame(f){
    frame=f;
    if(!flows.has(f.flow)){
      const data=new VectorFieldList(f.steady||f.dimension===2?[]:methods);
      flows.set(f.flow,data);
    }
    list=flows.get(f.flow);
    if($('fieldDialog').open)$('fieldDialog').close();
    render();bound().forEach(fill);
  }
  function restore(saved){
    // The previous frame can render during an awaited camera/layout change.
    // Swap its live list together with all its bindings in onFrame().
    flows.clear();
    const frames=state.manifest.frames;
    for(const item of Array.isArray(saved?.vectorFields)?saved.vectorFields:[]){
      const f=frames.find(x=>x.flow===item?.flow);
      if(!f)continue;
      const data=new VectorFieldList(f.steady||f.dimension===2?[]:methods,item);
      data.pins={...item.pins};
      flows.set(f.flow,data);
    }
    // Migrate API 1 workspaces which had a single method and separate v/u/v−u selectors.
    const old=frames.find(f=>f.key===saved?.key);
    if(!old||flows.has(old.flow))return;
    const data=new VectorFieldList(old.steady||old.dimension===2?[]:methods);
    flows.set(old.flow,data);
    const id=saved.observer?.id||state.manifest.defaultObserver;
    const method=data.method(id);
    if(!method)return;
    let g;
    try{g=data.add(id,method.legacyRadius?saved.observerRadius:saved.observer?.options);}
    catch{return;}
    const fromSource=s=>data.pair(g).find(f=>f.source===s)?.id||'raw';
    const inputs=visualSettings(saved)?.inputs||{};
    data.active=fromSource(inputs.curveSource);
    if(inputs.glyphSource)data.pins.glyphSource=fromSource(inputs.glyphSource);
    for(const plugin of saved.plugins){
      if(plugin.settings?.params?.source)data.pins[plugin.id]=fromSource(plugin.settings.params.source);
    }
    data.pins.pvSource=fromSource('relative');
  }
  function snapshot(){
    return [...flows].map(([flow,data])=>({flow,...data.snapshot(),pins:{...data.pins}}));
  }
  function summary(group){
    const method=list.method(group.method);
    return [method.title,...Object.entries(group.options).map(([k,v])=>
      (names[k]||k)+' '+(typeof v==='boolean'?v?'开':'关':k==='samples'&&!v?'完整邻域':v))].join(' · ');
  }
  function fieldButton(f){
    const b=node('button','field-choice',f.symbol);
    b.dataset.fieldId=f.id;b.setAttribute('aria-pressed',String(f.id===list.active));
    b.setAttribute('aria-label','设为活动场 '+f.label);
    b.title=f.label;b.onclick=()=>activate(f.id);
    return b;
  }
  function render(){
    const selector=$('activeField'),root=$('vectorFieldList');
    const entries=list.entries();
    selector.replaceChildren(...entries.map(f=>new Option(f.label,f.id)));
    selector.value=list.active;selector.title=active().label;
    if(active().group)$('observerMethod').value=active().group.method;
    $('fieldCount').textContent=String(entries.length);
    $('newObserver').hidden=!list.methods.length;
    $('observerSection').hidden=!list.methods.length;
    const raw=node('div','field-row');
    raw.append(node('span','field-name','原始速度'),fieldButton(entries[0]));
    const rows=[raw];
    for(let i=1;i<entries.length;i+=2){
      const {group}=entries[i];
      const row=node('div','field-row'),name=node('button','field-info');
      const label=entries[i].groupLabel,s=group.options;
      const small=group.ready?.has(frame.key)?'整帧可用':'按需读取';
      let detail=group.name?list.method(group.method).short+' · r'+s.radius:
        s.samples!=null?(s.samples?s.samples+' 点':'全量')+' · g'+s.gain:'';
      name.append(node('span','field-name',label),node('span','field-meta',[detail,small].filter(Boolean).join(' · ')));
      name.title=summary(group)+' · 查看和管理';name.onclick=()=>inspect(group);
      name.setAttribute('aria-label','管理 '+label);
      const more=node('button','field-more','⋯');
      more.title='查看参数、改名或移除';more.onclick=name.onclick;
      row.append(name,fieldButton(entries[i]),fieldButton(entries[i+1]),more);
      rows.push(row);
    }
    root.replaceChildren(...rows);
    const selectedButton=root.querySelector('[aria-pressed=true]');
    if(selectedButton&&root.clientHeight&&root.scrollHeight>root.clientHeight){
      const box=root.getBoundingClientRect(),item=selectedButton.getBoundingClientRect();
      if(item.bottom>box.bottom)root.scrollTop+=item.bottom-box.bottom+4;
      else if(item.top<box.top)root.scrollTop-=box.top-item.top+4;
    }
  }
  async function recover(button,message){
    const owner=frame,available=[];
    button.disabled=true;
    message.textContent='正在校验本帧归档和缓存…';
    const errors=[];
    for(const method of list.methods.filter(m=>m.observerInventory)){
      if(owner!==frame||!button.isConnected)return;
      try{
        const res=await fetch('/api/plugins/'+method.id+'/inventory',{
          method:'POST',headers:{'X-Task6-Editor-Token':state.manifest.editor_token,'Content-Type':'application/json'},
          body:JSON.stringify({key:owner.key})
        });
        const data=await res.json();
        if(!res.ok)throw Error(data.error||'读取失败');
        for(const row of data.results)available.push([method.id,method.legacyRadius?row.radius:row.options]);
      }catch(e){errors.push(method.short+' · '+e.message);}
    }
    if(owner!==frame||!button.isConnected||!$('fieldDialog').open||editing)return;
    const count=list.groups.length;
    change(()=>{
      for(const [id,options] of available){
        const group=list.add(id,options);
        (group.ready??=new Set()).add(frame.key);
      }
    });
    message.textContent=['找到 '+available.length+' 组，新增 '+(list.groups.length-count)+' 组。',...errors].join(' ');
    button.disabled=false;
  }
  function inspect(group){
    editing=group;
    $('fieldDetail').hidden=!group;
    $('fieldProviders').hidden=!!group;
    $('fieldHeading').textContent=group?'管理参考系结果':'添加参考系';
    if(group){
      $('fieldAlias').value=group.name;
      $('fieldAlias').placeholder=list.method(group.method).short+' · r'+group.options.radius;
      $('fieldParams').textContent=summary(group);
      const users=bound().filter(el=>selected(el).group===group&&el.value!=='active').length;
      $('fieldRemoval').textContent='移除只影响工作区，保留磁盘缓存。'+
        (active().group===group?'活动场将切回原始速度。':'')+(users?users+' 个固定选择将恢复跟随。':'');
      const check=$('fieldAvailability');
      check.textContent='检查本帧缓存…';
      const identity=frame;
      extensions.observerReady(frame.key,list.pair(group)[0].query.observer).then(value=>{
        if(editing!==group||identity!==frame)return;
        if(value)ready(group);else{group.ready?.delete(frame.key);render();}
        check.textContent=value?'本帧整场可用':'本帧按需求解';
      }).catch(e=>{if(editing===group)check.textContent=e.message;});
    }else{
      $('fieldProviders').replaceChildren(...list.methods.map(method=>{
        const b=node('button','',method.title+' ↗');
        b.onclick=()=>{$('fieldDialog').close();extensions.open(method.id).catch(report);};
        return b;
      }),node('p','','在求解器中应用参数或完成整帧求解，即可加入 u 和 v−u。'));
      if(list.methods.some(m=>m.observerInventory)){
        const button=node('button','','找回本帧已缓存的场');
        const hint=node('p','','只检查本帧可复用的结果，保留当前活动场。');
        hint.setAttribute('role','status');button.id='recoverFields';
        button.onclick=()=>recover(button,hint);
        $('fieldProviders').append(button,hint);
      }
    }
    $('fieldDialog').showModal();
  }
  function init(){
    methods=state.manifest.relative?state.manifest.plugins.filter(d=>d.provides==='observer'&&!d.unavailable):[];
    bind($('licSource'),'licSource');bind($('curveSource'),'curveSource');bind($('glyphSource'),'glyphSource');
    $('activeField').onchange=e=>activate(e.target.value);
    $('newObserver').onclick=()=>inspect(null);
    $('fieldClose').onclick=()=>$('fieldDialog').close();
    $('fieldDetail').onsubmit=e=>{
      e.preventDefault();const g=editing;
      change(()=>list.rename(g,$('fieldAlias').value));$('fieldDialog').close();
    };
    $('removeField').onclick=()=>{
      const g=editing;
      change(()=>{
        const ids=list.pair(g).map(f=>f.id);
        for(const [k,id] of Object.entries(list.pins))if(ids.includes(id))delete list.pins[k];
        list.remove(g);
      });
      $('fieldDialog').close();
    };
    $('openFieldSolver').onclick=()=>{
      const g=editing;
      $('fieldDialog').close();
      extensions.openSettings(g.method,g.options).catch(report);
    };
    $('observerMethod').replaceChildren(...methods.map(d=>new Option(d.short,d.id)));
    $('goObserver').onclick=()=>extensions.open($('observerMethod').value).catch(report);
  }
  return {init,restore,snapshot,onFrame,bind,selected,active,register,record,ready,preferred,
    entries:()=>list.entries(),activate,show:()=>{docks.show('sources');$('activeField').focus();}};
})();
