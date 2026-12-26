import {inspection} from './inspection.js';
import {editor} from './workspace.js';

export async function mount(ctx){
  ctx.root.innerHTML=await ctx.asset('panel.html');
  if(!ctx.alive())return;
  const history=editor(ctx),tools=inspection(ctx,editCore);
  let active=null,layer=null,serial=0;
  const visible=()=>!!active&&active===state.frame&&$('showCores').checked;
  const renderSelection=()=>{flowLab.controls();extensions.update();return renderMain();};
  const storageKey = 'task6-manual-editor-review-2.4';
  let notes = {}; try { notes = JSON.parse(localStorage.getItem(storageKey)||'{}'); } catch (_) {}
  const reviewed=new Map();
  function frameReviewed(f){
    if(f.manual_review_required)return reviewed.get(f.key)??!!f.human_reviewed;
    return !!notes[f.key]?.checked;
  }
  function saveNotes() {
    notes[state.key]={checked:$('reviewed').checked,note:$('reviewNote').value};
    localStorage.setItem(storageKey,JSON.stringify(notes));renderFrameList();
  }
  function selectionTraces(){
    const f=state.frame,visible=$('showCores').checked,m=visible?mergePreview():null;
    const selected=visible&&state.core>=0?f.ui_core_ids[state.core]:null;
    const ids=m?[m.first,m.second]:[selected,null];
    const traces=ids.map((id,i)=>({...lineTrace(id===null?[]:[f.corelines[f.ui_core_ids.indexOf(id)]],
      i?'#126678':'#8e227c',9,i?'核线 B':'所选核线',1,id===null?[]:[id]),meta:'core'}));
    traces.push(lineTrace(m?[m.bridge]:[],'#e69a30',7,'待合并连接段',1,[]));
    return traces;
  }
  function renderTable(f){
    $('geometryText').textContent=`自动连接 gap < ${num(4*f.h)} · 自动最短弧长 ${num(16*f.h)} · ${f.manual_minimum_length_h===0?'手工核线允许较短线段':'人工最短弧长 16h'}`;
    $('reviewed').checked=frameReviewed(f);$('reviewNote').value=notes[state.key]?.note||'';
    $('coreRows').replaceChildren();
    f.core_lengths.forEach((length,i)=>{const tr=document.createElement('tr');tr.dataset.core=i;
      const vertices=f.corelines[i].length;
      const values=[f.ui_core_ids[i],(length/f.h).toFixed(2),num(length),vertices];
      for(const value of values){const td=document.createElement('td');td.textContent=value;tr.append(td);}tr.onclick=()=>select(i);$('coreRows').append(tr);
    });
    $('provenance').textContent='已应用数据清单 SHA256：'+f.edit.dataset_sha256;
    state.editor=f.edit;renderEditor();
  }
  function select(id){if(!active||active!==state.frame||state.editBusy||id<0||id>=state.frame.cores||state.core===Number(id))return;state.core=Number(id);$('focusCore').disabled=false;
    const stable=state.frame.ui_core_ids[id];
    $('coreSelection').textContent=`核线 ${stable} · 弧长 ${num(state.frame.core_lengths[id])} · ${(state.frame.core_lengths[id]/state.frame.h).toFixed(2)} h`;
    if(state.recentCores.at(-1)!==stable)state.recentCores.push(stable);
    state.recentCores=state.recentCores.slice(-2);
    $('mergeFirst').value=state.recentCores[0];$('mergeSecond').value=state.recentCores.length>1?state.recentCores[1]:'';
    for(const row of $('coreRows').rows)row.classList.toggle('selected',Number(row.dataset.core)===state.core);
    renderEditor();renderSelection().catch(report);
  }
  function mergePreview(){
    if(!state.frame||$('mergeFirst').value===''||$('mergeSecond').value==='')return null;
    const first=Number($('mergeFirst').value),second=Number($('mergeSecond').value),ids=state.frame.ui_core_ids;
    if(!Number.isInteger(first)||!Number.isInteger(second)||first===second||!ids.includes(first)||!ids.includes(second))return null;
    const a=state.frame.corelines[ids.indexOf(first)],b=state.frame.corelines[ids.indexOf(second)];let best=null;
    for(const p of [a[0],a.at(-1)])for(const q of [b[0],b.at(-1)]){
      const gap=Math.hypot(...p.map((v,i)=>v-q[i]));if(!best||gap<best.gap)best={gap,bridge:[p,q],first,second};
    }return best;
  }
  function mergeError(){
    const values=[$('mergeFirst').value.trim(),$('mergeSecond').value.trim()];
    if(values.some(v=>v===''))return '请输入核线 A 和 B 的序号（编号从 0 开始），或连续点击两条核线。';
    const ids=values.map(Number);
    if(ids.some(id=>!Number.isSafeInteger(id)||id<0))return '核线序号必须是非负整数。';
    if(ids[0]===ids[1])return '请选择两个不同的核线序号。';
    const missing=ids.filter(id=>!state.frame.ui_core_ids.includes(id));
    if(missing.length)return `本帧不存在核线 ${missing.join('、')}；现有序号：${state.frame.ui_core_ids.join('、')}。`;
    return '';
  }
  function renderEditor(){
    if(!state.frame||!state.editor){for(const id of ['deleteCore','undoEdit','resetEdits','mergeCores','mergeFirst','mergeSecond'])$(id).disabled=true;return;}
    const e=state.editor,f=state.frame,running=e.job?.state==='RUNNING',busy=state.editBusy||running;
    $('reviewed').disabled=busy;
    for(const id of ['loadCoreCoordinates','replaceCoreCoordinates','addCoreCoordinates'])$(id).disabled=busy;
    const selected=state.core>=0?f.ui_core_ids[state.core]:null;
    $('editSelection').textContent=selected===null?'点击图中的核线或表格选择':`已选核线 ID：${selected}`;
    $('deleteCore').disabled=busy||selected===null;
    $('undoEdit').disabled=busy||!f.edit.operations.length;$('resetEdits').disabled=busy||!f.edit.operations.length;
    // Validate again on click: button state must never depend on a WebGL draw
    // or on whether a browser emitted input/change for a numeric field.
    const merge=mergePreview();$('mergeCores').disabled=busy||!merge;
    $('mergeFirst').disabled=busy;$('mergeSecond').disabled=busy;
    $('mergeInfo').textContent=merge?`连接间隔 ${num(merge.gap)} = ${num(merge.gap/f.h)}h · 保留 ID ${merge.first}`:mergeError();
    $('editState').textContent=`${f.edit.dirty?'本帧为未应用草稿':'本帧已应用'} · 全部 ${e.pending_count} 帧待应用`;
    $('editHistory').textContent=f.edit.operations.map((op,i)=>`${i+1}. ${op.kind==='delete'?'删除 '+op.first:op.kind==='merge'?'合并 '+op.first+' + '+op.second+' → '+op.first:op.kind==='add'?'新增 '+op.first:op.kind==='replace'?'修改顶点 '+op.first:op.kind==='review'?'确认本帧已检查':'取消本帧检查'}`).join('　');
  }
  function wireEditor(){
    const points=()=>{const rows=$('coreCoordinates').value.trim().split(/\n+/).map(row=>row.trim().split(/[\s,]+/).map(Number));if(rows.length<2||rows.some(row=>row.length!==3||row.some(v=>!Number.isFinite(v))))throw Error('每行应为三个有限坐标，至少两行。');return rows;};
    $('loadCoreCoordinates').onclick=()=>{if(state.core<0)return status('请先选择核线。','error');$('coreCoordinates').value=state.frame.corelines[state.core].map(p=>p.join(' ')).join('\n');};
    $('replaceCoreCoordinates').onclick=()=>{try{if(state.core<0)throw Error('请先选择核线。');editCore({kind:'replace',first:state.frame.ui_core_ids[state.core],points:points()});}catch(e){report(e);}};
    $('addCoreCoordinates').onclick=()=>{try{editCore({kind:'add',points:points()});}catch(e){report(e);}};
    $('deleteCore').onclick=()=>{if(state.frame&&state.core>=0)editCore({kind:'delete',first:state.frame.ui_core_ids[state.core]});};
    const merge=()=>{
      if(state.editBusy||!state.frame||state.editor.job?.state==='RUNNING')return;
      const error=mergeError();
      if(error){$('mergeInfo').textContent=error;status(error,'error');return;}
      const m=mergePreview();editCore({kind:'merge',first:m.first,second:m.second});
    };
    $('mergeCores').onclick=merge;
    $('undoEdit').onclick=()=>editCore({kind:'undo'});$('resetEdits').onclick=()=>editCore({kind:'reset'});
    let previewTimer;
    for(const id of ['mergeFirst','mergeSecond']){
      const input=$(id),update=()=>{
        renderEditor();clearTimeout(previewTimer);
        previewTimer=setTimeout(()=>renderSelection().catch(report),120);
      };
      input.addEventListener('input',update);input.addEventListener('change',update);
      input.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();merge();}});
    }
  }

  function clear(){
    state.core=-1;state.recentCores=[];
    $('mergeFirst').value=$('mergeSecond').value='';
    $('focusCore').disabled=true;
    $('coreSelection').textContent='点击核线或表格选中，连续选择两条可预览合并。';
    for(const row of $('coreRows').rows)row.classList.remove('selected');
    renderEditor();renderSelection().catch(report);
  }
  function focus(){
    const line=active?.corelines[state.core];
    if(!line)return;
    state.focusBounds=fitBounds([line]);state.revision++;renderMain().catch(report);
  }
  async function frame(f){
    const task=++serial;
    ctx.root.inert=true;
    active=null;layer=null;
    if(f.dimension===2){$('coreRows').replaceChildren();return;}
    const result=await ctx.call('frame');
    if(!ctx.alive()||state.frame!==f||serial!==task)return;
    Object.assign(f,result);active=f;state.editor=result.edit;
    layer=lineTrace(f.corelines,'#d14549',5,'当前标注',1,f.ui_core_ids);
    if(f.manual_review_required)reviewed.set(f.key,f.edit.operations.at(-1)?.kind==='review');
    ctx.root.inert=false;
    $('coreCoordinates').value='';
    clear();renderTable(f);history.onFrame(f);tools.changeFrame(f,flowLab.getSeeds());
    renderFrameList();flowLab.controls();
    if(ivdView?.key===f.key&&result.annotations.current)loadIvd().catch(report);
  }
  async function editCore(operation){
    if(state.editBusy||!active||active!==state.frame)return;
    const f=active;
    state.editBusy=true;renderEditor();status('正在保存核线草稿…','busy');
    try{
      await ctx.call('edit',{operation,revision:f.edit.draft_revision});
      if(notes[f.key]){
        notes[f.key].checked=false;localStorage.setItem(storageKey,JSON.stringify(notes));
      }
      status('');notice('核线草稿已保存');
    }catch(e){report(e);}
    finally{
      try{if(ctx.alive()&&state.frame===f)await frame(f);}
      catch(e){report(e);}
      state.editBusy=false;
      if(ctx.alive()){renderEditor();renderMain().catch(report);}
    }
  }
  function draw(traces){
    if(!active||active!==state.frame)return;
    if(visible()){
      traces.push({...layer,line:{...layer.line},uid:'core',meta:'core'});
      for(const bridge of active.manual_bridges||[])
        traces.push(lineTrace([bridge.bridge],'#e69a30',4,'已合并连接段',1,[bridge.owner]));
      traces.push(...selectionTraces());
    }
    tools.draw(traces);
  }
  history.init();tools.init();wireEditor();
  $('focusCore').onclick=focus;
  $('allCores').onclick=()=>{$('showCores').checked=true;$('coreMode').value='labels';
    $('coreMode').onchange();clear();$('resetDomain').click();};
  $('reviewed').onchange=()=>{
    if(active?.manual_review_required)editCore({kind:$('reviewed').checked?'review':'unreview'});
    else saveNotes();
  };
  $('reviewNote').oninput=saveNotes;
  $('exportNotes').onclick=()=>download('RapidFlowVis-reviews',{dataset:state.manifest.dataset,frames:notes});
  return {
    frame,draw,
    snapshot:()=>({mode:$('coreMode').value,show:$('showCores').checked,
      panel:ctx.root.querySelector('[data-panel][aria-pressed=true]')?.dataset.panel}),
    restore(s){
      if(['labels','vtk','both'].includes(s.mode)){
        $('coreMode').value=s.mode;$('coreMode').onchange();
        if(s.mode==='labels'&&s.show===false)$('showCores').click();
      }
      if(['corePanel','ivdPanel','historyPanel'].includes(s.panel))history.panel(s.panel);
    },
    seeds:list=>{if(active&&active===state.frame)tools.syncSeeds(list);},
    labels:{visible,select,clear,focus,reviewed:frameReviewed,rawHit:tools.rawHit,rawClick:tools.rawClick,
      selectedSeed:tools.selected,current:()=>active===state.frame?history.current():null,
      controls:history.controls,openTrace:()=>{
        ctx.show();history.panel('corePanel');$('pvPanel').scrollIntoView({block:'nearest'});
      },undo:()=>$('undoEdit').click(),undoIVD:()=>$('ivdUndo').click()},
    dispose(){
      tools.dispose();state.core=-1;state.editor=null;state.recentCores=[];
      if(active===state.frame&&active){
        for(const key of ['edit','annotations','manual_bridges','core_lengths','cores','base_cores'])delete active[key];
        active.corelines=[];active.ui_core_ids=[];
      }
    }
  };
}
