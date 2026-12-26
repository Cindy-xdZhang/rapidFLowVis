'use strict';
const licLayer=(()=>{
  let post,task,timer,key,texture,values,cut,redraw,frame,was3d=false;
  const input=k=>$('lic'+k);
  const enabled=()=>input('Show').checked;
  const repaint=()=>renderMain().catch(report);
  function status(msg,error=false){
    input('Status').textContent=msg;input('Status').dataset.error=String(error);input('Retry').hidden=!error;
  }
  function settings(){
    for(const k of ['Step','Steps','Alpha','Contrast'])
      input(k+'Out').value=+input(k).value+(k==='Alpha'?'%':'');
    input('Options').hidden=!enabled();
  }
  function style(){
    settings();
    if(!values||!cut)return;
    const {origin,u,v,size}=cut;
    texture={data:values,origin,u,v,size,step:+input('Step').value,steps:+input('Steps').value,
      pixels:+input('Pixels').value,contrast:+input('Contrast').value,method:input('Method').value,
      color:input('Color').value,seed:+input('Seed').value};
    repaint();
  }
  function clear(){
    clearTimeout(timer);task?.abort();task=null;
    key=texture=values=cut=null;
  }
  function sync(section){
    if(!enabled()){if(key)clear();status('');return;}
    if(!flowRenderer.active()){status('LIC 需要 WebGL 2 渲染器');return;}
    if(!section){clear();status('平面与物理域没有相交区域');return;}
    const {origin,u,v,size}=section,field=vectorFields.selected(input('Source'));
    const resolution=field.query.observer?.id==='mls-ivd'?96:Math.min(384,+input('Pixels').value);
    const options={...field.query,origin,u,v,size,resolution};
    const signature=JSON.stringify([frame.key,options]);
    if(signature===key)return texture;
    clear();key=signature;cut=section;
    status('正在采样 '+field.label+'…');
    const ctrl=task=new AbortController();
    timer=setTimeout(async()=>{
      try{
        const data=await post('plane',[],options,ctrl.signal,msg=>{if(ctrl===task)status(msg);});
        if(ctrl!==task)return;
        values=data;
        style();
        status(data.peak?'面内采样 '+data.width+' × '+data.height+' · 最大模长 '+Number(data.peak.toPrecision(5)):'面内速度为零');
      }catch(e){if(ctrl===task&&e.name!=='AbortError')status(e.message,true);}
    },frame.dimension===2?0:80);
  }
  function onFrame(f){
    const flat=f.dimension===2;
    if(frame?.dimension!==2&&flat){was3d=enabled();input('Show').checked=true;}
    if(frame?.dimension===2&&!flat)input('Show').checked=was3d;
    frame=f;clear();settings();
    $('ivdSection').hidden=flat;
    $('cutControls').hidden=flat;
  }
  function init(send){
    post=send;
    input('Show').onchange=()=>{
      if(enabled()&&frame?.dimension!==2&&$('seedPlane').value==='off'){
        $('seedPlane').value='2';$('seedPlane').onchange();
      }
      settings();repaint();
    };
    input('Retry').onclick=input('Source').onchange=()=>{clear();repaint();};
    for(const id of ['Method','Color','Pixels'])input(id).onchange=style;
    for(const id of ['Step','Steps','Alpha','Contrast'])input(id).oninput=()=>{
      settings();
      if(id==='Alpha'){repaint();return;}
      clearTimeout(redraw);redraw=setTimeout(style,65);
    };
    input('Noise').onclick=()=>{input('Seed').value=+input('Seed').value+1;style();};
  }
  return {init,sync,enabled,onFrame,settings,busy:()=>!!task&&!values&&input("Retry").hidden};
})();
