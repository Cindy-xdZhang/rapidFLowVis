'use strict';
const planes=(()=>{
  let frame,seeds=[],place,down,mode='none',angles=[0,0,0];
  const selected=()=>extensions.labels?.selectedSeed()||seeds.at(-1);
  const refresh=()=>renderMain().catch(report);
  const positions=[.5,.5,.5];
  const flat=()=>frame?.dimension===2;
  const planeActive=()=>flat()||$('seedPlane').value!=='off';
  const axis=()=>flat()?2:Number($('seedPlane').value);
  const view=()=>state.focusBounds||frame.bounds_xyz;
  const position=()=>frame.bounds_xyz.map(([a,b],i)=>a+positions[i]*(b-a));
  const value=()=>position()[axis()];
  function section(){
    if(!frame||!planeActive())return null;
    const k=axis(),b=space.basis(flat()?[0,0,0]:angles);
    return space.section(frame.bounds_xyz,position(),b[k===0?1:0],b[k===2?1:2]);
  }
  function slice(){
    if(!planeActive())return null;
    const tilted=!flat()&&angles.some(a=>a!==0);
    return {axis:axis(),position:value(),section:tilted?section():null,tilted};
  }
  function syncPlane(){
    const active=planeActive();
    $('planeHint').hidden=active;
    $('planeControls').hidden=$('cutTransform').hidden=!active||flat();
    $('seedHint').textContent=flat()?'点击纹理播种，拖动平移，滚轮缩放。':active?'左键点平面播种，拖动旋转视图。':
      extensions.labels?'右键点核线或等值面播种，左键选核线。Shift + 右键仅拾取等值面。':'右键点等值面播种，或选择播种平面。';
    if(active&&frame&&!flat()){
      const k=axis(),range=frame.bounds_xyz[k];
      $('planeName').textContent='XYZ'[k];
      $('planeSlider').value=positions[k]*1000;
      $('planeValue').min=range[0];$('planeValue').max=range[1];
      $('planeValue').value=Number(value().toPrecision(8));
      angles.forEach((a,j)=>$('cutAngle'+j).value=+a.toFixed(3));
    }
  }
  function transform(change){
    if(change.center)frame.bounds_xyz.forEach(([a,b],i)=>positions[i]=Math.max(0,Math.min(1,(change.center[i]-a)/(b-a))));
    if(change.angles)angles=change.angles;
    syncPlane();refresh();
  }
  function edit(next){
    mode=next;
    if(next==='none')gizmo.release('cut');
    else gizmo.bind('cut',()=>!flat()&&planeActive()?{mode,angles,center:position(),apply:transform}:null);
  }
  function align(k,x){
    if(!frame||flat())return;
    const [a,b]=frame.bounds_xyz[k];
    $('seedPlane').value=String(k);
    positions[k]=Math.max(0,Math.min(1,(x-a)/(b-a)));
    syncPlane();
  }
  function movePlane(x){
    if(!frame||!planeActive()||flat())return;
    if(Number.isFinite(x))align(axis(),x);
    syncPlane();refresh();
  }
  function draw(traces){
    const s=section(),lic=licLayer.sync(s);
    if(!s)return;
    const {polygon:p}=s,faces=p.slice(2).map((_,j)=>[0,j+1,j+2]);
    const shape=space.mesh(p,faces);
    if(lic||!flat())traces.unshift({type:'mesh3d',uid:lic?'plane-lic':'seed-plane',name:lic?'LIC':'播种平面',
      ...shape,lic,color:'#22a597',opacity:lic?+$('licAlpha').value/100:.12,flatshading:true,showlegend:false,hoverinfo:'skip'});
    if(flat())return;
    const edges=[[...p,p[0]]];
    if(!lic){
      for(let k=1;k<8;k++)for(const a of [0,1]){
        const hits=[];
        const coordinate=v=>space.dot(space.sub(v,s.origin),a?s.v:s.u)-s.size[a]*k/8;
        p.forEach((q,i)=>{
          const r=p[(i+1)%p.length],u=coordinate(q),v=coordinate(r);
          if((u<0)!==(v<0))hits.push(space.add(q,space.sub(r,q),u/(u-v)));
        });
        if(hits.length===2)edges.push(hits);
      }
    }
    traces.push(lineTrace(edges,'#167b7a',1.5,'播种平面网格',.8));
  }
  function click(e){
    if(!state.frame||frame!==state.frame||mainFrame!==frame||state.editBusy)return;
    const ray=SeedGeometry.unproject(e.clientX,e.clientY,flowRenderer.projection());
    if(planeActive()&&!e.shiftKey&&!sceneObjects.selecting()){
      e.stopImmediatePropagation();
      const cut=section(),p=cut&&space.intersect(ray,cut,view());
      if(p&&SeedGeometry.inside(p,frame.bounds_xyz))place(p,'平面 '+'XYZ'[axis()]);
      else $('seedXYZ').textContent='未命中平面，可点“正视”或重置完整域';
      return;
    }
    if(extensions.labels?.rawClick(e,ray))return;
    if(!flowRenderer.active()){
      const hit=pickCoreAt(e.clientX,e.clientY);
      if(hit)selectCore(hit.index);
    }
  }
  function changeFrame(f,list){
    if(frame?.flow!==f.flow){
      positions.fill(.5);angles=[0,0,0];edit('none');
    }
    licLayer.onFrame(f);
    frame=f;syncSeeds(list);syncPlane();
  }
  function syncSeeds(list){
    seeds=list;$('planeSnap').disabled=!seeds.length;
    extensions.onSeeds(list);
  }
  function init(addPoint,post){
    place=addPoint;licLayer.init(post);
    for(let i=0;i<3;i++){
      const a=node('input');a.type='number';a.id='cutAngle'+i;a.step='any';a.value='0';
      a.setAttribute('aria-label','绕 '+'XYZ'[i]+' 轴旋转');
      a.onchange=()=>{if(Number.isFinite(a.valueAsNumber))angles[i]=a.valueAsNumber%360;syncPlane();refresh();};
      const label=node('label','','XYZ'[i]);label.append(a);$('cutAngles').append(label);
    }
    document.querySelectorAll('[data-cut]').forEach(b=>b.onclick=()=>edit(b.dataset.cut));
    $('cutReset').onclick=()=>{positions.fill(.5);angles=[0,0,0];syncPlane();refresh();};
    $('seedPlane').onchange=()=>{
      angles=[0,0,0];
      if(!planeActive()){edit('none');$('licShow').checked=false;licLayer.settings();}
      syncPlane();refresh();
    };
    let slide;
    $('planeSlider').oninput=()=>{
      positions[axis()]=+$('planeSlider').value/1000;
      syncPlane();clearTimeout(slide);
      if(flowRenderer.active())refresh();else slide=setTimeout(refresh,90);
    };
    $('planeSlider').onchange=()=>{clearTimeout(slide);refresh();};
    $('planeValue').onchange=()=>movePlane($('planeValue').valueAsNumber);
    $('planeSnap').onclick=()=>{if(selected())transform({center:selected()});};
    $('planeFace').onclick=()=>flowRenderer.active()&&section()?flowRenderer.face(section()):document.querySelector('[data-camera="'+['yz','xz','xy'][axis()]+'"]').click();
    $('plot').addEventListener('pointerdown',e=>{
      down=e.button===0&&e.target.tagName==='CANVAS'?[e.clientX,e.clientY]:null;
    },true);
    $('plot').addEventListener('pointerup',e=>{
      if(down&&e.button===0&&Math.hypot(e.clientX-down[0],e.clientY-down[1])<5){
        try{click(e);}catch(err){$('seedXYZ').textContent=err.message;}
      }
      down=null;
    },true);
  }
  function restore(saved,inputs){
    const vector=a=>Array.isArray(a)&&a.length===3&&a.every(Number.isFinite);
    angles=vector(saved?.angles)?saved.angles.slice():positions.map((_,i)=>Number(inputs?.['cutAngle'+i])||0);
    if(vector(saved?.positions))positions.splice(0,3,...saved.positions.map(x=>Math.max(0,Math.min(1,x))));
    else if(planeActive()&&!flat())positions[axis()]=Number(inputs?.planeSlider??500)/1000;
    licLayer.settings();syncPlane();
  }
  return {snapshot:()=>({positions:[...positions],angles:[...angles]}),init,syncSeeds,changeFrame,syncPlane,slice,align,section,restore,active:planeActive,draw};
})();
