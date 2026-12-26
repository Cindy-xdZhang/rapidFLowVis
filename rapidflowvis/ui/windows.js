'use strict';
// Each edge owns a tab group. A tool keeps its DOM and subscriptions across moves.
const docks=(()=>{
  const desk=$('desktop'),windows=new Map();
  const names={float:'浮动',left:'左侧',right:'右侧',top:'顶部',bottom:'底部'};
  const sides=['left','right','top','bottom'],current={};
  let z=10;
  const clamp=(n,max)=>Math.max(0,Math.min(max,n));
  const isOpen=id=>windows.has(id)&&!!windows.get(id).side;
  const horizontal=side=>side==='top'||side==='bottom';
  const group=side=>[...windows.values()].filter(w=>w.side===side);
  function changed(){
    if(!state.frame)return;
    planes.syncPlane();renderMain().catch(report);
  }
  function layout(){
    for(const side of sides){
      const host=$('dock-'+side),list=group(side),tabs=host.querySelector('.tabs');
      desk.classList.toggle('has-'+side,!!list.length);
      host.hidden=!list.length;tabs.replaceChildren();tabs.hidden=list.length<2;
      if(!list.some(w=>w.id===current[side]))current[side]=list[0]?.id;
      for(const w of list){
        const selected=current[side]===w.id;
        w.el.hidden=!selected;
        const tab=node('button','',w.short);
        tab.title=w.title;tab.dataset.tab=w.id;tab.setAttribute('aria-pressed',String(selected));
        tab.onclick=()=>show(w.id);
        tabs.append(tab);
        if(selected)requestAnimationFrame(()=>tab.scrollIntoView({block:'nearest',inline:'nearest'}));
      }
    }
  }
  function align(w,x,y){
    const r=desk.getBoundingClientRect();
    w.el.style.left=clamp(x,r.width-w.el.offsetWidth)+'px';
    w.el.style.top=clamp(y,r.height-w.el.offsetHeight)+'px';
  }
  function move(id,side,rect={}){
    const w=windows.get(id);
    if(!w||!Object.hasOwn(names,side))return;
    w.side=side;w.select.value=side;
    w.el.hidden=false;w.el.classList.toggle('floating',side==='float');
    if(side==='float'){
      const offset=24*(group('float').length-1)%168;
      desk.append(w.el);
      w.el.style.width=(clamp(+rect.width||w.width||350,desk.clientWidth))+'px';
      w.el.style.height=(clamp(+rect.height||w.height||720,desk.clientHeight-16))+'px';
      w.el.style.zIndex=++z;
      align(w,Number.isFinite(rect.x)?rect.x:Math.max(12,desk.clientWidth-w.el.offsetWidth-24-offset),
              Number.isFinite(rect.y)?rect.y:32+offset);
    }else{
      if(w.el.parentNode===desk){w.width=w.el.offsetWidth;w.height=w.el.offsetHeight;}
      w.el.removeAttribute('style');
      $('dock-'+side).append(w.el);current[side]=id;
    }
    layout();changed();
  }
  function show(id){
    const w=windows.get(id);if(!w)return;
    if(!w.side)return move(id,w.home);
    if(w.side==='float')w.el.style.zIndex=++z;
    else{current[w.side]=id;layout();changed();}
  }
  function remove(id,forget=false){
    const w=windows.get(id);if(!w)return;
    w.side='';w.el.hidden=true;
    if(forget){w.el.remove();windows.delete(id);}
    else $('staging').append(w.el);
    layout();changed();
  }
  function drag(w,head){
    head.ondblclick=e=>{
      if(!e.target.closest('button,select'))move(w.id,w.side==='float'?w.home:'float');
    };
    head.onpointerdown=e=>{
      if(e.button!==0||e.target.closest('button,select'))return;
      const bounds=desk.getBoundingClientRect(),r=head.getBoundingClientRect();
      let moving=false,side='',dx=Math.min(e.clientX-r.left,245),dy=e.clientY-r.top;
      function motion(ev){
        if(ev.pointerId!==e.pointerId)return;
        if(!moving&&Math.hypot(ev.clientX-e.clientX,ev.clientY-e.clientY)<5)return;
        if(!moving){
          moving=true;desk.classList.add('dragging');
          if(w.side!=='float')move(w.id,'float');
        }
        const x=ev.clientX-bounds.left,y=ev.clientY-bounds.top;
        align(w,x-dx,y-dy);
        const closest=Math.min(x,bounds.width-x,y,bounds.height-y);
        side=closest>52?'':closest===y?'top':closest===bounds.height-y?'bottom':closest===x?'left':'right';
        $('snap').hidden=!side;$('snap').className=side;
        if(side)$('snap').textContent='停靠到'+names[side];
      }
      function done(ev){
        document.removeEventListener('pointermove',motion);
        document.removeEventListener('pointerup',done);
        document.removeEventListener('pointercancel',done);
        desk.classList.remove('dragging');$('snap').hidden=true;
        if(side&&ev.type==='pointerup')move(w.id,side);
      }
      document.addEventListener('pointermove',motion);
      document.addEventListener('pointerup',done);document.addEventListener('pointercancel',done);
    };
  }
  function add({id,title,short=title,home='right',content,close}){
    if(windows.has(id))throw Error('窗口已经存在 '+id);
    const el=node('section','window'),head=node('div','handle'),select=node('select','placement');
    el.dataset.window=id;el.setAttribute('aria-label',title);
    select.setAttribute('aria-label',title+'停靠位置');
    for(const [key,text] of Object.entries(names))select.add(new Option(text,key));
    const dismiss=node('button','dismiss','×');
    dismiss.title=(close?'卸载':'隐藏')+title;dismiss.setAttribute('aria-label',dismiss.title);
    dismiss.onclick=close||(()=>remove(id));
    select.onchange=()=>move(id,select.value);
    const label=node('strong','',title);label.title=title;
    head.append(node('span','grip'),label,select,dismiss);
    el.append(head,content);$('staging').append(el);
    const w={id,title,short,home,el,select};windows.set(id,w);
    el.addEventListener('pointerdown',()=>{if(w.side==='float')el.style.zIndex=++z;},true);
    drag(w,head);
  }
  function init(){
    for(const side of sides){
      const host=$('dock-'+side),bar=node('div','splitter');
      host.append(node('div','tabs'),bar);
      bar.onpointerdown=e=>{
        bar.setPointerCapture(e.pointerId);
        const h=horizontal(side),initial=h?host.clientHeight:host.clientWidth;
        bar.onpointermove=ev=>{
          const d=h?ev.clientY-e.clientY:ev.clientX-e.clientX;
          const size=initial+(['top','left'].includes(side)?d:-d);
          desk.style.setProperty('--'+side+'-size',Math.max(h?144:180,Math.min(size,(h?desk.clientHeight:desk.clientWidth)*.55))+'px');
        };
        bar.onlostpointercapture=()=>{bar.onpointermove=null;};
      };
    }
    add({id:'sources',title:'数据来源',home:'left',content:$('sources')});
    add({id:'flow',title:'流场可视化',content:$('flowTools')});
    move('sources','left');move('flow','right');
    window.addEventListener('resize',()=>group('float').forEach(w=>align(w,w.el.offsetLeft,w.el.offsetTop)));
  }
  function snapshot(){
    return {items:[...windows.values()].map(({id,side,el})=>({id,side,x:el.offsetLeft,y:el.offsetTop,
      width:el.offsetWidth,height:el.offsetHeight})),current:{...current},
      sizes:sides.map(s=>parseFloat(desk.style.getPropertyValue('--'+s+'-size'))||null)};
  }
  function restore(saved){
    sides.forEach((s,i)=>{
      const v=saved?.sizes?.[i];
      desk.style.setProperty('--'+s+'-size',Number.isFinite(v)&&v>=140?v+'px':'');
    });
    if(!saved){
      for(const w of windows.values())move(w.id,w.home);
      show('flow');return;
    }
    for(const w of saved.items||[]){
      if(!w.side&&['sources','flow','geometry'].includes(w.id))remove(w.id);else move(w.id,w.side,w);
    }
    for(const side of sides)if(saved.current?.[side])show(saved.current[side]);
  }
  return {init,add,remove,show,move,isOpen,snapshot,restore};
})();
