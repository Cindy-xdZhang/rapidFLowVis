'use strict';
const sceneObjects=(()=>{
  const {add,sub,mul,center,basis,euler,rotate,axes}=space;
  const forms=['center','angles','scale'],cache=new WeakMap(),shapes=new Map();
  let flows=new Map(),data,selected,mode='move',lastFlow;
  const redraw=()=>renderMain().catch(report);
  const fresh=()=>({groups:[],items:[]});
  const isGroup=o=>o?.kind==='group';
  const members=o=>isGroup(o)?data.items.filter(m=>m.group===o.id):[o];
  const field=()=>state.frame.bounds_xyz;
  const span=()=>Math.min(...field().map(([a,b])=>b-a).filter(x=>x>0));
  const getGroup=id=>data.groups.find(g=>g.id===id);
  const visible=o=>o.visible&&getGroup(o.group)?.visible!==false;
  const selecting=()=>!!data&&docks.isOpen('geometry')&&!$('objects').closest('.window').hidden;
  function local(o){
    if(o.kind==='mesh')return o.mesh;
    if(!shapes.has(o.kind))shapes.set(o.kind,solids.primitive(o.kind));
    return shapes.get(o.kind);
  }
  function geometry(o){
    if(!cache.has(o)){
      const {vertices,faces}=local(o),r=basis(o.angles);
      const points=vertices.map(p=>space.point(o.center,r,p.map((x,j)=>x*o.scale[j])));
      cache.set(o,{columns:space.mesh(points,faces),points,faces});
    }
    return cache.get(o);
  }
  function draw(traces){
    if(data)for(const o of data.items)if(visible(o))traces.push({
      name:o.name,uid:'geometry-'+o.id,type:'mesh3d',color:o.color,opacity:o.alpha/100,
      showlegend:false,hoverinfo:'skip',...geometry(o).columns});
  }
  function fields(){
    if(!selected)return;
    for(const k of forms)selected[k].forEach((v,i)=>$('object'+k+i).value=+v.toPrecision(7));
    $('objectAlphaOut').value=selected.alpha+'%';
    const items=members(selected);
    $('objectInfo').textContent=items.length+' 个对象 · '+fmt(items.reduce((sum,o)=>sum+local(o).faces.length,0))+' 个三角面'+
      (isGroup(selected)?' · 删除组会保留组内对象':'');
  }
  function handle(){
    if(!selected||!selecting()||!visible(selected))return null;
    const o=selected,original=members(o).map(m=>({m,center:m.center,angles:m.angles,scale:m.scale}));
    const pivot=o.center,oldScale=o.scale,angles=o.angles;
    return {mode,center:pivot,scale:oldScale,angles,apply(change){
      if(isGroup(o)){
        const old=basis(angles),next=basis(change.angles||angles);
        const rotateLocal=p=>space.point([0,0,0],next,old.map(v=>space.dot(p,v)));
        const k=change.scale?.findIndex((x,i)=>x!==oldScale[i])??-1;
        const factor=k<0?1:change.scale[k]/oldScale[k];
        for(const entry of original){
          const m=entry.m;
          m.center=add(change.center||pivot,mul(rotateLocal(sub(entry.center,pivot)),factor));
          m.scale=mul(entry.scale,factor);
          if(change.angles)m.angles=euler(basis(entry.angles).map(rotateLocal));
          cache.delete(m);
        }
        if(change.scale)change.scale=mul(oldScale,factor);
      }
      for(const k of forms)if(change[k])o[k]=change[k];
      cache.delete(o);fields();redraw();
    }};
  }
  function engage(){
    document.querySelectorAll('[data-handle]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.handle===mode)));
    if(!selected||mode==='none')gizmo.release('object');else gizmo.bind('object',handle);
  }
  function select(o){
    selected=o;
    if(isGroup(o)&&members(o).length)selected.center=center(solids.bounds(members(o).map(m=>m.center)));
    render();engage();redraw();
  }
  function render(){
    const root=$('objectTree'),search=$('objectSearch').value.trim().toLowerCase();
    root.replaceChildren();$('objectCount').textContent=data.items.length+' 个对象 · '+data.groups.length+' 组';
    function row(o){
      const item=node('div','object-row'+(o===selected?' selected':'')+(o.group?' child':''));
      const show=node('input');show.type='checkbox';show.checked=o.visible;show.setAttribute('aria-label','显示 '+o.name);
      show.onchange=()=>{o.visible=show.checked;render();redraw();};
      const button=node('button','',o.name);
      button.onclick=()=>select(o);button.title=o.name;
      item.append(show,button,node('small','',isGroup(o)?'组 · '+members(o).length:solids.names[o.kind]||'网格'));
      root.append(item);
    }
    for(const g of [null,...data.groups]){
      const children=data.items.filter(o=>o.group===(g?.id??null)&&
        [o.name,g?.name,solids.names[o.kind]||'网格'].join(' ').toLowerCase().includes(search));
      if(g&&(children.length||g.name.toLowerCase().includes(search)))row(g);
      children.forEach(row);
    }
    if(!root.children.length)root.append(node('span','ft-hint',search?'没有匹配的对象':'尚无对象，创建形状或导入网格。'));
    const o=selected;
    $('objectEdit').hidden=!o;
    if(!o)return;
    $('objectName').value=o.name;
    $('objectGroupRow').hidden=$('duplicateObject').hidden=$('exportObject').hidden=$('fitObject').hidden=isGroup(o);
    $('objectGroup').replaceChildren(new Option('未分组',''),...data.groups.map(g=>new Option(g.name,g.id)));
    $('objectGroup').value=o.group||'';
    $('objectColor').value=o.color;$('objectAlpha').value=o.alpha;
    $('removeObject').textContent=isGroup(o)?'解散组':'删除';
    fields();
  }
  function create(kind,name,mesh){
    const group=isGroup(selected)?selected.id:selected?.group||null;
    const o={id:crypto.randomUUID(),kind,name:name||((solids.names[kind]||'分组')+' '+(data.items.length+data.groups.length+1)),
      visible:true,center:center(field()),angles:[0,0,0],scale:Array(3).fill(kind==='group'?1:span()*.25),
      color:'#d78b40',alpha:90,group:kind==='group'?null:group};
    if(mesh){
      o.center=center(solids.bounds(mesh.vertices));o.scale=[1,1,1];
      o.mesh={vertices:mesh.vertices.map(p=>sub(p,o.center)),faces:mesh.faces};
    }
    o.initial={center:o.center,scale:o.scale};
    (isGroup(o)?data.groups:data.items).push(o);
    $('objectSearch').value='';select(o);
    return o;
  }
  function frame(f){
    if(lastFlow===f.flow&&data)return;
    lastFlow=f.flow;data=flows.get(f.flow)||fresh();flows.set(f.flow,data);
    selected=null;gizmo.release('object');render();
  }
  function restore(list){
    const next=new Map();
    for(const row of list||[]){
      const ids=new Set();
      for(const [items,group] of [[row.groups,true],[row.items,false]])for(const o of items){
        if(typeof o.name!=='string'||typeof o.id!=='string'||ids.has(o.id)||group!==isGroup(o)||
          !forms.every(k=>solids.triple(o[k]))||!o.scale.every(x=>x>0)||!/^#[0-9a-f]{6}$/i.test(o.color)||
          !Number.isFinite(o.alpha)||o.alpha<0||o.alpha>100||!solids.triple(o.initial?.center)||!solids.triple(o.initial?.scale))
          throw Error('几何对象数据无效');
        if(!group&&o.kind==='mesh')solids.validate(o.mesh);
        else if(!group&&!Object.hasOwn(solids.names,o.kind))throw Error('未知几何对象');
        if(!group&&o.group&&!row.groups.some(g=>g.id===o.group))throw Error('几何分组缺失');
        ids.add(o.id);
      }
      next.set(row.flow,structuredClone({items:row.items,groups:row.groups}));
    }
    flows=next;lastFlow=data=selected=null;gizmo.release('object');
  }
  const snapshot=()=>[...flows].filter(([,d])=>d.groups.length||d.items.length).map(([flow,d])=>({flow,...d}));
  function init(){
    docks.add({id:'geometry',title:'几何对象',content:$('objects')});
    $('showObjects').onclick=()=>{docks.show('geometry');engage();redraw();};
    for(const [kind,name] of Object.entries(solids.names))$('shapeType').add(new Option(name,kind));
    $('addShape').onclick=()=>create($('shapeType').value);
    $('addGroup').onclick=()=>{create('group');$('objectName').select();};
    $('objectSearch').oninput=render;
    $('objectName').onchange=e=>{selected.name=e.target.value.trim()||selected.name;render();};
    $('objectGroup').onchange=e=>{selected.group=e.target.value||null;render();redraw();};
    $('removeObject').onclick=()=>{
      if(isGroup(selected)){
        members(selected).forEach(o=>o.group=null);
        data.groups=data.groups.filter(g=>g!==selected);
      }else data.items=data.items.filter(o=>o!==selected);
      select(null);
    };
    $('duplicateObject').onclick=()=>{
      const copy={...selected,id:crypto.randomUUID(),name:selected.name+' 副本',center:add(selected.center,[.05*span(),0,0])};
      data.items.push(copy);select(copy);
    };
    for(const b of document.querySelectorAll('[data-handle]'))b.onclick=()=>{mode=b.dataset.handle;engage();};
    forms.forEach((k,j)=>{
      const row=node('div','triple');row.append(node('span','',['位置','旋转 °','缩放'][j]));
      for(let i=0;i<3;i++){
        const label=node('label','','XYZ'[i]),box=node('input');box.type='number';box.step='any';box.id='object'+k+i;
        box.onchange=()=>{
          const h=handle(),x=box.valueAsNumber;
          if(!h||!Number.isFinite(x)||k==='scale'&&x<=0){fields();return;}
          const a=selected[k].slice();a[i]=x;h.apply({[k]:a});
        };
        label.append(box);row.append(label);
      }
      $('objectTransforms').append(row);
    });
    for(const key of ['Color','Alpha'])$('object'+key).oninput=e=>{
      const v=key==='Alpha'?+e.target.value:e.target.value;
      for(const m of [selected,...members(selected)])m[key.toLowerCase()]=v;
      fields();redraw();
    };
    $('resetObject').onclick=()=>handle()?.apply({...selected.initial,angles:[0,0,0]});
    $('fitObject').onclick=()=>{
      const box=solids.bounds(local(selected).vertices),k=.55*span()/Math.max(1e-10,...box.map(([a,b])=>b-a));
      handle()?.apply({center:center(field()),scale:[k,k,k]});
    };
    $('exportObject').onclick=()=>{
      const {points,faces}=geometry(selected);
      download(selected.name,{vertices:points,faces});
    };
    $('importMesh').onclick=()=>$('meshFile').click();
    $('meshFile').onchange=async e=>{
      const target=data;
      for(const file of e.target.files){
        try{
          if(file.size>32*1024**2)throw Error('网格文件上限 32 MiB');
          const mesh=solids.read(await file.arrayBuffer(),file.name.split('.').pop().toLowerCase());
          if(target!==data)throw Error('流场已更换，请重新导入');
          create('mesh',file.name.slice(0,72),mesh);
          $('objectStatus').textContent='已保留文件坐标。如在域外，可点击“移入流场”。';
        }catch(err){$('objectStatus').textContent=err.message;}
      }
      e.target.value='';
    };
    let down;
    $('plot').addEventListener('pointerdown',e=>{
      down=selecting()&&!e.shiftKey&&e.button===0?[e.clientX,e.clientY]:null;
    },true);
    $('plot').addEventListener('pointerup',e=>{
      if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>4)return;
      down=null;
      const ray=SeedGeometry.unproject(e.clientX,e.clientY,flowRenderer.projection());
      let nearest,depth=Infinity;
      for(const o of data.items)if(visible(o)&&o.alpha){
        const hit=SeedGeometry.pickMesh(ray,geometry(o),state.focusBounds||field());
        if(hit&&hit.depth<depth){nearest=o;depth=hit.depth;}
      }
      if(nearest){select(nearest);e.stopImmediatePropagation();}
    },true);
  }
  return {frame,init,restore,snapshot,draw,selecting};
})();
