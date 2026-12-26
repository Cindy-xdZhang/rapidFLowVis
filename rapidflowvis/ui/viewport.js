'use strict';
// The GPU and both pickers share one orthographic world-to-clip transform.
const flowRenderer=(()=>{
  const root=$('plot');
  const canvas=document.createElement('canvas'),labels=document.createElement('canvas');
  const pen=labels.getContext('2d'),hint=document.createElement('span');
  const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const unit=v=>v.map(x=>x/Math.hypot(...v));
  const rotate=(a,b,t)=>a.map((v,i)=>Math.cos(t)*v+Math.sin(t)*b[i]);
  const param=new URLSearchParams(location.search);
  let gl,gpu,revision,frameKey,view,eye,right,up,zoom,pan,drag,raf,hover;
  let lost=false,faceAxes;
  const active=()=>!!gpu;
  function reset(){
    faceAxes=null;
    const preset=cameras[state.camera];
    eye=unit(Object.values(preset.eye));right=unit(cross(Object.values(preset.up),eye));
    up=cross(eye,right);pan=[0,0];zoom=1;
  }
  function project(width,height,ratio){
    const bounds=state.focusBounds||state.frame.bounds_xyz;
    const span=bounds.map(b=>b[1]-b[0]),center=bounds.map(b=>(b[1]+b[0])/2);
    const basis=cameras[state.camera],axis=unit(Object.values(basis.eye));
    const r=unit(cross(Object.values(basis.up),axis));
    const size=v=>v.reduce((sum,x,j)=>sum+Math.abs(x)*span[j],0);
    const scale=zoom*Math.min(.85*width/size(faceAxes?.u||r),.8*height/size(faceAxes?.v||cross(axis,r)));
    const matrix=new DOMMatrix([
      ...[0,1,2].flatMap(j=>[2*scale*right[j]/width,2*scale*up[j]/height,-eye[j]/Math.hypot(...span),0]),
      pan[0],pan[1],0,1
    ]).translate(...center.map(x=>-x));
    return {bounds,eye,ratio,width,height,matrix,scale};
  }
  function projection(){
    if(!active()){
      const scene=root._fullLayout?.scene?._scene;
      return {canvas:scene?.glplot?.gl?.canvas,camera:scene?.glplot?.cameraParams,scale:scene?.dataScale};
    }
    return {canvas,matrix:view?.matrix};
  }
  // Place each axis along an outer edge of the projected physical box.
  function drawLabels(){
    const {bounds,width:w,height:h,ratio,matrix}=view;
    const screen=p=>{
      const v=matrix.transformPoint(new DOMPoint(...p));
      return [(1+v.x)*w*.5,(1-v.y)*h*.5];
    };
    pen.setTransform(ratio,0,0,ratio,0,0);
    pen.clearRect(0,0,w,h);
    pen.textAlign='center';pen.textBaseline='middle';
    pen.lineWidth=3;pen.strokeStyle='white';
    const used=[];
    for(let k=0;k<3;k++){
      if(bounds[k][1]===bounds[k][0])continue;
      const j=(k+1)%3,l=(k+2)%3;
      const a=bounds.map(b=>b[0]),b=a.slice();b[k]=bounds[k][1];
      const [x,y]=screen(a),[u,v]=screen(b);
      const length=Math.hypot(x-u,y-v);
      if(length<48)continue;
      let nx=(y-v)/length,ny=(u-x)/length;
      if((k===0?ny:-nx)<0){nx=-nx;ny=-ny;}
      let score=-Infinity;
      for(const p of bounds[j])for(const q of bounds[l]){
        const c=a.slice();c[j]=p;c[l]=q;
        const [cx,cy]=screen(c),s=cx*nx+cy*ny;
        if(s>score){score=s;a[j]=p;a[l]=q;}
      }
      const count=Math.max(1,Math.min(5,Math.floor(length/95)));
      for(let n=-1;n<=count;n++){
        const title=n<0,offset=title?33:15;
        a[k]=bounds[k][0]+(bounds[k][1]-bounds[k][0])*(title?.5:n/count);
        const text=title?'XYZ'[k]:String(Number(a[k].toPrecision(4)));
        const [px,py]=screen(a),cx=px+nx*offset,cy=py+ny*offset;
        const pad=4+3.3*text.length;
        if(cx<pad||cx>w-pad||cy<8||cy>h-8||used.some(([i,j,d])=>Math.abs(i-cx)<d+pad&&Math.abs(j-cy)<14))continue;
        used.push([cx,cy,pad]);
        pen.font=title?'600 12px system-ui':'11px system-ui';
        pen.fillStyle=title?'#29445a':'#546a79';
        pen.strokeText(text,cx,cy);pen.fillText(text,cx,cy);
      }
    }
    gizmo.draw(pen,screen,view.scale);
  }
  function face(section){
    faceAxes=section;
    eye=section.normal.slice();right=section.u.slice();up=section.v.slice();
    pan=[0,0];zoom=1;move();
  }
  function paint(cameraChanged=false){
    if(!active()||!state.frame||lost)return;
    if(cameraChanged)drawLabels();
    gpu.draw(view);
    root.dataset.gpuDraws=gpu.stats.draws;root.dataset.licPasses=gpu.stats.lic;
    root.dataset.geometryUploads=gpu.stats.geometry;
    root.dataset.scalarUploads=gpu.stats.scalars;
    root.dataset.paletteUploads=gpu.stats.palettes;
  }
  function resize(force=false,width=root.clientWidth,height=root.clientHeight,ratio=Math.min(devicePixelRatio,2)){
    if(!active()||!state.frame||!width||!height||!eye)return;
    const w=Math.round(width*ratio),h=Math.round(height*ratio);
    if(canvas.width!==w||canvas.height!==h||!view){
      canvas.width=labels.width=w;canvas.height=labels.height=h;
    }else if(!force&&view.ratio===ratio)return;
    view=project(width,height,ratio);
    paint(true);
  }
  function move(){
    if(raf)return;
    raf=requestAnimationFrame(()=>{raf=0;resize(true);});
  }
  function draw(traces){
    if(!active())return false;
    const changed=frameKey!==state.frame.key,resetView=changed||revision!==state.revision;
    if(resetView){reset();hint.hidden=true;revision=state.revision;frameKey=state.frame.key;}
    root.data=traces;
    if(!lost){
      const dirty=gpu.sync(traces,changed);
      if(resetView||!view)resize(true);
      else if(dirty)paint(true);else drawLabels();
    }
    if(resetView)root.dataset.fullRenders=String(Number(root.dataset.fullRenders||0)+1);
    else root.dataset.incrementalUpdates=String(Number(root.dataset.incrementalUpdates||0)+1);
    return true;
  }
  function save(options){
    if(!active())return Plotly.downloadImage('plot',options);
    const out=document.createElement('canvas');
    out.width=options.width;out.height=options.height;
    const ctx=out.getContext('2d');
    try{
      const ratio=out.width/Math.max(1,root.clientWidth);
      resize(true,out.width/ratio,out.height/ratio,ratio);
      ctx.drawImage(canvas,0,0);ctx.drawImage(labels,0,0);
    }finally{resize(true);}
    out.toBlob(blob=>{
      if(!blob)return report(Error('无法导出图片'));
      const a=document.createElement('a');
      a.href=URL.createObjectURL(blob);a.download=options.filename+'.png';a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),10000);
    });
  }

  function interactions(){
    canvas.onpointerdown=e=>{
      if(e.button!==0&&e.button!==1)return;
      if(e.isTrusted)canvas.setPointerCapture(e.pointerId);
      hint.hidden=true;
      drag={x:e.clientX,y:e.clientY,id:e.pointerId,pan:e.shiftKey||e.button===1};
    };
    canvas.onlostpointercapture=canvas.onpointercancel=()=>{drag=null;};
    canvas.onpointermove=e=>{
      if(!view||!state.frame)return;
      if(!drag){
        if(hover)cancelAnimationFrame(hover);
        hover=requestAnimationFrame(()=>{
          hover=0;
          if(drag||!state.frame)return;
          const hit=pickCoreAt(e.clientX,e.clientY);
          hint.hidden=!hit;
          if(!hit)return;
          hint.textContent='核线 '+state.frame.ui_core_ids[hit.index];
          hint.style.left=Math.min(view.width-80,e.offsetX+13)+'px';
          hint.style.top=Math.max(0,e.offsetY-27)+'px';
        });
        return;
      }
      if(drag.id!==e.pointerId)return;
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(!drag.moved&&Math.hypot(dx,dy)<5)return;
      drag.moved=true;drag.x=e.clientX;drag.y=e.clientY;
      if(drag.pan||state.frame.dimension===2){
        pan[0]+=2*dx/view.width;pan[1]-=2*dy/view.height;
      }else{
        eye=unit(rotate(eye,right,-dx*.008));right=unit(cross(up,eye));
        eye=unit(rotate(eye,up,dy*.008));up=unit(cross(eye,right));
      }
      move();
    };
    canvas.onpointerleave=()=>{if(hover)cancelAnimationFrame(hover);hint.hidden=true;};
    canvas.onpointerup=e=>{
      if(!drag||drag.id!==e.pointerId)return;
      const click=!drag.moved&&!drag.pan&&Math.hypot(drag.x-e.clientX,drag.y-e.clientY)<5;
      drag=null;
      if(click){
        const hit=pickCoreAt(e.clientX,e.clientY);
        if(hit)selectCore(hit.index);
      }
    };
    canvas.addEventListener('wheel',e=>{
      if(!view)return;
      e.preventDefault();
      const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?view.height:1);
      const next=Math.max(.1,Math.min(200,zoom*Math.exp(-delta*.0015)));
      const at=[2*e.offsetX/view.width-1,1-2*e.offsetY/view.height];
      pan=pan.map((p,i)=>at[i]+(p-at[i])*next/zoom);zoom=next;move();
    },{passive:false});
    canvas.ondblclick=()=>{reset();move();};
    canvas.oncontextmenu=e=>e.preventDefault();
    canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();lost=true;});
    canvas.addEventListener('webglcontextrestored',()=>{
      lost=false;gpu=flowGPU.create(gl);view=null;renderMain().catch(report);
    });
  }
  async function init(){
    if(param.get('renderer')!=='plotly'){
      try{
        gl=canvas.getContext('webgl2',{alpha:false,antialias:true});
        if(gl)gpu=flowGPU.create(gl);
      }catch(error){
        root.dataset.rendererError=error.message;
        console.warn('WebGL2 initialization failed',error);
      }
    }
    if(!gpu){
      root.dataset.renderer='plotly';
      const script=document.createElement('script');
      script.src='/plotly.min.js';
      await new Promise((resolve,reject)=>{
        script.onload=resolve;script.onerror=()=>reject(Error('无法加载 Plotly 兼容模式'));
        document.head.append(script);
      });
      return;
    }
    root.dataset.renderer='webgl2';
    canvas.className='flow-canvas';labels.className='flow-labels';hint.className='flow-hover';
    hint.hidden=true;
    root.append(canvas,labels,hint);
    interactions();
    $('viewScope').title='左键旋转 · Shift + 左键或中键平移 · 滚轮缩放 · 双击还原';
  }
  return {init,draw,save,active,resize,projection,face};
})();
