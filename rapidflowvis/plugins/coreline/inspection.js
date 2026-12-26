// VTK overlays and candidate review live only while the annotation plugin is mounted.
export function inspection(ctx,editCore){
  const planeActive=planes.active;
  let frame=null,seeds=[],raw=null,rawError='',rawIndex=-1;
  let candidate=null,job=null;
  const mode=()=>$('coreMode').value;
  const selected=()=>seeds[Number($('pvSeed').value)];
  const refresh=()=>renderMain().catch(report);
  const pointText=p=>p.map(v=>v.toFixed(4)).join(', ');
  const view=()=>state.focusBounds||frame.bounds_xyz;
  function show(text,error=false){
    $('pvInfo').textContent=text;
    $('pvInfo').dataset.error=String(error);
  }
  function historyFor(merged){
    // The automatic label IDs follow retained VTK merge groups in order.
    const groups=[...new Set(raw.meta.filter(m=>m.stage==='kept').map(m=>m.merged))].sort((a,b)=>a-b);
    if(groups.length!==frame.base_cores)return '通过自动筛选，未匹配人工记录';
    let id=groups.indexOf(merged);
    const log=['自动核线 #'+id];
    for(const op of frame.edit.operations){
      if(op.kind==='delete'&&op.first===id)return [...log,'人工删除'].join(' → ');
      if(op.kind==='merge'&&(op.first===id||op.second===id)){
        id=op.first;log.push('人工合并至 #'+id);
      }
      if(op.kind==='replace'&&op.first===id)log.push('人工调整顶点');
    }
    if(frame.ui_core_ids.includes(id))log.push('当前保留 #'+id);
    return log.join(' → ');
  }
  function rawStatus(){
    const detail=$('rawDetail'),counts=$('rawCounts');
    $('rawFocus').hidden=mode()==='labels'||!raw?.lines[rawIndex];
    $('legendRaw').hidden=mode()==='labels'||!raw;
    $('dot-core').parentElement.hidden=!$('showCores').checked;
    detail.hidden=true;
    if(mode()==='labels'){
      counts.textContent='当前 '+frame.cores+' 条 · '+($('showCores').checked?'含本地草稿':'已隐藏，勾选显示标注恢复');
      return;
    }
    if(!raw){
      counts.textContent=rawError||'正在读取原始 VTK…';
      return;
    }
    const [total,kept,merged,final]=raw.counts;
    counts.textContent='VTK '+total+' → ≥'+raw.vertices+' 点 '+kept+' → 合并 '+merged+' → ≥'+raw.minimum+'h '+final+' · 当前 '+frame.cores;
    detail.hidden=false;
    const m=raw.meta[rawIndex];
    if(!m){
      detail.textContent=planeActive()?'左键点平面播种，右键点紫色原始线播种并查看筛选记录。':
        '紫色为筛选前的 VTK 折线。左键查看过滤原因，右键在原始线上播种。';
      return;
    }
    const hint=m.stage==='short'?'顶点少于 '+raw.vertices+'，未进入合并':
      '合并组 '+m.merged+' · '+m.mergedLength.toFixed(2)+'h · '+
      (m.stage==='length'?'不足 '+raw.minimum+'h，被长度筛选移除':historyFor(m.merged));
    const near=selected()?SeedGeometry.nearest(selected(),[raw.lines[rawIndex]]):null;
    detail.textContent='VTK #'+rawIndex+' · '+m.vertices+' 点 · '+m.length.toFixed(2)+'h · '+hint+
      (near?' · 距选中种子 '+(near.dist/frame.h).toFixed(2)+'h':'');
  }
  function nearestRaw(){
    const nearest=selected()&&raw?SeedGeometry.nearest(selected(),raw.lines):null;
    rawIndex=nearest?.index??-1;
    rawStatus();
  }
  function useMode(){
    $('showCores').checked=mode()!=='vtk';
    if(mode()==='vtk'&&state.core>=0)$('clearPicked').click();
    nearestRaw();refresh();
  }
  function focus(line){
    if(!line?.length||frame!==state.frame)return;
    // Leave space around sub-cell fragments so the local view stays usable.
    const bounds=fitBounds([line],.35).map(([a,b],k)=>{
      const [lo,hi]=frame.bounds_xyz[k],pad=Math.max(0,3*frame.h-(b-a)/2);
      return [Math.max(lo,a-pad),Math.min(hi,b+pad)];
    });
    state.focusBounds=bounds;
    state.revision++;refresh();
  }
  function changeFrame(f,list){
    const changed=frame?.key!==f.key;
    frame=f;
    if(changed){

      raw=null;rawIndex=-1;rawError='';
      vectorFields.bind($('pvSource'),'pvSource');
      ctx.call('vtk').then(result=>{
        if(!ctx.alive()||frame!==f)return;
        raw=result;nearestRaw();
        if(mode()!=='labels')refresh();
      }).catch(e=>{if(ctx.alive()&&frame===f){rawError=e.message;rawStatus();}});
    }
    syncSeeds(list,changed);
  }
  function discard(message=''){
    job?.abort();job=null;candidate=null;
    $('legendPV').hidden=true;
    $('pvActions').hidden=true;
    $('pvRun').disabled=!selected();
    $('pvRun').textContent='在种子附近追踪核线';
    show(message||(!selected()?'先放置种子，再预览候选核线。':''));
  }
  function syncSeeds(list,latest=true){
    const previous=selected();
    seeds=list;
    const options=seeds.map((p,i)=>new Option('#'+(i+1)+' · '+pointText(p),i));
    $('pvSeed').replaceChildren(...(options.length?options:[new Option('尚无种子','')]));
    $('pvSeed').disabled=!seeds.length;
    if(seeds.length)$('pvSeed').value=String(latest?seeds.length-1:Math.max(0,seeds.indexOf(previous)));
    discard();
    nearestRaw();
  }
  function rawHit(ray,bounds){
    if(frame!==state.frame||!raw||mode()==='labels')return null;
    return SeedGeometry.pickLines(ray,raw.lines,bounds,6);
  }
  function rawClick(e,ray){
    if(frame!==state.frame)return;
    const rawPick=rawHit(ray,view());
    if(rawPick && (mode()==='vtk'||!pickCoreAt(e.clientX,e.clientY))){
      e.stopImmediatePropagation();
      rawIndex=rawPick.index;rawStatus();refresh();return true;
    }
  }
  function draw(traces){
    if(frame!==state.frame)return;
    const lines=raw&&mode()!=='labels'?raw.lines:[];
    traces.push(lineTrace(lines,'#7844b5',4,'原始 VTK',.86));
    traces.push(lineTrace(lines[rawIndex]?[lines[rawIndex]]:[],'#b21387',7,'选中 VTK'));
    traces.push(lineTrace(candidate?[candidate.points]:[],'#00a651',7,'PV 候选核线'));
    const target=selected()&&$('seedVisible').checked?[selected()]:[];
    const marker=markerTrace(target,'#173752',3,'选中种子');
    marker.hoverinfo='skip';delete marker.hovertemplate;
    traces.push(marker);
  }
  function describe(result){
    const {points,length,h,distance,stops,residual}=result;
    const n=Math.min(points.length,80);
    let overlaps=0;
    for(let i=0;i<n;i++){
      const p=points[Math.round(i*(points.length-1)/(n-1))];
      if(SeedGeometry.nearest(p,frame.corelines)?.dist<=h)overlaps++;
    }
    const minimum=frame.manual_minimum_length_h??16;
    const warnings=[];
    if(overlaps/n>.7)warnings.push('与已有标注高度重叠，请核对是否重复');
    if(length*h<minimum*frame.h)warnings.push('短于发布要求 '+minimum+'h，可加入草稿');
    show('绿色候选 · '+points.length+' 点 · '+length.toFixed(2)+'h · 种子偏移 '+distance.toFixed(2)+
      'h · 最大相对残差 '+residual.toExponential(1)+'。两端停止原因：'+stops.join(' / ')+
      (warnings.length?'。'+warnings.join('。'):'') ,warnings.length>0);
  }
  async function run(){
    if(job){discard('已取消追踪');refresh();return;}
    if(!selected()||frame!==state.frame)return;
    discard();refresh();
    const ctrl=new AbortController();job=ctrl;
    $('pvRun').textContent='取消追踪';
    show('正在查找平行向量根并双向延拓…');
    try{
      const params={...vectorFields.selected($('pvSource')).query,radius:$('pvRadius').valueAsNumber,
        extent:$('pvExtent').valueAsNumber,step:$('pvStep').valueAsNumber};
      const result=await ctx.call('trace',{points:[selected()],...params},ctrl.signal);
      if(ctrl!==job||frame!==state.frame)return;
      candidate=result;describe(result);
      $('legendPV').hidden=false;
      $('pvActions').hidden=false;
      refresh();
    }catch(e){
      if(ctrl===job)show(e.message,true);
    }finally{
      if(ctrl===job){job=null;$('pvRun').textContent='在种子附近追踪核线';}
    }
  }
  async function add(){
    if(!candidate||frame!==state.frame||state.editBusy)return;
    const active=frame.key,line=candidate.points;
    $('pvAdd').disabled=true;
    try{
      await editCore({kind:'add',points:line});
      if(frame.key!==active)return;
      const op=state.frame?.edit?.operations?.at(-1);
      if(op?.kind==='add'&&JSON.stringify(op.points)===JSON.stringify(line)){
        $('coreMode').value='labels';useMode();
        discard('已加入草稿 · 核线 ID '+op.first+'。可用“撤销此帧上一步”恢复。');
      }else show('未确认保存，请检查上方状态和草稿列表。',true);
    }finally{$('pvAdd').disabled=false;}
  }
  function init(){
    $('coreMode').onchange=useMode;
    $('rawFocus').onclick=()=>focus(raw?.lines[rawIndex]);
    $('pvFocus').onclick=()=>focus(candidate?.points);
    $('showCores').addEventListener('change',()=>{
      if(mode()!=='labels')$('coreMode').value=$('showCores').checked?'both':'vtk';
      if(frame)rawStatus();
    });
    $('pvSeed').onchange=()=>{discard();nearestRaw();$('seedXYZ').textContent='选中 #'+(1+Number($('pvSeed').value))+' · '+pointText(selected());refresh();};
    for(const id of ['pvSource','pvRadius','pvExtent','pvStep'])$(id).onchange=()=>{discard();refresh();};
    $('pvRun').onclick=run;
    $('pvDiscard').onclick=()=>{discard();refresh();};
    $('pvAdd').onclick=add;
  }
  return {init,changeFrame,syncSeeds,rawHit,draw,rawClick,selected,dispose:()=>{job?.abort();job=null;}};
}
