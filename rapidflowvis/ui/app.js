'use strict';
const $ = id => document.getElementById(id);
const state={manifest:null,frame:null,key:'',serial:0,revision:0,core:-1,
  camera:'oblique',plotReady:false,focusBounds:null,editBusy:false,recentCores:[],editor:null};
const fmt = x => Number(x).toLocaleString('en-US');
const num = x => Number(x).toPrecision(5);
const cameras = {
  oblique:{eye:{x:.18,y:-.65,z:1.65},up:{x:0,y:1,z:0}},
  xy:{eye:{x:0,y:0,z:1.8},up:{x:0,y:1,z:0}},
  xz:{eye:{x:0,y:-1.8,z:0},up:{x:0,y:0,z:1}},
  yz:{eye:{x:1.8,y:0,z:0},up:{x:0,y:0,z:1}}
};
const plotConfig = {responsive:true,displaylogo:false,scrollZoom:true,
  modeBarButtonsToRemove:['select2d','lasso2d','toImage'],doubleClick:false};
function status(text,kind='') { $('status').textContent=text; $('status').className='status '+kind; }
async function api(route,params={}) {
  const response=await fetch('/api/'+route+'?'+new URLSearchParams(params));
  if(!response.ok) {let d=await response.json();throw Error(d.error||response.statusText);}
  return response;
}
async function data(route,params={}) { return (await api(route,params)).json(); }
function report(e) { console.error(e);status(e.message,'error'); }
function filteredFrames() { return state.manifest.frames.filter(f=>f.flow===$('flow').value&&($('split').value==='all'||f.role===$('split').value)); }

function frameReviewed(f){return extensions.labels?.reviewed(f);}
function renderFrameList() {
  const list=filteredFrames();$('frameList').replaceChildren();
  for(const f of list) {
    const button=document.createElement('button');button.className='frame-row'+(f.key===state.key?' active':'');
    button.setAttribute('aria-label',`${f.name} ${f.role} t=${Number(f.time).toPrecision(6)} frame ${f.index}`);
    const t=document.createElement('span');t.textContent=f.steady?'Steady':`t = ${Number(f.time).toPrecision(6).replace(/\.?0+$/,'')}`;
    if(state.editor?.pending_frames?.includes(f.key)){const mark=document.createElement('span');mark.className='pending';mark.textContent=' · 草稿';t.append(mark);}
    if(frameReviewed(f)){const mark=document.createElement('span');mark.className='tick';mark.textContent=' ✓';t.append(mark);}
    const role=document.createElement('span');role.className='role '+f.role;role.textContent=({train:'训练',test:'测试',unused:'未划分'})[f.role];
    button.append(t,role);button.onclick=()=>loadFrame(f.key).catch(report);$('frameList').append(button);
  }
  const pos=list.findIndex(f=>f.key===state.key);$('prevFrame').disabled=pos<=0;$('nextFrame').disabled=pos<0||pos===list.length-1;
  $('reviewProgress').textContent=`本列表 ${list.filter(frameReviewed).length} / ${list.length} 已检查 · 全部 ${state.manifest.frames.filter(frameReviewed).length} / ${state.manifest.frames.length}`;
  $('reviewProgress').hidden=!extensions.labels||state.frame?.dimension===2;
  $('playFrames').disabled=list.length<2;
  $('framePosition').textContent=(pos+1)+' / '+list.length;
  $('frameList').querySelector('.active')?.scrollIntoView({block:'nearest'});
  if(!list.length)$('frameList').textContent='所选范围内没有帧';
}
function lineTrace(curves,color,width,name,opacity=1,ids=null) {
  const x=[],y=[],z=[],customdata=[];
  curves.forEach((line,i)=>{line.forEach(p=>{x.push(p[0]);y.push(p[1]);z.push(p[2]);if(ids)customdata.push(ids[i]);});x.push(null);y.push(null);z.push(null);if(ids)customdata.push(null);});
  return {type:'scatter3d',mode:'lines',x,y,z,line:{color,width},opacity,name,customdata:ids?customdata:undefined,
    hoverinfo:ids?undefined:'skip',hovertemplate:ids?name+' %{customdata}<extra></extra>':undefined,showlegend:false};
}
function markerTrace(points,color,size,name,ids=null) {
  return {type:'scatter3d',mode:'markers',x:points.map(p=>p[0]),y:points.map(p=>p[1]),z:points.map(p=>p[2]),
    marker:{color,size,opacity:.82},name,customdata:ids||undefined,showlegend:false,
    hovertemplate:ids?'样本 %{customdata}<br>'+name+'<br>x=%{x:.5g}<br>y=%{y:.5g}<br>z=%{z:.5g}<extra></extra>':name+'<extra></extra>'};
}
function box(bounds) {
  const p=[];for(const x of bounds[0])for(const y of bounds[1])for(const z of bounds[2])p.push([x,y,z]);
  const e=[];for(let i=0;i<8;i++)for(let j=0;j<3;j++)if(i<(i^(1<<j)))e.push([p[i],p[i^(1<<j)]]);return e;
}
function scene(bounds,camera=state.camera,target='plot') {
  const spans=bounds.map(b=>Math.max(b[1]-b[0],1e-9));
  const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const unit=a=>{const n=Math.hypot(...a);return a.map(v=>v/n);};
  const eye=unit(Object.values(cameras[camera].eye)),right=unit(cross(Object.values(cameras[camera].up),eye)),up=cross(eye,right);
  const projected=v=>v.reduce((total,x,i)=>total+Math.abs(x)*spans[i],0);
  const rect=$(target).getBoundingClientRect(),aspect=Math.max(rect.width,200)/Math.max(rect.height,200);
  const scale=Math.min(1.65*aspect/projected(right),1.5/projected(up));
  const axis=(i)=>({title:{text:'xyz'[i],font:{size:12}},range:bounds[i],autorange:false,
    showbackground:false,zeroline:false,showgrid:false,tickfont:{size:10},nticks:5,
    visible:!((camera==='xy'&&i===2)||(camera==='xz'&&i===1)||(camera==='yz'&&i===0))});
  return {xaxis:axis(0),yaxis:axis(1),zaxis:axis(2),aspectmode:'manual',
    aspectratio:{x:spans[0]*scale,y:spans[1]*scale,z:spans[2]*scale},
    camera:{...cameras[camera],projection:{type:'orthographic'}},dragmode:'orbit'};
}
function fitBounds(curves,padding=.13) {
  const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
  for(const line of curves)for(const p of line)for(let i=0;i<3;i++){lo[i]=Math.min(lo[i],p[i]);hi[i]=Math.max(hi[i],p[i]);}
  const span=Math.max(...hi.map((x,i)=>x-lo[i]),1e-5);
  return lo.map((x,i)=>[x-Math.max((hi[i]-x)*padding,span*.035),hi[i]+Math.max((hi[i]-x)*padding,span*.035)]);
}

function node(tag,kind='',text=''){
  const n=document.createElement(tag);
  if(kind)n.className=kind;
  if(text)n.textContent=text;
  return n;
}
function download(name,value){
  const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));
  const link=node('a');link.download=name+'.json';link.href=url;link.click();
  setTimeout(()=>URL.revokeObjectURL(url),5000);
}
function notice(text){$('notice').textContent=text;}
function pickCoreAt(x,y){
  if(!extensions.labels?.visible()||!flowLab.coreVisible()||mainFrame!==state.frame)return;
  const ray=SeedGeometry.unproject(x,y,flowRenderer.projection());
  return SeedGeometry.pickLines(ray,state.frame.corelines,state.focusBounds||state.frame.bounds_xyz,8);
}
function selectCore(i){extensions.labels?.select(i);}

// One scheduled draw for all changes to frame, plugin layers and visual styles.
let mainFrame=null,mainPending=false,mainPromise=null;
function renderMain(){
  mainPending=true;
  return mainPromise??=(async()=>{
    try{
      while(mainPending){
        await new Promise(requestAnimationFrame);
        mainPending=false;
        const f=state.frame;
        if(!f)continue;
        const bounds=state.focusBounds||f.bounds_xyz;
        const traces=ivdTraces();
        traces.push({...lineTrace(box(f.bounds_xyz),'#7d93a0',1.5,'物理域',.65),uid:'bounds'});
        extensions.draw(traces);
        flowLab.decorate(traces);sceneObjects.draw(traces);
        if(!flowRenderer.draw(traces)){
          await Plotly.react('plot',traces,{margin:{l:0,r:0,t:0,b:0},scene:scene(bounds),
            uirevision:'main-'+state.revision,showlegend:false},plotConfig);
        }
        mainFrame=f;state.plotReady=true;
        $('viewScope').textContent=(state.focusBounds?'局部视图':'完整域')+' · '+(flowRenderer.active()?'WebGL 2':'Plotly');
        $('boundsText').textContent=bounds.slice(0,f.dimension||3).map(([a,b],i)=>'XYZ'[i]+'   '+(+a.toPrecision(4))+' – '+(+b.toPrecision(4))).join('     ');
      }
    }finally{mainPromise=null;}
  })();
}
function setCamera(camera){
  if(state.frame?.dimension===2)camera="xy";
  state.camera=camera;state.revision++;
  for(const b of document.querySelectorAll('[data-camera]'))b.classList.toggle('active',b.dataset.camera===camera);
  return renderMain();
}
async function loadFrame(key){
  const row=state.manifest.frames.find(r=>r.key===key);
  if(!row||state.editBusy)return;
  $('flow').value=row.flow;
  if($('split').value!=='all'&&$('split').value!==row.role)$('split').value='all';
  state.serial++;state.revision++;state.key=key;state.focusBounds=null;
  state.core=-1;state.recentCores=[];state.editor=null;
  const previous=state.frame;
  const f=state.frame={...row,ivd:{threshold:row.ivd_threshold},corelines:[],ui_core_ids:[]};
  const url=new URL(location.href);
  url.searchParams.set('frame',key);history.replaceState(null,'',url);
  status('');
  $('frameTitle').textContent=f.name+' · '+(f.steady?'稳态':'t = '+Number(Number(f.time).toPrecision(7)));
  $('frameNumber').textContent='帧 '+f.index;
  $('frameSubtitle').textContent=[f.dimension===2?'二维 · '+f.shape_xyz.slice(0,2).join(' × '):f.shape_xyz?.join(' × '),'h = '+num(f.h),f.velocity_definition?'数据包定义 '+f.velocity_definition:''].filter(Boolean).join('   ·   ');
  const flat=f.dimension===2;
  if(flat||previous?.dimension===2){
    state.camera=flat?'xy':'oblique';
    for(const b of document.querySelectorAll('[data-camera]')){
      b.disabled=flat&&b.dataset.camera!=='xy';
      b.classList.toggle('active',b.dataset.camera===state.camera);
    }
  }
  document.body.classList.toggle('planar',flat);
  $('viewScope').title=flat?'左键播种 · 拖动平移 · 滚轮缩放':'左键旋转 · Shift + 左键或中键平移 · 滚轮缩放';
  sceneObjects.frame(f);
  vectorFields.onFrame(f);
  clearIvd();flowLab.onFrame(f);renderFrameList();
  const ready=extensions.onFrame(f);
  renderMain().catch(report);
  await ready;
  if(state.frame!==f)return;
  renderFrameList();flowLab.controls();extensions.update();
  await Promise.all([renderMain(),loadIvd()]);
}
function switchFrame(dir){
  const list=filteredFrames(),i=list.findIndex(f=>f.key===state.key);
  if(list[i+dir])loadFrame(list[i+dir].key).catch(report);
}
function wireScene(){
  $('openPlanar').onclick=()=>$('planarFile').click();
  $('planarFile').onchange=async e=>{
    const file=e.target.files[0];
    if(!file)return;
    $('openPlanar').disabled=true;
    try{
      if(file.size>512*1024**2)throw Error('超过 512 MiB，请用 [flows2d] 直接打开原始文件。');
      status('正在本机导入 '+file.name+'…','busy');
      const r=await fetch('/api/flow/import2d',{method:'POST',headers:{'Content-Type':'application/x-netcdf',
        'X-Task6-Editor-Token':state.manifest.editor_token,'X-Flow-Name':encodeURIComponent(file.name)},body:file});
      const payload=await r.json();
      if(!r.ok)throw Error(payload.error);
      const {flow,frames}=payload;
      state.manifest.frames=state.manifest.frames.concat(frames);
      state.manifest.flows[flow]=file.name;
      $('flow').add(new Option(file.name,flow));
      $('datasetBadge').textContent=state.manifest.dataset+' · '+state.manifest.frames.length+' 帧';
      await loadFrame(frames[0].key);
    }catch(err){report(err);}
    finally{e.target.value='';$('openPlanar').disabled=false;}
  };
  let play;
  $('playFrames').onclick=()=>{
    if(play){clearInterval(play);play=null;$('playFrames').textContent='▶';return;}
    if(filteredFrames().length<2)return;
    $('playFrames').textContent='Ⅱ';
    const flow=state.frame.flow;
    play=setInterval(()=>{
      const rows=filteredFrames(),i=rows.findIndex(r=>r.key===state.key);
      if(i<0||flow!==state.frame.flow||rows.length<2){$('playFrames').click();return;}
      if(!state.editBusy&&!licLayer.busy())
        loadFrame(rows[(i+1)%rows.length].key).catch(report);
    },350);
  };
  $('prevFrame').onclick=()=>switchFrame(-1);
  $('nextFrame').onclick=()=>switchFrame(1);
  $('flow').onchange=$('split').onchange=()=>{
    const list=filteredFrames();
    if(list.length)loadFrame(list[0].key).catch(report);
    else{renderFrameList();status('当前筛选没有可用帧，视图保留上一帧。');}
  };
  for(const b of document.querySelectorAll('[data-camera]'))b.onclick=()=>setCamera(b.dataset.camera).catch(report);
  $('resetDomain').onclick=()=>{state.focusBounds=null;setCamera(state.camera).catch(report);};
  $('saveImage').onclick=()=>flowRenderer.save({format:'png',width:2000,height:1100,filename:'RapidFlowVis-'+state.key.replace(':','-')});
  new ResizeObserver(()=>{
    if(!state.plotReady||!$('plot').clientWidth)return;
    if(flowRenderer.active())flowRenderer.resize();
    else Plotly.Plots.resize($('plot')).catch(()=>{});
  }).observe($('plot'));
}
