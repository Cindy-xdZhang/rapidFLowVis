'use strict';
const flowLab = (() => {
  const defaults = {
    domain:{color:'#457c96',width:2,alpha:42},
    curves:{color:'#007c81',width:4,alpha:93},
    glyphs:{color:'#3264b1',width:2,alpha:92},
    core:{color:'#d14549',width:5,alpha:100},
    surface:{color:'#4c98cd',width:1,alpha:22},
    seeds:{color:'#ed9824',width:7,alpha:100}
  };
  const fresh=k=>({...defaults[k],attr:'solid',palette:'parula',lo:'',hi:''});
  const styles=Object.fromEntries(Object.keys(defaults).map(k=>[k,fresh(k)]));
  const groups=new Map();
  let sampled=new WeakMap(),samples=new AbortController(),scalarCache=new WeakMap();
  let integrations=new WeakMap();
  let palettes={parula:['#363799','#169ed0','#42b77a','#ffe12a']};
  let frame=null, seeds=[], curves=[], mode='stream', generation=0, timer, inflight, rightDown;
  const steps={stream:'',path:''};
  const curvesField=()=>vectorFields.selected($('curveSource'));
  const glyphField=()=>vectorFields.selected($('glyphSource'));
  const derived=()=>curvesField().source!=='raw';
  const fieldName=()=>curvesField().label;
  function integrationLabels(){
    const path=mode==='path', adaptive=$('curveMethod').value==='rk45';
    $('stepTitle').textContent=(adaptive?'最大':'固定')+(path?'时间步长':'弧长步长');
    $('curveStep').placeholder=path?'自动 Δt / 12':'自动 0.65 h';
    const info=[adaptive?'RK45 按误差缩步':'固定步长，末步按需截短'];
    if($('flowDirection').value==='both')info.push('双向各半弧长');
    if(derived()){
      info.push(fieldName()+' · 缺帧自动补算');
      if(path)info.push('逐帧瞬时场插值，不含随动坐标变换');
      if(frame?.flow==='halfcylinderRe640')info.push('采用原始高分辨率网格重建');
    }
    $('curveHelp').textContent=info.join(' · ');
    const f=entity()==='glyphs'?glyphField():isCurve(entity())?curvesField():vectorFields.active();
    const v=f.symbol;
    const labels={speed:'速度大小 |'+v+'|',u:v+' 分量 X',v:v+' 分量 Y',w:v+' 分量 Z'};
    for(const option of $('styleAttr').options)if(labels[option.value])option.textContent=labels[option.value];
  }
  const entity=()=>$('styleEntity').value;
  const style=()=>styles[entity()];
  const repaint=()=>renderMain().catch(report);
  const glyphs=vectorGlyphs.create(post,repaint,integrationLabels,()=>({
    seeds,curves,domain:domainLines,curveField:curvesField(),path:mode==='path',busy:!!domainJob
  }),useGlyphPoints);
  let dragTimer;
  // Keep numeric feedback synchronous, but coalesce continuous slider events.
  function deferredPaint(){
    if(flowRenderer.active()){repaint();return;}
    clearTimeout(dragTimer);
    dragTimer=setTimeout(repaint,90);
  }
  function commitPaint(){
    clearTimeout(dragTimer);
    repaint();
  }
  const last=(s)=>s[s.length-1];
  const numeric=(id,lo,hi,integer=false)=>{
    const v=$(id).valueAsNumber;
    if(!Number.isFinite(v)||v<lo||v>hi||(integer&&!Number.isInteger(v)))
      throw Error('请输入 '+lo+' 到 '+hi+' 之间的'+(integer?'整数':'数值'));
    return v;
  };
  function note(id,text,error=false){
    $(id).textContent=text;$(id).dataset.error=String(error);
  }
  async function post(route,points,options={},signal,onPending){
    const columns=route==='sample'&&points instanceof Blob;
    const params={
      method:'POST',headers:{'X-Task6-Editor-Token':state.manifest.editor_token,Accept:flowArrays.mime,
        ...(columns?{'Content-Type':points.type,'X-Coreline-Frame':encodeURIComponent(frame.key),
          'X-RapidFlow-Field':encodeURIComponent(JSON.stringify(options))}:{'Content-Type':'application/json'})},
      body:columns?points:JSON.stringify({key:frame.key,points,...options}),signal
    };
    const started=Date.now();
    for(;;){
      const response=await fetch('/api/flow/'+route,params);
      const result=await flowArrays.read(response);
      if(!response.ok)throw Error(result.error||'采样请求失败');
      if(!result.pending)return result;
      if(signal?.aborted)throw new DOMException('已取消','AbortError');
      const progress=result.pending+' · '+Math.round((Date.now()-started)/1000)+' s';
      if(onPending)onPending(progress);
      else note(route==='domain'?'domainStatus':'flowResult',progress);
      await new Promise(resolve=>setTimeout(resolve,2200));
    }
  }
  function controls(){
    const labels=!!extensions.labels;
    $('goPV').hidden=!labels;
    $('ivdReload').textContent=labels?'用标注值':'恢复默认';
    $('ivdReload').title=labels?'预览本帧当前标注阈值':'恢复数据源默认阈值';
    const opt=$('styleEntity').querySelector('[value=core]');
    opt.disabled=opt.hidden=!labels;
    if(!labels&&entity()==='core'){$('styleEntity').value='curves';sync();}
    if(!labels)for(const id of ['legendRaw','legendPV'])$(id).hidden=true;
    $('dot-core').parentElement.hidden=!extensions.labels?.visible();
    $('seedStat').textContent=seeds.length+' 个种子';
    const selected=labels&&!!state.frame&&state.core>=0;
    $('seedBatch').hidden=!selected;
    $('focusPicked').hidden=$('clearPicked').hidden=!selected;
    if(selected)$('seedCore').textContent='沿核线 '+state.frame.ui_core_ids[state.core]+' 及附近播种';
    $('seedCount').textContent=seeds.length+' / 64';
    $('seedClear').disabled=$('seedUndo').disabled=!seeds.length;
    $('seedCore').disabled=seeds.length>=64;
    $('modePath').disabled=!!frame?.steady;
    $('modePath').title=frame?.steady?'稳态数据没有时间序列':'在原始速度快照间按物理时间插值';
    $('modeStream').setAttribute('aria-pressed',String(mode==='stream'));
    $('modePath').setAttribute('aria-pressed',String(mode==='path'));
    $('intervalLabel').hidden=mode!=='path';
    integrationLabels();
  }
  function coordinates(source='最近'){
    note('seedXYZ',seeds.length?source+' · '+last(seeds).map(x=>x.toFixed(4)).join(', '):'等待拾取');
  }
  function onFrame(f){
    const changed=frame?.key!==f.key;
    frame=f;
    invalidateSamples();
    if(!changed){planes.changeFrame(f,seeds);controls();glyphs.onFrame(f);return;}
    batchIndex=0;domainPoints=null;clearDomain();
    // Keep only the seed coordinates of inactive frames, never their dense trajectories.
    integrations=new WeakMap();
    seeds=groups.get(f.key)||[];
    planes.changeFrame(f,seeds);
    if(f.steady)mode='stream';
    $('curveStep').value=steps[mode];
    $('curveLength').value=Number((80*f.h).toPrecision(5));
    $('curveLength').max=10000;
    coordinates();controls();compute(false);glyphs.onFrame(f);
  }
  let domainLines=[],domainJob=null,batchIndex=0,domainPoints=null;
  const isCurve=k=>k==='curves'||k==='domain';
  function params(){
    return {mode,...curvesField().query,direction:$('flowDirection').value,
      method:$('curveMethod').value,
      step:$('curveStep').value===''?null:numeric('curveStep',1e-8,10000),
      length:numeric('curveLength',.000001,10000),
      intervals:mode==='path'?numeric('curveIntervals',1,16,true):1};
  }
  function domainControls(){
    $('generateStreams').textContent=domainJob?'取消生成':domainPoints?'用这批点重新积分':'按当前长度生成';
    $('domainProgress').hidden=!domainJob;
    $('prevBatch').disabled=!!domainJob||batchIndex===0;
    $('nextBatch').disabled=!!domainJob||batchIndex>=100000;
    $('batchNumber').textContent='第 '+(batchIndex+1)+' 批';
    $('domainCount').hidden=$('domainHint').hidden=$('domainBatch').hidden=!!domainPoints;
    $('domainFixed').hidden=$('domainCaptured').hidden=!domainPoints;
    if(domainPoints)$('domainCaptured').textContent='箭头取样 · '+fmt(domainPoints.length)+' 点';
    glyphs.syncTransfer();
  }
  function clearDomain(reason=''){
    domainJob?.abort();domainJob=null;domainLines=[];
    domainControls();note('domainStatus',reason);
  }
  function adjust(){
    if(domainJob||domainLines.length)clearDomain('积分设置已更改，请重新生成全域曲线。');
    compute();
  }
  async function generate(delta=0,points=domainPoints){
    if(domainJob){clearDomain('已取消本批计算');repaint();return;}
    if(frame!==state.frame||!frame)return;
    const ctrl=new AbortController();
    const count=points?.length??Number($('lineCount').value), progress=$('domainProgress');
    const hadDomain=domainLines.length;
    domainJob=ctrl;batchIndex+=delta;domainLines=[];domainPoints=points;domainControls();
    progress.max=count;progress.value=0;
    $('showDomain').checked=true;
    if(hadDomain)repaint();
    try{
      const opts=params(),lines=[];
      let offset=0,clipped=false,sampled=false;
      while(offset<count){
        note('domainStatus',fieldName()+' · 正在积分 '+fmt(offset)+' / '+fmt(count));
        const query={...opts,count,batch:batchIndex,offset};
        if(points)query.seeding='explicit';
        const r=await post('domain',points?.slice(offset,offset+400)||[],query,ctrl.signal);
        if(domainJob!==ctrl||state.frame!==frame)return;
        vectorFields.ready(curvesField().group);
        if(!r.lines?.length)throw Error('全域播种没有返回采样结果');
        lines.push(...r.lines.filter(line=>line.length>1));
        offset+=r.lines.length;progress.value=offset;
        clipped||=r.clipped;sampled||=r.sampled;
      }
      domainLines=lines;
      note('domainStatus',fieldName()+' · '+fmt(lines.length)+' / '+fmt(count)+' 条'+
        (mode==='path'?'迹线':'流线')+' · 总弧长上限 '+opts.length+
        (sampled?' · 显示已抽稀':'')+(clipped?' · 部分达到时间或步数上限':'')+
        (lines.length<count?' · 部分停滞或出界':''),!lines.length);
      repaint();
    }catch(e){
      if(domainJob===ctrl&&e.name!=='AbortError')note('domainStatus',e.message,true);
    }finally{
      if(domainJob===ctrl){domainJob=null;domainControls();}
    }
  }
  function seedTab(domain){
    $('seedInteractive').setAttribute('aria-pressed',String(!domain));
    $('seedDomain').setAttribute('aria-pressed',String(domain));
    $('interactiveSeeds').hidden=domain;$('domainSeeds').hidden=!domain;
    $('flowResult').hidden=domain;
    if(isCurve(entity()))$('styleEntity').value=domain?'domain':'curves';
    planes.syncPlane();sync();if(state.frame)repaint();
  }
  function compute(draw=true){
    integrationLabels();
    const serial=++generation;
    clearTimeout(timer);
    inflight?.abort();
    curves=[];
    if(draw&&state.frame)repaint();
    if(!seeds.length){
      note('flowResult',frame?.steady?'原始速度 v · 稳态场，仅支持流线':fieldName()+' · 播种后自动积分');
      return;
    }
    note('flowResult','正在读取'+fieldName()+' 并积分…');
    timer=setTimeout(async()=>{
      try{
        const opts=params();
        // Reuse trajectories by seed identity. Removing a point or changing
        // appearance should not reread multiple velocity snapshots.
        const key=JSON.stringify(opts), batch=seeds;
        const missing=batch.filter(p=>integrations.get(p)?.key!==key);
        if(missing.length){
          inflight=new AbortController();
          const result=await post('integrate',missing,opts,inflight.signal);
          if(generation!==serial)return;
          vectorFields.ready(curvesField().group);
          missing.forEach((p,i)=>integrations.set(p,{key,line:result.lines[i],clipped:result.clipped,step:result.step}));
        }
        if(generation!==serial||frame!==state.frame)return;
        curves=batch.map(p=>integrations.get(p).line).filter(line=>line.length>1);
        const clipped=batch.some(p=>integrations.get(p).clipped);
        const active=curves.length;
        const times=curves.flatMap(line=>[line[0][6],last(line)[6]]);
        const range=mode==='path'&&times.length?' · t = '+num(Math.min(...times))+' → '+num(Math.max(...times)):'';
        note('flowResult',fieldName()+' · '+active+' / '+seeds.length+' 条'+range+
          ' · '+(opts.method==='rk45'?'步长上限 ':'步长 ')+num(integrations.get(batch[0]).step)+
          (clipped?' · 已达时间或步数上限':'')+(active<seeds.length?' · 部分种子停滞或出界':''),!active);
        repaint();
      }catch(e){if(generation===serial&&e.name!=='AbortError')note('flowResult',e.message,true);}
    },65);
  }
  function update(list,source){
    if(list.length>64){note('seedXYZ','每帧最多 64 粒，请减少数量',true);return;}
    seeds=list;groups.set(frame.key,seeds);planes.syncSeeds(seeds);controls();coordinates(source);compute();
    glyphs.syncTransfer();
  }
  function useGlyphPoints(action,points){
    // Copy only the coordinates. Changing the glyph controls later must not
    // move a user's existing seeds, or change an in-progress integration.
    const batch=points.map(p=>p.slice(0,3));
    const domain=action==='Integrate';
    seedTab(domain);
    if(domain)generate(0,batch);
    else update(action==='Append'?[...seeds,...batch]:batch,'矢量箭头');
    $(domain?'domainSeeds':'interactiveSeeds').scrollIntoView({block:'nearest',inline:'nearest'});
  }
  function batch(){
    if(state.core<0||!frame||state.frame!==frame)return;
    try{
      const count=numeric('batchSize',1,64,true),radius=numeric('batchRadius',0,50)*frame.h;
      const extra=SeedGeometry.along(frame.corelines[state.core],count,radius,frame.bounds_xyz);
      if(!extra.length)throw Error('核线位于数据域外');
      update([...seeds,...extra],'核线 '+frame.ui_core_ids[state.core]);
    }catch(e){note('seedXYZ',e.message,true);}
  }
  function pick(e){
    if(!frame||frame!==state.frame||mainFrame!==frame||state.editBusy)return;
    try{
      const ray=SeedGeometry.unproject(e.clientX,e.clientY,flowRenderer.projection());
      const bounds=state.focusBounds||frame.bounds_xyz;
      let hit=null,source='等值面';
      if(!e.shiftKey&&extensions.labels?.visible()&&styles.core.alpha>0){
        hit=SeedGeometry.pickLines(ray,frame.corelines,bounds,Math.max(6,styles.core.width/2+2));
        if(hit)source='核线 '+frame.ui_core_ids[hit.index];
      }
      if(!hit&&!e.shiftKey){
        hit=extensions.labels?.rawHit(ray,bounds);
        if(hit)source='VTK #'+hit.index;
      }
      if(!hit&&$('showIvd').checked&&styles.surface.alpha>0&&ivdView?.key===frame.key)
        hit=SeedGeometry.pickMesh(ray,ivdView.surface,bounds);
      if(!hit)throw Error('未命中可见核线或等值面');
      update([...seeds,hit.p],source);
    }catch(err){note('seedXYZ',err.message,true);}
  }

  // Sample all components once per geometry. Curves already carry time-dependent samples.
  function getVectors(ref,points,columns){
    if(!sampled.has(ref)){
      const record={pending:true};
      sampled.set(ref,record);
      const key=frame.key;
      const xyz=columns?new Blob([columns.x,columns.y,columns.z],{type:'application/x-coreline-xyz'}):points;
      const signal=samples.signal;
      post('sample',xyz,vectorFields.active().query,signal,text=>{
        record.message=text;
        if(!signal.aborted&&frame.key===key)repaint();
      }).then(r=>record.data=r.vectors).catch(e=>record.error=e.message)
        .finally(()=>{record.pending=false;if(!signal.aborted&&frame.key===key)repaint();});
    }
    return sampled.get(ref);
  }
  const scales=new WeakMap();
  function scaleFor(s){
    const colors=palettes[s.palette]||Object.values(palettes)[0];
    if(!scales.has(colors))scales.set(colors,colors.map((color,i)=>[i/(colors.length-1),color]));
    return scales.get(colors);
  }
  const geometryCache=new WeakMap();
  function mapping(k,points,ref,columns,vectors,times){
    const s=styles[k],active=k===entity();
    if(active){
      note('mapStatus','');
      $('scaleLo').textContent=$('scaleHi').textContent='—';
    }
    if(!points.length||s.attr==='solid'){
      if(active&&s.attr!=='solid')note('mapStatus','当前图层暂无几何数据');
      return null;
    }
    const component=['u','v','w'].indexOf(s.attr),coord=['x','y','z'].indexOf(s.attr);
    let cached=scalarCache.get(ref);
    if(!cached||cached.attr!==s.attr){
      let values;
      if(coord!==-1)values=columns?columns[s.attr]:points.map(p=>p[coord]);
      else if(s.attr==='time')values=times??points.map(p=>p[6]??frame.time);
      else{
        const record=vectors?{data:vectors}:isCurve(k)?{data:points}:getVectors(ref,points,columns);
        if(!record.data){
          if(active)note('mapStatus',record.error||record.message||'正在采样 '+vectorFields.active().label+'…',!!record.error);
          return null;
        }
        const offset=isCurve(k)?3:0;
        values=record.data.map(v=>component<0?Math.hypot(v[offset],v[offset+1],v[offset+2]):v[offset+component]);
      }
      let lo=Infinity,hi=-Infinity;
      for(const x of values){lo=Math.min(lo,x);hi=Math.max(hi,x);}
      cached={attr:s.attr,values,lo,hi};
      scalarCache.set(ref,cached);
    }
    let {lo,hi,values}=cached;
    if(s.lo!=='')lo=Number(s.lo);
    if(s.hi!=='')hi=Number(s.hi);
    if(!(lo<=hi)||!Number.isFinite(lo+hi)){
      if(active)note('mapStatus','请检查范围，下限不能高于上限',true);
      return null;
    }
    if(active){
      $('scaleLo').textContent=num(lo);$('scaleHi').textContent=num(hi);
      if(k==='surface'&&!$('showIvd').checked)note('mapStatus','请勾选 IVD 半透明等值面');
    }
    const pad=lo===hi?Math.max(1e-8,Math.abs(lo)*1e-5):0;
    return {values,cmin:lo-pad,cmax:hi+pad,cauto:false,colorscale:scaleFor(s),showscale:false};
  }

  function paintLine(trace,lines,k,samples){
    const cached=geometryCache.get(lines);
    const s=styles[k];
    const points=s.attr==='solid'?[]:samples?.points??(cached?(cached.flat??=lines.flat()):lines.flat());
    const map=mapping(k,points,lines,null,samples?.vectors,samples?.times);
    trace.line.width=s.width;trace.opacity=s.alpha/100;trace.line.color=s.color;
    if(map){
      const {values,...options}=map;
      let i=0;
      const scalars=scalarCache.get(lines);
      scalars.colors??=samples?samples.owners.map(id=>id===null?null:values[id]):
        trace.x.map(x=>x===null?null:values[i++]);
      Object.assign(trace.line,options,{color:scalars.colors});
    }
  }
  function curveTrace(lines,k,name,samples){
    if(!geometryCache.has(lines)){
      const s=styles[k];
      geometryCache.set(lines,{base:lineTrace(lines,s.color,s.width,name)});
    }
    const trace={...geometryCache.get(lines).base,line:{}};
    paintLine(trace,lines,k,samples);
    return trace;
  }
  // One shaded triangular mesh for all seed spheres, scaled in domain units.
  // The sphere center, not each vertex on its skin, determines its color.
  let sphereCache;
  function balls(){
    const s=styles.seeds,map=mapping('seeds',seeds,seeds);
    if(frame.dimension===2){
      const points=markerTrace(seeds,s.color,s.width,'种子');
      if(map){
        const {values,...options}=map;
        Object.assign(points.marker,options,{color:values});
      }
      return {...points,uid:'planar-seeds',visible:$('seedVisible').checked,opacity:s.alpha/100};
    }
    const mesh={type:'mesh3d',uid:'seed-points',name:'种子',hoverinfo:'skip',
      visible:$('seedVisible').checked&&seeds.length>0,opacity:s.alpha/100,
      x:[],y:[],z:[],i:[],j:[],k:[],showlegend:false,flatshading:false,
      lighting:{ambient:.53,diffuse:.82,specular:.42,roughness:.38}};
    if(map){
      const {values,...options}=map;
      Object.assign(mesh,options,{intensity:[],intensitymode:'vertex'});
    }else mesh.color=s.color;
    if(!seeds.length){sphereCache=null;return mesh;}
    const size=Math.max(...(state.focusBounds||frame.bounds_xyz).map(([a,b])=>b-a));
    const radius=.00075*s.width*size, rings=10, sides=16;
    if(sphereCache?.seeds===seeds&&sphereCache.radius===radius){
      Object.assign(mesh,sphereCache.geometry);
      if(map){
        if(sphereCache.values!==map.values){
          sphereCache.values=map.values;
          sphereCache.intensity=map.values.flatMap(x=>Array((rings+1)*sides).fill(x));
        }
        mesh.intensity=sphereCache.intensity;
      }
      return mesh;
    }
    const face=(a,b,c)=>{mesh.i.push(a);mesh.j.push(b);mesh.k.push(c);};
    seeds.forEach(([x,y,z],index)=>{
      const start=mesh.x.length;
      for(let r=0;r<=rings;r++){
        const phi=Math.PI*r/rings,rad=radius*Math.sin(phi);
        for(let j=0;j<sides;j++){
          const theta=2*Math.PI*j/sides;
          mesh.x.push(x+rad*Math.cos(theta));
          mesh.y.push(y+rad*Math.sin(theta));
          mesh.z.push(z+radius*Math.cos(phi));
          if(map)mesh.intensity.push(map.values[index]);
          if(r===rings)continue;
          const a=start+r*sides+j,b=start+r*sides+(j+1)%sides;
          if(r>0)face(a,a+sides,b);
          if(r<rings-1)face(b,a+sides,b+sides);
        }
      }
    });
    const {x,y,z,i,j,k,intensity}=mesh;
    sphereCache={seeds,radius,geometry:{x,y,z,i,j,k},values:map?.values,intensity};
    return mesh;
  }
  function decorate(traces){
    if(!frame||frame!==state.frame)return;
    const core=traces.find(t=>t.uid==='core');
    if(core)paintLine(core,frame.corelines,'core');
    else if(entity()==='core')mapping('core',[],frame);
    const mesh=traces.find(t=>t.uid==='ivd-surface');
    if(mesh){
      const s=styles.surface;
      mesh.opacity=s.alpha/100;mesh.color=s.color;
      const surface=s.attr!=='solid'&&mesh.visible?ivdView?.surface:null;
      const columns=surface?.columns.x instanceof Float64Array?surface.columns:null;
      const map=mapping('surface',columns?.x||surface?.points||[],surface,columns);
      if(map){
        const {values,...options}=map;
        delete mesh.color;
        Object.assign(mesh,options,{intensity:values,intensitymode:'vertex'});
      }
    }
    const trace=curveTrace(curves,'curves','积分曲线');
    trace.visible=$('curveVisible').checked&&curves.length>0;
    trace.uid='seed-curves';
    traces.push(trace);
    const domain=curveTrace(domainLines,'domain','全域曲线');
    domain.visible=$('showDomain').checked&&domainLines.length>0;
    domain.uid='domain-curves';
    traces.push(domain);
    const layer=glyphs.layer(),symbol=glyphField().symbol;
    const glyphLegend=$('dot-glyphs').parentElement;
    glyphLegend.hidden=!layer?.lines.length;
    if(layer){
      const name='矢量箭头 '+symbol;
      const arrows=curveTrace(layer.lines,'glyphs',name,layer);
      arrows.uid='vector-glyphs';traces.push(arrows);
      glyphLegend.lastChild.textContent=name;
    }else if(entity()==='glyphs'){
      mapping('glyphs',[],frame);
      if(!$('showGlyphs').checked)note('mapStatus','请先开启矢量箭头');
    }
    for(const [key,enabled] of [['surface',mesh?.visible],['curves',trace.visible],
                                ['domain',domain.visible],['seeds',seeds.length&&$('seedVisible').checked]]){
      $('dot-'+key).parentElement.hidden=!enabled;
    }
    traces.push(balls());
    planes.draw(traces);
  }

  function sync(){
    integrationLabels();
    const s=style(),solid=s.attr==='solid',k=entity();
    $('styleAttr').querySelector('[value=time]').disabled=!isCurve(k)&&k!=='glyphs';
    $('styleAttr').value=s.attr;
    $('styleColor').value=s.color;$('styleColor').hidden=!solid;
    $('stylePalette').hidden=$('scaleInfo').hidden=solid;
    $('stylePalette').value=s.palette;
    $('colorRamp').style.background='linear-gradient(to right,'+scaleFor(s).map(pair=>pair[1]).join(',')+')';
    $('sizeRow').hidden=k==='surface';
    $('sizeName').textContent=k==='seeds'?(frame?.dimension===2?'点径':'球径'):'线宽';
    $('styleWidth').value=s.width;
    $('sizeOut').value=k==='seeds'&&frame?.dimension!==2?(s.width*.15).toFixed(2)+'%':s.width+' px';
    $('sizeRow').title=k==='seeds'&&frame?.dimension!==2?'相对当前物理范围最长边的直径':'像素';
    $('styleAlpha').value=s.alpha;$('alphaOut').value=s.alpha+'%';
    $('rangeLo').value=s.lo;$('rangeHi').value=s.hi;
    $('ivdOpacity').value=styles.surface.alpha;
    $('isoAlpha').value=styles.surface.alpha+'%';
    for(const key of Object.keys(styles)){
      const dot=$('dot-'+key),item=styles[key];
      dot.style.background=item.attr==='solid'?item.color:'linear-gradient(to right,'+scaleFor(item).map(p=>p[1]).join(',')+')';
    }
  }

  function init(){
    const card=$('plot').closest('section');
    glyphs.init();
    planes.init((p,source)=>update([...seeds,p],source),post);
    const legend=card.querySelector('.legend');
    legend.replaceChildren();
    for(const [k,name] of Object.entries({core:'当前标注',surface:'IVD',glyphs:'矢量箭头',curves:'交互曲线',domain:'全域曲线',seeds:'种子'})){
      const layer=document.createElement('button'),dot=document.createElement('i');
      layer.className='layer-link';
      layer.title='设置'+name+'的视觉映射';
      layer.onclick=()=>{
        docks.show('flow');
        $('styleEntity').value=k;sync();repaint();
        $('styleEntity').closest('.ft-section').scrollIntoView({block:'nearest'});
        $('styleEntity').focus({preventScroll:true});
      };
      dot.className='ft-dot';dot.id='dot-'+k;layer.append(dot,name);legend.append(layer);
    }
    for(const [id,name,color] of [['legendRaw','VTK 原始','#7844b5'],['legendPV','PV 候选','#00a651']]){
      const span=document.createElement('span'),dot=document.createElement('i');
      span.id=id;span.hidden=true;dot.className='ft-dot';dot.style.background=color;
      span.append(dot,name);legend.append(span);
    }
    const actions=document.createElement('span');
    actions.innerHTML='<button id="focusPicked" hidden>聚焦所选</button> <button id="clearPicked" hidden>取消选择</button>';
    legend.append(actions);
    $('focusPicked').onclick=()=>extensions.labels?.focus();
    $('clearPicked').onclick=()=>extensions.labels?.clear();
    $('goPV').onclick=()=>extensions.labels?.openTrace();
    $('seedInteractive').onclick=()=>seedTab(false);
    $('seedDomain').onclick=()=>seedTab(true);
    $('generateStreams').onclick=()=>generate();
    $('nextBatch').onclick=()=>generate(1);
    $('prevBatch').onclick=()=>generate(-1);
    $('showDomain').onchange=repaint;
    $('lineCount').onchange=$('domainReset').onclick=()=>{batchIndex=0;domainPoints=null;clearDomain();repaint();};
    $('plot').addEventListener('contextmenu',e=>e.preventDefault(),true);
    $('plot').addEventListener('pointerdown',e=>{
      rightDown=e.button===2&&e.target.tagName==='CANVAS'?[e.clientX,e.clientY]:null;
    },true);
    $('plot').addEventListener('pointerup',e=>{
      if(rightDown&&e.button===2&&Math.hypot(e.clientX-rightDown[0],e.clientY-rightDown[1])<5){
        e.stopImmediatePropagation();pick(e);
      }
      rightDown=null;
    },true);
    $('seedCore').onclick=batch;
    $('seedUndo').onclick=()=>update(seeds.slice(0,-1));
    $('seedClear').onclick=()=>update([]);
    $('seedVisible').onchange=$('curveVisible').onchange=repaint;
    for(const [id,key] of [['modeStream','stream'],['modePath','path']]){
      $(id).onclick=()=>{if(mode===key)return;mode=key;$('curveStep').value=steps[mode];controls();adjust();};
    }
    $('curveStep').onchange=()=>{steps[mode]=$('curveStep').value;adjust();};
    for(const id of ['flowDirection','curveLength','curveIntervals','curveMethod'])$(id).onchange=adjust;
    $('curveSource').onchange=()=>{
      const refresh=$('showDomain').checked&&(domainJob||domainLines.length);
      adjust();
      if(refresh)generate();
    };
    $('styleEntity').onchange=()=>{sync();repaint();};
    $('styleReset').onclick=()=>{styles[entity()]=fresh(entity());sync();repaint();};
    for(const [id,key] of Object.entries({styleAttr:'attr',stylePalette:'palette',styleColor:'color',
      styleWidth:'width',styleAlpha:'alpha',rangeLo:'lo',rangeHi:'hi'})){
      const input=$(id);
      input[input.type==='number'?'onchange':'oninput']=()=>{
        style()[key]=input.type==='range'?+input.value:input.value;
        sync();
        if(input.type==='range'||input.type==='color')deferredPaint();else repaint();
      };
      if(input.type==='range'||input.type==='color')input.onchange=commitPaint;
    }
    $('ivdOpacity').min=0;$('ivdOpacity').max=100;
    $('ivdOpacity').oninput=()=>{styles.surface.alpha=+$('ivdOpacity').value;sync();deferredPaint();};
    $('ivdOpacity').onchange=commitPaint;
    $('stylePalette').add(new Option('parula','parula'));
    sync();controls();
    data('flow/palettes').then(list=>{
      if(Object.keys(list).length){
        palettes=list;
        const names=Object.keys(list);
        $('stylePalette').replaceChildren(...names.map(name=>new Option(name,name)));
        for(const item of Object.values(styles))if(!list[item.palette])item.palette=names[0];
        sync();repaint();
      }
    }).catch(report);
  }
  function snapshot(){
    return {seeds,mode,styles,plane:planes.snapshot(),domain:!$('domainSeeds').hidden,inputs:Object.fromEntries([...$('flowTools').querySelectorAll('select,input')]
      .filter(e=>e.id&&e.id!=='observerMethod'&&!e.dataset.fieldBinding).map(e=>[e.id,e.type==='checkbox'?e.checked:e.value]))};
  }
  function restore(saved){
    if(!saved)return;
    domainPoints=null;clearDomain();
    for(const e of $('flowTools').querySelectorAll('select,input')){
      if(e.id==='observerMethod'||e.dataset.fieldBinding)continue;
      const val=saved.inputs?.[e.id];
      if(e.type==='checkbox'&&typeof val==='boolean')e.checked=val;
      if(typeof val!=='string')continue;
      if(e.options&&![...e.options].some(o=>o.value===val&&!o.disabled))continue;
      e.value=val;
    }
    for(const [key,s] of Object.entries(styles)){
      const v=saved.styles?.[key];
      if(!v)continue;
      if(/^#[a-f0-9]{6}$/i.test(v.color))s.color=v.color;
      if([...$('styleAttr').options].some(o=>o.value===v.attr))s.attr=v.attr;
      if(Object.hasOwn(palettes,v.palette))s.palette=v.palette;
      if(v.width>=1&&v.width<=30)s.width=+v.width;
      if(v.alpha>=0&&v.alpha<=100)s.alpha=+v.alpha;
      for(const k of ['lo','hi'])if(Number.isFinite(+v[k]))s[k]=String(v[k]);
    }
    if(saved.inputs?.glyphDensity&&!saved.inputs.glyphMode){
      // Previous slice controls counted intervals on the longest edge.
      $('glyphMode').value='slice';$('glyphPattern').value='grid';
      $('glyphDensity').value=Number(saved.inputs.glyphDensity)+1;
      $('glyphAspect').checked=true;
    }
    mode=saved.mode==='path'&&!frame.steady?'path':'stream';
    steps[mode]=$('curveStep').value;
    seedTab(saved.domain===true);
    const points=Array.isArray(saved.seeds)?saved.seeds.slice(0,64).filter(p=>Array.isArray(p)&&
      p.length===3&&p.every(Number.isFinite)&&SeedGeometry.inside(p,frame.bounds_xyz)):[];
    planes.restore(saved.plane,saved.inputs);update(points,'工作区');
    glyphs.onFrame(frame);
  }
  function invalidateSamples(){
    samples.abort();samples=new AbortController();
    sampled=new WeakMap();scalarCache=new WeakMap();
  }
  function relabel(id,oldLabel,label){
    const targets=id==='glyphSource'?['glyphStatus']:id==='curveSource'?['flowResult','domainStatus']:[];
    for(const target of targets){
      const el=$(target);
      el.textContent=el.textContent.replace(oldLabel,()=>label);
    }
    if(targets.length)integrationLabels();
  }
  function activeFieldChanged(){
    invalidateSamples();integrationLabels();repaint();
  }
  return {init,onFrame,decorate,controls,snapshot,restore,activeFieldChanged,relabel,getSeeds:()=>seeds,coreVisible:()=>styles.core.alpha>0};
})();
