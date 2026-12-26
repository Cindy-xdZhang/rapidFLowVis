'use strict';
let ivdView=null,ivdSerial=0,ivdRequest=null;
function ivdStatus(text,error=false){
  for(const id of ['ivdStatus','labelSurface']){
    if(!$(id))continue;
    $(id).textContent=text;$(id).dataset.error=String(error);
  }
}
function clearIvd(){
  ivdSerial++;ivdRequest?.abort();ivdRequest=null;ivdView=null;
  delete $('plot').dataset.ivdKey;
  ivdStatus('正在读取 IVD…');extensions.labels?.controls();
}
function ivdError(e){ivdStatus(e.message,true);}
function ivdTraces(){
  const surface=ivdView?.key===state.key?ivdView.surface:null;
  const columns=surface?.columns;
  const visible=!!($('showIvd').checked&&columns?.i.length);
  return [{type:'mesh3d',uid:'ivd-surface',visible,name:'IVD 等值面',showlegend:false,hoverinfo:'skip',
    ...(columns&&(visible||flowRenderer.active())?columns:{x:[],y:[],z:[],i:[],j:[],k:[]}),
    flatshading:false,lighting:{ambient:.7,diffuse:.7}}];
}
async function previewIvd(mode,value){
  const frame=state.frame;
  if(!frame||frame.dimension===2)return;
  if(!Number.isFinite(value)||value<0||(mode==='percentile'&&value>100)){
    ivdStatus('请输入有效阈值，百分位数范围为 0–100',true);return;
  }
  const serial=++ivdSerial;
  ivdRequest?.abort();ivdRequest=new AbortController();
  $('ivdMode').value=mode;
  $('ivdValue').value=Number(value.toPrecision(7));
  $('ivdValue').max=mode==='percentile'?'100':'';
  ivdStatus('正在提取等值面…');
  const slow=setTimeout(()=>{
    if(serial===ivdSerial)ivdStatus('正在读取或从原始速度计算 IVD…');
  },900);
  try{
    const params=new URLSearchParams({key:frame.key,mode,value});
    const resp=await fetch('/api/ivd/frame?'+params,{signal:ivdRequest.signal,headers:{Accept:flowArrays.mime}});
    const result=await flowArrays.read(resp);
    if(frame!==state.frame||serial!==ivdSerial)return;
    if(!resp.ok)throw Error(result.error);
    ivdView=result;
    const surface=result.surface;
    if(!surface.columns){
      surface.columns={};
      for(let k=0;k<3;k++){
        surface.columns['xyz'[k]]=surface.points.map(p=>p[k]);
        surface.columns['ijk'[k]]=surface.faces.map(p=>p[k]);
      }
    }
    const n=surface.columns.i.length;
    const origin=!result.derived?'':result.verified?'已重算并校验 · ':
      '原始 v 网格 '+result.shape.join('×')+(state.manifest.labelsPackage?' · 仅预览，未匹配标注包 · ':' · ');
    const label=origin+'预览 '+num(result.setting.absolute_threshold)+' · ';
    ivdStatus(label+(n?fmt(n)+' 个三角面':'当前阈值下无等值面'),!n);
    $('plot').dataset.ivdKey=frame.key;
  }catch(e){
    if(frame!==state.frame||serial!==ivdSerial)return;
    ivdView=null;ivdError(e);
  }finally{clearTimeout(slow);}
  ivdRequest=null;
  extensions.labels?.controls();await renderMain();
}
async function loadIvd(){
  if(state.frame.dimension===2)return;
  const value=state.frame.ivd.threshold;
  const setting=extensions.labels?.current()??(value==null?{mode:'percentile',value:95}:{mode:'absolute',value});
  return previewIvd(setting.mode,setting.value);
}
$('ivdMode').onchange=()=>{
  const pct=$('ivdMode').value==='percentile';
  $('ivdValue').max=pct?'100':'';
  $('ivdValue').value=pct?(ivdView?.setting.percentile??95):(ivdView?.setting.absolute_threshold??state.frame.ivd.threshold);
};
$('ivdPreview').onclick=()=>{ $('showIvd').checked=true;previewIvd($('ivdMode').value,$('ivdValue').valueAsNumber); };
$('ivdReload').onclick=()=>{ $('showIvd').checked=true;loadIvd().catch(ivdError); };
$('ivdValue').onkeydown=e=>{if(e.key==='Enter')$('ivdPreview').click();};
$('showIvd').onchange=()=>renderMain().catch(ivdError);
