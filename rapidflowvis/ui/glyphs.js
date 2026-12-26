'use strict';
// Built-in vector layer. Field providers need no knowledge of rendering or seeds.
const vectorGlyphs=(()=>{
  const sampling=typeof module==='undefined'?glyphSampling:require('./glyph-sampling.js');
  function grid(bounds,axis,fraction,density){
    if(!Number.isInteger(axis)||axis<0||axis>2||!(fraction>=0&&fraction<=1))
      throw Error('无效的切片位置');
    if(!Number.isInteger(density)||density<4||density>48)
      throw Error('长边采样间隔数应为 4 到 48 的整数');
    return sampling.generate(bounds,{axis,fraction,n:density+1,pattern:'grid',aspect:true});
  }

  function geometry({points,vectors,step,times},scale,mode,head=1){
    if(vectors.length!==points.length)throw Error('矢量采样数量与网格不一致');
    const lengths=vectors.map(v=>Math.hypot(...v));
    const max=Math.max(...lengths);
    if(!Number.isFinite(max))throw Error('采样点含无效速度');
    const reference=mode==='p90'?([...lengths].sort((a,b)=>a-b)[Math.floor(.9*lengths.length)]||max):max;
    const lines=[],owners=[];
    // Color every segment by its original sample, including the arrowhead.
    function segment(i,a,b){
      lines.push([a,b]);
      owners.push(i,i,null); // lineTrace adds a null separator after each segment.
    }
    vectors.forEach((v,i)=>{
      const len=lengths[i];
      if(!len)return;
      const p=points[i],d=v.map(x=>x/len);
      const size=.85*step*scale*(mode==='unit'?1:Math.min(1,len/reference));
      const tip=p.map((x,j)=>x+size*d[j]);
      segment(i,p,tip);
      // Two perpendicular fins keep the head legible when orbiting the slice.
      const n=Math.abs(d[2])<.9?[d[1],-d[0],0]:[0,d[2],-d[1]];
      const width=.128*head/Math.hypot(...n);
      const b=[d[1]*n[2]-d[2]*n[1],d[2]*n[0]-d[0]*n[2],d[0]*n[1]-d[1]*n[0]];
      for(const side of [n,b])for(const sign of [-1,1])
        segment(i,tip,p.map((x,j)=>x+size*((1-.27*head)*d[j]+sign*width*side[j])));
    });
    return {lines,owners,points,vectors,max,reference,times};
  }

  function create(post,repaint,labels,scene,transfer){
    let frame,cache,layer,request,timer,gridInfo,gridLoad,samples,deps=[];
    const el=id=>$('glyph'+id);
    const visible=()=>$('showGlyphs').checked;
    const selected=()=>vectorFields.selected(el('Source'));
    const mode=()=>el('Mode').value;
    const pattern=()=>el('Pattern').value;
    const axis=()=>+el('Axis').value;
    const fraction=()=>el('Slice').valueAsNumber/100;
    const linked=()=>frame?.dimension!==2&&mode()==='slice'&&el('Link').checked&&planes.slice();
    function bounds(){
      const full=frame.bounds_xyz;
      if(!el('Focus').checked||!state.focusBounds)return full;
      // The camera pads focused curves, sometimes beyond the data domain.
      return full.map(([lo,hi],i)=>[Math.max(lo,state.focusBounds[i][0]),Math.min(hi,state.focusBounds[i][1])]);
    }
    const format=v=>String(+v.toPrecision(5));
    const curve=()=>['curves','domain'].includes(mode());
    const generated=()=>['slice','volume'].includes(mode());
    const quantity=()=>el(generated()?(pattern()==='grid'?'Density':'Count'):mode()==='native'?'Skip':'Stride');
    function status(text,error=false){
      el('Status').textContent=text;
      el('Status').dataset.error=String(error);
      el('Retry').hidden=!error;
    }
    function message(id,text){
      const node=el(id);
      node.textContent=text;node.hidden=!text;
    }
    function syncTransfer(){
      const {seeds,busy}=scene(),n=samples?.points?.length||0;
      const tooMany=n>64;
      el('Transfer').hidden=!(generated()||mode()==='native'||mode()==='core');
      el('Integrate').disabled=!n||busy;
      el('Replace').disabled=!n||tooMany;
      el('Append').disabled=!n||n+seeds.length>64;
      el('Append').title='向当前 '+seeds.length+' 个交互种子追加，最多 64 个';
      el('Replace').title='用这批点替换本帧交互种子，最多 64 个';
      message('TransferNote',el('Transfer').hidden||!n?'':tooMany?
        '交互种子上限 64 个，可直接积分全部 '+fmt(n)+' 点。':
        seeds.length?'本帧已有 '+seeds.length+' / 64 个交互种子。':'');
    }
    function syncControls(){
      const flat=frame.dimension===2;
      for(const o of el('Mode').options)if(['volume','core'].includes(o.value))o.hidden=o.disabled=flat;
      if(flat){
        if(['volume','core'].includes(mode()))el('Mode').value='slice';
        el('Axis').value='2';
      }
      const slice=mode()==='slice',native=mode()==='native',regular=pattern()==='grid';
      const strata=mode()==='volume'&&pattern()==='random';
      const q=quantity(),rate=el('Rate');
      el('LinkRow').hidden=!slice||!planes.slice();
      const plane=linked();
      if(plane){
        el('Axis').value=plane.axis;
        const [a,b]=bounds()[plane.axis];
        el('Slice').value=(plane.position-a)*100/(b-a);
      }
      el('Patterns').hidden=!generated();
      for(const b of el('Patterns').querySelectorAll('button'))
        b.setAttribute('aria-pressed',String(b.dataset.sampling===pattern()));
      el('Regular').hidden=!generated()||!regular;
      el('Shuffle').hidden=!generated()||regular;
      el('Strata').hidden=!strata;
      el('Position').hidden=!slice&&!(mode()==='volume'&&(regular||strata&&el('Stratified').checked));
      el('Face').hidden=el('Coordinate').hidden=el('Slice').hidden=!slice;
      el('Depth').hidden=slice;
      el('Depth').textContent='沿 '+'XYZ'[axis()]+' 轴分层';
      el('FocusRow').hidden=!state.focusBounds;
      const [lo,hi]=bounds()[axis()];
      el('AxisName').textContent='XYZ'[axis()];
      const coord=el('Coord');
      coord.min=lo;coord.max=hi;coord.value=+(lo+(hi-lo)*fraction()).toPrecision(8);
      const batch=+el('Batch').value;
      el('Prev').disabled=batch<=0;el('Next').disabled=batch>=100000;
      el('BatchLabel').textContent='第 '+fmt(batch+1)+' 批';
      el('Quantity').hidden=mode()==='seeds';
      const density=el('Density');
      density.max=sampling.maxDensity(!slice);
      el('Skip').max=gridInfo?Math.max(8,...gridInfo.shape):100000;
      for(const name of ['Count','Density','Skip','Stride'])el(name).hidden=el(name)!==q;
      el('QuantityName').textContent=generated()?(regular?
        el('Aspect').checked?'长边点数':'每轴点数':'总点数'):native?'网格步距':'顶点步距';
      // A quadratic slider provides fine control for small random batches.
      rate.max=q===el('Count')?1000:Math.min(+q.max,Math.max(128,+q.value));
      rate.value=q===el('Count')?Math.round(1000*Math.sqrt(q.valueAsNumber/sampling.limit)):q.value;
      rate.setAttribute('aria-valuetext',q.value);
      el('Layout').textContent='';
      el('AutoSkip').hidden=true;
      message('Hint','');
    }
    function drawArrows(){
      const scale=el('Scale').valueAsNumber,head=el('Head').valueAsNumber;
      el('ScaleOut').value=scale+'×';el('HeadOut').value=head+'×';
      if(!cache||!visible())return;
      const mapping=el('Mapping').value;
      layer=geometry(cache,scale,mapping,head);
      const summary=[fmt(layer.lines.length/5)+' 支','最大模长 '+format(layer.max)];
      if(mapping==='p90'&&layer.max)summary.push('截断 '+format(layer.reference));
      if(!layer.max)summary.push('速度全为零');
      if(selected().source!=='raw')summary.push(selected().label);
      if(cache.stage)summary.push(cache.stage);
      status(summary.join(' · '));
      repaint();
    }
    async function sample(signature,options,locations){
      const ctrl=request=new AbortController();
      try{
        const {points,times,vectors}=locations;
        if(vectors&&selected().id===scene().curveField.id){
          cache={...locations,signature,stage:'复用积分速度'};
          drawArrows();
          return;
        }
        const provider=options.observer;
        const item=provider&&state.manifest.plugins.find(p=>p.id===provider.id);
        const budgets=item?.previewBudgets||[],s=provider?.options;
        const limit=budgets.length?Math.min(s.samples||Infinity,(2*s.radius+1)**3):0;
        const passes=budgets.filter(n=>n<limit);
        if(passes.length&&await extensions.observerReady(frame.key,provider,ctrl.signal)){
          if(ctrl!==request)return;
          vectorFields.ready(selected().group);
          passes.length=0;
        }
        if(ctrl!==request)return;
        // Preview passes never populate the final cache or feed integration.
        for(const count of [...passes,null]){
          const params={...options};
          if(count)params.observer={...provider,options:{...s,samples:count}};
          if(times&&scene().path)params.times=times;
          const r=await post('sample',points,params,ctrl.signal,msg=>{if(ctrl===request)status(msg);});
          if(ctrl!==request)return;
          if(item?.legacyRadius)vectorFields.ready(selected().group);
          const stage=count?'预览 '+count+' → '+limit:limit?'每点最多 '+limit+' 样本':'';
          cache={...locations,signature:count?null:signature,vectors:r.vectors,stage};
          drawArrows();
        }
      }catch(e){
        if(ctrl!==request||e.name==='AbortError')return;
        cache=null;layer=null;status(e.message,true);repaint();
      }finally{if(ctrl===request)request=null;}
    }
    function locations(){
      const s=scene(),view=bounds(),clip=view===frame.bounds_xyz?null:view;
      if(view.some(([a,b])=>b<=a))throw Error('局部视图超出速度场，请重置完整域。');
      const step=Math.max(...view.map(([a,b])=>b-a))/28;
      if(generated()){
        const plane=linked();
        if(plane&&!plane.tilted&&(plane.position<view[axis()][0]-1e-8||plane.position>view[axis()][1]+1e-8))
          throw Error('播种平面不在局部视图内，移动切片可将平面移入。');
        const options={axis:axis(),fraction:fraction(),volume:mode()==='volume',
          pattern:pattern(),n:el('Density').valueAsNumber,count:el('Count').valueAsNumber,
          batch:+el('Batch').value,aspect:el('Aspect').checked,stratified:el('Stratified').checked};
        if(plane?.tilted){
          if(!plane.section)throw Error('旋转平面超出流场');
          const {center,u,v}=plane.section;
          const clip=space.section(view,center,u,v);
          if(!clip)throw Error('旋转平面超出视图');
          message('Hint','沿旋转的播种平面取样，箭头表示三维向量。');
          return sampling.cutPoints(clip,options,view);
        }
        const set=sampling.generate(view,options);
        if(set.layout)el('Layout').textContent=set.layout.join(' × ');
        if(mode()==='volume'&&pattern()==='random'&&el('Stratified').checked&&set.points.length<9)
          message('Hint','不足 9 点，使用三维均匀随机采样。');
        return set;
      }
      if(mode()==='native'){
        const set=sampling.nativeGrid(gridInfo,el('Skip').valueAsNumber,clip);
        message('Hint','速度网格 '+gridInfo.shape.join(' × ')+(set.layout?' → '+set.layout.join(' × '):''));
        return set;
      }
      if(mode()==='seeds'){
        const points=clip?s.seeds.filter(p=>sampling.inside(p,clip)):s.seeds;
        message('Hint',points.length?'跟随本帧种子，添加、撤销和清空会同步更新。':'请先在下方交互播种，或从切片追加种子。');
        return {points,step};
      }
      const core=mode()==='core';
      const lines=core?(state.core>=0&&frame.corelines?.[state.core]?[frame.corelines[state.core]]:frame.corelines||[]):s[mode()];
      message('Hint',core?(!lines.length?'请载入核线标注插件，并选择有标注的帧。':
        state.core>=0?'已选核线 '+frame.ui_core_ids[state.core]+' · 取消选择可查看全部':'当前标注 · '+fmt(lines.length)+' 条核线'):
        lines.length?'按曲线内部顶点取样，迹线使用各点的物理时刻。':
        mode()==='domain'?'请先生成全域曲线。':'请先生成交互曲线。');
      return {step,...sampling.along(lines,el('Stride').valueAsNumber,!core,frame.bounds_xyz,clip)};
    }
    function dependencies(){
      const s=scene(),refs=[state.focusBounds];
      if(mode()==='slice'){
        const plane=linked();
        refs.push(planes.active(),plane?.axis,plane?.position,plane?.tilted?JSON.stringify(plane.section):null);
      }else if(mode()==='core')refs.push(frame.corelines,state.core);
      else if(mode()==='seeds')refs.push(s.seeds);
      else if(curve())refs.push(s[mode()],s.curveField.id,s.path);
      return refs;
    }
    function loadGrid(){
      if(gridLoad)return;
      const promise=gridLoad=data('flow/grid',{key:frame.key});
      promise.then(info=>{
        if(gridLoad!==promise)return;
        gridInfo=info;
        if(visible()&&mode()==='native'){
          el('Skip').value=Math.min(el('Skip').valueAsNumber,Math.max(8,...info.shape));
          refresh();
        }
      }).catch(e=>{
        if(gridLoad===promise&&visible()&&mode()==='native')status(e.message,true);
      }).finally(()=>{if(gridLoad===promise)gridLoad=null;});
    }
    function refresh(delay=0){
      clearTimeout(timer);
      request?.abort();request=null;
      layer=null;samples=null;
      el('Controls').hidden=!visible();
      if(!frame)return;
      labels();
      repaint();
      if(!visible()){cache=null;deps=[];return;}
      const current=dependencies();
      if(current.some((v,i)=>v!==deps[i]))cache=null;
      deps=current;
      syncControls();
      el('Total').textContent='—';
      try{
        if(mode()==='native'&&!gridInfo){
          status('正在读取原始速度网格尺寸…');
          loadGrid();cache=null;return;
        }
        samples=locations();
        const count=samples.count??samples.points.length;
        el('Total').textContent=fmt(count)+' 点';
        if(count>sampling.limit){
          if(samples.suggested)message('AutoSkip','步距调至 '+samples.suggested);
          status('超过 '+fmt(sampling.limit)+' 点，请增大步距。');
          cache=null;return;
        }
        if(!count){cache=null;status('当前位置没有可用采样点');return;}
        const options=selected().query;
        const signature=JSON.stringify([frame.key,mode(),options,axis(),fraction(),pattern(),quantity().value,
          el('Batch').value,el('Aspect').checked,el('Stratified').checked,el('Focus').checked]);
        if(cache?.signature===signature){drawArrows();return;}
        cache=null;
        drawArrows();
        status('正在采样 '+selected().label+'…');
        timer=setTimeout(()=>sample(signature,options,samples),delay);
      }catch(e){cache=null;status(e.message);}
      finally{syncTransfer();}
    }
    function onFrame(f){
      if(frame?.flow!==f.flow)gridInfo=gridLoad=null;
      frame=f;
      refresh();
    }
    // Only changing the source geometry, selection or focus box requires a
    // new set of locations. A camera drag or style edit leaves them alone.
    function currentLayer(){
      if(visible()&&frame&&dependencies().some((v,i)=>v!==deps[i]))refresh(35);
      return layer;
    }
    function moveSlice(delay=0){
      if(linked()){
        const [lo,hi]=bounds()[axis()];
        planes.align(axis(),lo+(hi-lo)*fraction());
      }
      refresh(delay);
    }
    function init(){
      for(const id of ['Source','Link','Aspect','Stratified','Focus'])el(id).onchange=()=>refresh();
      $('showGlyphs').onchange=()=>refresh();
      el('Mode').onchange=()=>{
        const max=sampling.maxDensity(true);
        if(mode()==='volume'&&pattern()==='grid'&&+el('Density').value>max)el('Density').value=max;
        refresh();
      };
      for(const b of el('Patterns').querySelectorAll('button'))b.onclick=()=>{
        const next=b.dataset.sampling;
        if(pattern()===next)return;
        if(pattern()==='grid'&&samples?.points)el('Count').value=samples.points.length;
        if(next==='grid'){
          const layers=mode()==='volume'?9:1;
          const old=+el('Density').value;
          if(!(old>=1&&old**2*layers<=sampling.limit))el('Density').value=8;
        }
        el('Pattern').value=next;refresh();
      };
      for(const [key,delta] of [['Prev',-1],['Next',1]])el(key).onclick=()=>{
        el('Batch').value=+el('Batch').value+delta;refresh();
      };
      el('Rate').oninput=()=>{
        const q=quantity(),rate=el('Rate');
        q.value=q===el('Count')?Math.max(1,Math.round(sampling.limit*(+rate.value/1000)**2)):rate.value;
        refresh(105);
      };
      el('Slice').oninput=()=>moveSlice(90);
      el('Axis').onchange=el('Slice').onchange=()=>moveSlice();
      el('Rate').onchange=()=>refresh();
      el('Coord').onchange=()=>{
        const [a,b]=bounds()[axis()],x=el('Coord').valueAsNumber;
        if(Number.isFinite(x))el('Slice').value=100*(x-a)/(b-a);
        moveSlice();
      };
      for(const id of ['Density','Count','Skip','Stride']){
        el(id).oninput=()=>refresh(180);
        el(id).onchange=()=>refresh();
      }
      el('AutoSkip').onclick=()=>{el('Skip').value=samples.suggested;refresh();};
      el('Scale').oninput=el('Head').oninput=el('Mapping').onchange=drawArrows;
      el('Retry').onclick=()=>refresh();
      el('Face').onclick=()=>linked()?.tilted&&planes.section()&&flowRenderer.active()?flowRenderer.face(planes.section()):setCamera(['yz','xz','xy'][axis()]).catch(report);
      el('Style').onclick=()=>$('dot-glyphs').parentElement.click();
      for(const action of ['Integrate','Append','Replace'])el(action).onclick=()=>{
        if(!samples?.points?.length||frame!==state.frame)return;
        transfer(action,samples.points);
      };
    }
    return {init,onFrame,layer:currentLayer,syncTransfer};
  }
  return {create,geometry,grid};
})();
if(typeof module!=='undefined')module.exports=vectorGlyphs;
