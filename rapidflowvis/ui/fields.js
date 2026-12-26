'use strict';
// One catalog per raw time series. Entries describe how to obtain a field,
// never a velocity array, a disk path or a process-global current selection.
class VectorFieldList {
  constructor(methods,saved){
    this.methods=methods;
    this.groups=[];
    this.active='raw';
    this.next=1;
    this.pins={};
    this.index=null;
    if(!Array.isArray(saved?.groups)){
      for(const method of methods)this.add(method.id);
      return;
    }
    for(const row of saved.groups){
      if(!Number.isSafeInteger(row?.number)||row.number<1||row.number>=1e9||
         this.groups.some(g=>g.number===row.number))continue;
      const method=this.method(row.method);
      if(!method)continue;
      try{this.add(row.method,row.options,row.number,row.name);}
      catch{/* Removed plugins and obsolete settings cannot become active. */}
    }
    if(this.find(saved.active))this.active=saved.active;
  }
  method(id){return this.methods.find(m=>m.id===id);}
  options(method,values){
    if(method.legacyRadius){
      const r=values?.radius??values??11;
      if(!Number.isInteger(r)||r<1||r>32)throw Error('无效的参考系半径');
      return {radius:r};
    }
    const defaults=method.observerDefaults||{};
    const result={...defaults,...values};
    const opts={};
    for(const k of Object.keys(result).sort()){
      const v=result[k];
      if(!['number','boolean','string'].includes(typeof v)||
         (typeof v==='number'&&!Number.isFinite(v))||
         (Object.hasOwn(defaults,k)&&typeof v!==typeof defaults[k]))throw Error('无效的参考系参数');
      opts[k]=v;
    }
    return opts;
  }
  add(id,values,number=this.next,name=''){
    const method=this.method(id);
    if(!method)throw Error('当前流场无法使用该参考系');
    const options=Object.freeze(this.options(method,values));
    const existing=this.match(id,options);
    if(existing)return existing;
    const group={number,method:id,options,name:typeof name==='string'?name.trim().slice(0,36):''};
    this.next=Math.max(this.next,number+1);
    this.index=null;
    this.groups.push(group);
    return group;
  }
  match(id,values){
    const method=this.method(id);
    if(!method)return null;
    const key=JSON.stringify(this.options(method,values));
    return this.groups.find(g=>g.method===id&&JSON.stringify(g.options)===key);
  }
  title(group){
    const method=this.method(group.method);
    const radius=group.options.radius;
    return group.name||method.short+(radius?' · r'+radius:'');
  }
  label(group,counts){
    const title=this.title(group);
    const count=counts?counts.get(title):this.groups.filter(g=>this.title(g)===title).length;
    return title+(count>1?' #'+group.number:'');
  }
  pair(group,counts){
    const method=this.method(group.method);
    const label=this.label(group,counts);
    const options=method.legacyRadius?group.options.radius:group.options;
    const observer={id:group.method,options};
    return ['observer','relative'].map(source=>{
      const symbol=source==='observer'?'u':'v−u';
      const id=group.method+'.'+group.number+'.'+source;
      return {id,group,groupLabel:label,source,symbol,label:symbol+' · '+label,query:{source,observer,
        ...(method.legacyRadius?{observerRadius:options}:{})}};
    });
  }
  // Resolve in constant time on the render path, even with many parameter sets.
  catalog(){
    if(!this.index){
      const counts=new Map();
      for(const g of this.groups){
        const name=this.title(g);
        counts.set(name,(counts.get(name)||0)+1);
      }
      const raw={id:'raw',source:'raw',symbol:'v',label:'v · 原始速度',query:{source:'raw'}};
      const entries=[raw,...this.groups.flatMap(g=>this.pair(g,counts))];
      this.index=new Map(entries.map(f=>[f.id,f]));
    }
    return this.index;
  }
  entries(){return [...this.catalog().values()];}
  find(id){return this.catalog().get(id);}
  rename(group,name){
    group.name=name.trim().slice(0,36);
    this.index=null;
  }
  resolve(id='active'){
    const f=this.find(id==='active'?this.active:id);
    if(!f)throw Error('向量场已移除，请重新选择');
    return f;
  }
  remove(group){
    if(this.resolve().group===group)this.active='raw';
    this.groups=this.groups.filter(g=>g!==group);
    this.index=null;
  }
  snapshot(){
    return {active:this.active,groups:this.groups.map(({number,method,options,name})=>({number,method,options,name}))};
  }
}

if(typeof module!=='undefined')module.exports=VectorFieldList;
