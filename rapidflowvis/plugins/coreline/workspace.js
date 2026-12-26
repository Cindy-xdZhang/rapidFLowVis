export function editor(ctx){
  let info=null,saving=false;
  const editing=()=>ctx.alive()&&!state.editBusy;
  const tabs=[...ctx.root.querySelectorAll('[data-panel]')];
  function panel(id){
    for(const tab of tabs){
      const active=tab.dataset.panel===id;
      tab.setAttribute('aria-pressed',String(active));
      $(tab.dataset.panel).hidden=!active;
    }
    $('annotations').scrollTop=0;
  }
  function init(){
    tabs.forEach(t=>t.onclick=()=>panel(t.dataset.panel));
    $('goSeeds').onclick=()=>{
      docks.show('flow');$('seedInteractive').click();
      $('interactiveSeeds').scrollIntoView({block:'nearest'});
    };
    $('showCores').onchange=()=>renderMain().catch(report);
    $('historyScope').onchange=renderHistory;
    $('labelMode').onchange=()=>{
      const percent=$('labelMode').value==='percentile';
      $('labelValue').max=percent?'100':'';
      $('labelValue').value=percent?(ivdView?.setting.percentile??95):(ivdView?.setting.absolute_threshold??state.frame.ivd.threshold);
    };
    $('labelPreview').onclick=()=>{
      $('showIvd').checked=true;
      previewIvd($('labelMode').value,$('labelValue').valueAsNumber);
    };
    $('usePreview').onclick=()=>fill(ivdView.setting);
    for(const [id,action] of [['ivdSave','save'],['ivdUndo','undo'],['ivdReset','reset']])
      $(id).onclick=()=>save(action);
  }
  function fill(setting){
    $('labelMode').value=setting.mode;
    $('labelValue').max=setting.mode==='percentile'?'100':'';
    $('labelValue').value=setting.value;
  }
  const baseline=()=>({mode:'absolute',value:state.frame.ivd.threshold,absolute_threshold:state.frame.ivd.threshold});
  const current=()=>info?.current||baseline();
  function controls(){
    const ready=!!info && !saving && state.frame?.key===info.key;
    for(const id of ['ivdSave','labelPreview','labelMode','labelValue'])$(id).disabled=!ready;
    $('ivdSave').disabled=!ready||!ivdView?.verified||ivdView.key!==state.key;
    $('ivdSave').title=ivdView?.verified?'':'仅允许保存与标注包校验一致的 IVD';
    $('usePreview').disabled=!ready||!ivdView||ivdView.key!==state.key;
    $('ivdReset').disabled=!ready||!info.current;
    $('ivdUndo').disabled=!ready||info.ivd.filter(e=>e.key===state.key).reduce((n,e)=>n+(e.action==='undo'?-1:1),0)<=0;
  }
  function label(s){
    if(!s)return '数据包阈值';
    const level=s.absolute_threshold??s.absolute;
    return (s.mode==='percentile'?'P'+Number(s.value??s.percentile).toFixed(2)+' · ':'')+num(level);
  }
  function opText(op){
    const id=op.first==null?'':' #'+op.first;
    return ({add:'新增'+id+' · '+op.vertices+' 点',replace:'修改顶点'+id+' · '+op.vertices+' 点',
      merge:'合并'+id+' 与 #'+op.second,delete:'删除'+id,undo:'撤销',reset:'恢复自动核线',
      review:'确认已检查',unreview:'取消检查'})[op.kind]||op.kind;
  }
  function renderHistory(){
    if(!info||info.key!==state.key)return;
    const all=$('historyScope').value==='flow';
    const match=k=>all||k===state.key;
    const log=$('historyLog');log.replaceChildren();
    function group(name,entries){
      const title=document.createElement('h4');title.textContent=name+' · '+entries.length;
      log.append(title);
      if(!entries.length){
        const p=document.createElement('p');p.className='ft-hint';p.textContent='所选范围内无记录';log.append(p);
      }
      for(const [index,msg,at] of entries){
        const row=document.createElement('div'),meta=document.createElement('small');
        row.className='record';
        const date=typeof at==='number'?new Date(at*1000):new Date(at);
        meta.textContent=(index==null?'流场':'帧 '+index)+(at?'  ·  '+date.toLocaleString('zh-CN',{hour12:false}):'');
        row.append(meta,document.createTextNode(msg));log.append(row);
      }
    }
    const index=e=>e.key.split(':')[1];
    const core=info.core.filter(e=>match(e.key)).map(e=>[index(e),opText(e.operation)+(e.undone?' · '+opText(e.undone):''),e.at]);
    const ivd=info.ivd.filter(e=>match(e.key)).map(e=>[index(e),({save:'保存',undo:'撤销',reset:'恢复'})[e.action]+' IVD · '+label(e.before)+' → '+label(e.after),e.at]);
    group('本地核线操作',core.reverse());group('本地 IVD 操作',ivd.reverse());
    const saved=Object.entries(info.applied).filter(([k])=>match(k)).flatMap(([k,ops])=>ops.map(op=>[k.split(':')[1],opText(op)]));
    group('数据包 · 人工核线',saved);
    for(const source of info.legacy){
      const anchors=Object.entries(source.keyframes).filter(([i])=>all||Number(i)===state.frame.index)
        .map(([i,s])=>[i,'原网格 · '+label(s),s.saved_at]);
      group('原 IVD 编辑器 · 当前关键帧',anchors);
      const entries=source.history.filter(e=>all||Number(e.index)===state.frame.index)
        .map(e=>[e.index,({set:'设置关键帧',delete:'移除关键帧',mode:'切换插值'})[e.kind]||e.kind,e.at,e.setting])
        .map(([i,kind,at,s])=>[i,kind+(s?' · '+label(s):''),at]);
      group('原 IVD 编辑器 · 历史',entries.reverse());
      const hint=document.createElement('p');hint.className='ft-hint';
      hint.textContent=source.name+' · 原网格记录仅供参考，未自动套用。可切换到「当前流场」查看相邻关键帧。';log.append(hint);
    }
    if(!info.legacy.length)group('原 IVD 编辑器 · 未载入历史',[]);
  }
  function render(){
    const s=current(),prefix=info.current?'本地草稿':'数据包';
    fill(s);controls();
    $('ivdCurrent').textContent=prefix+'  ·  '+label(s)+'  /  原阈值 '+num(state.frame.ivd.threshold);
    $('activeIVD').textContent='IVD · '+prefix+' · '+label(s);
    renderHistory();
  }
  function message(text,error=false){
    $('labelResult').textContent=text;$('labelResult').dataset.error=String(error);
  }
  async function save(action){
    if(!editing()||!info||saving||state.frame?.key!==info.key)return;
    const frame=state.frame;
    saving=true;state.editBusy=true;controls();message('保存中…');
    try{
      const value=$('labelValue').valueAsNumber;
      if(action==='save'&&!Number.isFinite(value))throw Error('请输入标注阈值');
      const result=await ctx.call('ivd',{revision:info.revision,action,mode:$('labelMode').value,value});
      if(!ctx.alive())return;
      if(state.frame!==frame)return;
      info=result;render();message('IVD 草稿已更新 · 修订 '+info.revision);
      previewIvd(current().mode,current().value);
    }catch(e){if(state.frame===frame)message(e.message,true);}
    finally{saving=false;state.editBusy=false;if(ctx.alive())controls();}
  }
  function onFrame(f){
    info=f.annotations;message('');render();
    $('labelSurface').textContent=$('ivdStatus').textContent;
  }
  return {init,onFrame,panel,controls,current};
}
