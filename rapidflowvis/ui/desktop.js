'use strict';
const workspaceKey=()=>'rapidflowvis/workspace/1/'+state.manifest.dataset;
function snapshot(){
  return {api:1,app:'RapidFlowVis',dataset:state.manifest.dataset,key:state.key,split:$('split').value,
    geometry:sceneObjects.snapshot(),vectorFields:vectorFields.snapshot(),camera:state.camera,layout:docks.snapshot(),plugins:extensions.snapshot(),visual:flowLab.snapshot()};
}
function saveLayout(){
  if(!state.frame)return;
  try{localStorage.setItem(workspaceKey(),JSON.stringify(snapshot()));notice('工作区已保存到此浏览器');}
  catch(e){report(e);}
}
function visualSettings(saved){
  const v=saved.visual;
  if(!v||v.inputs?.showGlyphs!==undefined)return v;
  // Older workspaces kept the slice controls on the solver window. Its
  // visibility checkbox was checked even when no field had been computed.
  const old=saved.plugins.find(p=>p.id==='ggt17')?.settings;
  const inputs={...v.inputs,showGlyphs:false};
  if(old?.field){
    inputs.glyphSource=({v:'raw',u:'observer',relative:'relative'})[old.field]||'raw';
    for(const k of ['Axis','Slice','Density','Scale','Mapping']){
      const value=old[k.toLowerCase()];
      if(value!=null)inputs['glyph'+k]=String(value);
    }
  }
  return {...v,inputs};
}
async function applyLayout(saved,initial=false){
  if(state.editBusy)throw Error('请等待标注草稿保存完成。');
  const {manifest}=state;
  if(saved&&(saved.app!=='RapidFlowVis'||saved.api!==1||!Array.isArray(saved.plugins)||
    saved.dataset!==manifest.dataset||!Array.isArray(saved.layout?.items)))throw Error('工作区格式或数据集不匹配');
  const url=new URL(location.href),target=(initial&&url.searchParams.get('frame'))||saved?.key;
  const f=manifest.frames.find(r=>r.key===target)||manifest.frames[0];
  if(!f)throw Error('此数据源没有可用帧');
  if(!initial)for(const {id} of extensions.snapshot())extensions.unload(id);
  vectorFields.restore(saved);sceneObjects.restore(saved?.geometry);
  $('flow').value=f.flow;$('split').value=saved?.split===f.role?f.role:'all';
  if(Object.hasOwn(cameras,saved?.camera))await setCamera(saved.camera);
  // Do not start a derived-field job with the previous layout's controls.
  if(saved?.key===f.key)$('showGlyphs').checked=false;
  const plan=saved?.plugins||manifest.defaults.map(id=>({id}));
  // Mount after selecting the data source so every panel sees the same frame.
  let warnings=[];
  if(initial&&!saved){
    warnings=await extensions.restore(plan,true);
    await loadFrame(f.key);
  }else{
    await loadFrame(f.key);
    warnings=await extensions.restore(plan,!saved);
    if(saved)docks.restore(saved.layout);
    if(saved?.key===f.key){
      flowLab.restore(visualSettings(saved));
      if($('showIvd').checked&&Number.isFinite($('ivdValue').valueAsNumber))
        await previewIvd($('ivdMode').value,$('ivdValue').valueAsNumber);
    }
    extensions.update();
  }
  if(warnings.length)status(warnings.join(' · '),'error');
  await renderMain();
}
function openLIC(){
  docks.show('flow');
  if(!$('licShow').checked)$('licShow').click();
  $('licSection').scrollIntoView({block:'nearest',inline:'nearest'});
}
function openGlyphLayer(){
  docks.show('flow');
  if(!$('showGlyphs').checked)$('showGlyphs').click();
  $('glyphSection').scrollIntoView({block:'nearest',inline:'nearest'});
}
function menus(){
  const click=id=>()=>$(id).click();
  const definitions={
    '文件':[['保存工作区',saveLayout,'Ctrl+S'],['导出工作区…',()=>download('RapidFlowVis',snapshot())],
            ['打开工作区…',click('workspaceFile')],['导出 PNG',click('saveImage')]],
    '编辑':[['撤销上一个种子',click('seedUndo')],['清空种子',click('seedClear')],
            ['撤销核线修改',()=>extensions.labels?.undo(),'','labels'],['撤销 IVD 修改',()=>extensions.labels?.undoIVD(),'','labels']],
    '视图':[['LIC 纹理',openLIC],['矢量箭头',openGlyphLayer],['几何对象',click('showObjects')],['重置完整域',click('resetDomain')],['斜视',()=>setCamera('oblique')],
            ...['xy','xz','yz'].map(c=>[c.toUpperCase()+' 平面',()=>setCamera(c)])],
    '插件':[['导入和管理插件…',extensions.showCatalog,'Ctrl+I']],
    '窗口':[['几何对象',click('showObjects')],['数据来源',()=>docks.show('sources')],['向量场',vectorFields.show],['流场可视化',()=>docks.show('flow')],['重置停靠布局',()=>docks.restore()]]
  };
  let active;
  function close(){if(active)active.open=false;active=null;}
  for(const [title,items] of Object.entries(definitions)){
    const box=node('details','menu'),popup=node('div','popup');
    box.append(node('summary','',title),popup);$('menus').append(box);
    box.ontoggle=()=>{
      if(!box.open)return;
      if(active!==box)close();active=box;popup.replaceChildren();
      const list=items.slice();
      if(title==='窗口')for(const {id} of extensions.snapshot()){
        const label=document.querySelector('[data-window="'+id+'"] strong')?.textContent;
        list.push([label,()=>docks.show(id)]);
      }
      for(const [text,fn,shortcut,need] of list){
        const b=node('button','',text);
        if(shortcut)b.append(node('kbd','',shortcut));
        b.disabled=!!need&&!extensions.labels;
        b.onclick=async()=>{close();try{await fn();}catch(e){report(e);}};
        popup.append(b);
      }
    };
  }
  document.addEventListener('pointerdown',e=>{if(!e.target.closest('.menu'))close();});
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape')close();
    if($('catalog').open||e.isComposing)return;
    if(e.ctrlKey||e.metaKey){
      if(e.code==='KeyS'){e.preventDefault();saveLayout();}
      if(e.code==='KeyI'){e.preventDefault();extensions.showCatalog();}
      return;
    }
    if(e.target.closest('input,select,textarea,button'))return;
    if(e.key==='ArrowLeft')switchFrame(-1);
    if(e.key==='ArrowRight')switchFrame(1);
  });
  $('saveLayout').onclick=saveLayout;
  $('workspaceFile').onchange=async e=>{
    try{
      const file=e.target.files[0];
      if(file.size>64*1024*1024)throw Error('工作区文件过大');
      await applyLayout(JSON.parse(await file.text()));
      notice('已打开工作区');
    }catch(error){report(error);}
    finally{e.target.value='';}
  };
}
async function boot(){
  const [manifest]=await Promise.all([data('manifest'),flowRenderer.init()]);
  state.manifest=manifest;
  for(const [k,v] of Object.entries(manifest.flows))$('flow').add(new Option(v,k));
  $('datasetBadge').textContent=manifest.dataset+'   ·   '+manifest.frames.length+' 帧';
  docks.init();gizmo.init();sceneObjects.init();flowLab.init();menus();wireScene();extensions.init();
  let saved;
  try{saved=JSON.parse(localStorage.getItem(workspaceKey()));}catch{}
  await applyLayout(saved,true);
  $('connection').textContent='本地已连接';
  const query=new URL(location.href).searchParams,requested=query.get('plugin');
  if(query.get('layer')==='lic')openLIC();
  if(query.get('layer')==='glyphs')openGlyphLayer();
  if(requested&&manifest.plugins.some(p=>p.id===requested&&!p.unavailable))await extensions.open(requested);
  else if(!saved)notice(state.frame.dimension===2?'点击播种 · 拖动平移 · 滚轮缩放':'左键旋转 · Shift + 拖动平移 · 右键播种');
  document.body.dataset.ready='true';
}
boot().catch(report);
