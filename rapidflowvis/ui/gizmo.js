'use strict';
// Pixel-sized handles derived from the same orthographic projection used for picking.
const gizmo=(()=>{
  const {axes,add,sub,mul,dot,rotate,euler,basis}=space;
  const colors=['#dc4752','#138759','#316bd4'];
  let owner=null,provider,handles=[],drag,scale;
  const active=name=>name===owner;
  function bind(name,get){
    owner=name;provider=get;handles=[];
    document.querySelectorAll('[data-cut]').forEach(b=>b.setAttribute('aria-pressed',
      String(b.dataset.cut===(name==='cut'?get()?.mode:'none'))));
    renderMain().catch(report);
  }
  function release(name){if(active(name))bind(null,null);}
  function draw(pen,project,px){
    handles=[];scale=px;
    const t=provider?.();
    if(!t||t.mode==='none'||!flowRenderer.active())return;
    const origin=project(t.center),radius=74/scale;
    const line=(a,b,c)=>{
      pen.beginPath();pen.moveTo(...a);pen.lineTo(...b);
      pen.strokeStyle=c;pen.stroke();
    };
    pen.save();pen.lineWidth=3;pen.lineCap='round';pen.lineJoin='round';
    pen.textAlign='center';pen.textBaseline='middle';pen.font='bold 12px system-ui';
    pen.shadowColor='#ffffff';pen.shadowBlur=3;
    const local=t.mode==='scale'?basis(t.angles):axes;
    local.forEach((n,i)=>{
      if(t.mode==='rotate'){
        const a=axes[(i+1)%3],b=axes[(i+2)%3],dt=Math.PI/48;
        let prev;
        for(let k=0;k<=96;k++){
          const p=project(add(t.center,add(mul(a,Math.cos(k*dt)),b,Math.sin(k*dt)),radius));
          if(prev){
            line(prev,p,colors[i]);
            handles.push({a:prev,b:p,index:i,dt});
          }
          prev=p;
        }
      }else{
        const end=project(add(t.center,n,radius)),[x,y]=end;
        if(Math.hypot(x-origin[0],y-origin[1])<12)return;
        line(origin,end,colors[i]);
        pen.fillStyle=colors[i];
        if(t.mode==='scale')pen.fillRect(x-6,y-6,12,12);
        else{
          const a=Math.atan2(y-origin[1],x-origin[0]);
          pen.save();pen.translate(x,y);pen.rotate(a);
          pen.beginPath();pen.moveTo(5,0);pen.lineTo(-10,6);pen.lineTo(-10,-6);pen.fill();pen.restore();
        }
        pen.fillText('XYZ'[i],x+(x-origin[0])*.23,y+(y-origin[1])*.23);
        handles.push({a:origin,b:end,index:i});
      }
    });
    pen.beginPath();pen.arc(...origin,5,0,7);pen.fillStyle='white';pen.fill();pen.strokeStyle='#354e67';pen.stroke();
    pen.restore();
  }
  function hit([x,y]){
    let best,d=9;
    for(const h of handles){
      const [a,b]=h.a,dx=h.b[0]-a,dy=h.b[1]-b,len=dx*dx+dy*dy;
      if(len<1)continue;
      const t=Math.max(0,Math.min(1,((x-a)*dx+(y-b)*dy)/len));
      const dist=Math.hypot(x-a-t*dx,y-b-t*dy);
      if(dist<d){d=dist;best={...h,dx,dy,len};}
    }
    return best;
  }
  function xy(e){
    const r=$('plot').getBoundingClientRect();
    return [e.clientX-r.left,e.clientY-r.top];
  }
  function init(){
    const root=$('plot');
    root.addEventListener('pointerdown',e=>{
      if(e.button!==0||!flowRenderer.active()||e.shiftKey)return;
      const h=hit(xy(e)),t=provider?.();
      if(!h||!t)return;
      e.preventDefault();e.stopImmediatePropagation();
      drag={h,t,from:xy(e),id:e.pointerId};
      if(e.isTrusted)root.setPointerCapture(e.pointerId);
    },true);
    root.addEventListener('pointermove',e=>{
      if(!drag){
        if(e.target.classList.contains('flow-canvas'))e.target.style.cursor=hit(xy(e))?'grab':'';
        return;
      }
      if(e.pointerId!==drag.id)return;
      e.stopImmediatePropagation();
      const {h,t,from}=drag,[x,y]=xy(e);
      const k=((x-from[0])*h.dx+(y-from[1])*h.dy)/h.len;
      if(t.mode==='rotate'){
        const a=k*h.dt;
        t.apply({angles:euler(basis(t.angles).map(p=>rotate(p,axes[h.index],a))),axis:h.index,angle:a});
      }else if(t.mode==='move')t.apply({center:add(t.center,axes[h.index],74*k/scale)});
      else{
        const size=t.scale.slice();size[h.index]*=Math.max(.01,1+k);
        t.apply({scale:size});
      }
    },true);
    function end(e){
      if(e.pointerId!==drag?.id)return;
      e.stopImmediatePropagation();drag=null;
      if(root.hasPointerCapture(e.pointerId))root.releasePointerCapture(e.pointerId);
    }
    for(const ev of ['pointerup','pointercancel','lostpointercapture'])root.addEventListener(ev,end,true);
  }
  return {init,draw,bind,active,release};
})();
