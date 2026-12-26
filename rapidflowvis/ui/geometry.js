// Coordinates and ray intersections in physical (not normalized scene) units.
const SeedGeometry = (() => {
  const sub = (a,b) => a.map((x,i)=>x-b[i]);
  const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const add = (p,v,t) => p.map((x,i)=>x+t*v[i]);
  const unit = v => {const n=Math.hypot(...v);return v.map(x=>x/n);};
  const inside = (p,bounds) => p.every((x,k)=>x>=bounds[k][0]-1e-7 && x<=bounds[k][1]+1e-7);

  function unproject(x,y,{canvas,matrix,camera,scale=[1,1,1]}) {
    if(!canvas||(!matrix&&!camera))throw Error('三维视图尚未就绪');
    const rect=canvas.getBoundingClientRect();
    const X=2*(x-rect.left)/rect.width-1,Y=1-2*(y-rect.top)/rect.height;
    const inv=(matrix||new DOMMatrix(Array.from(camera.projection))
      .multiply(new DOMMatrix(Array.from(camera.view))).multiply(new DOMMatrix(Array.from(camera.model)))).inverse();
    function at(u,v,z){
      const p=inv.transformPoint(new DOMPoint(u,v,z,1));
      return [p.x,p.y,p.z].map((q,i)=>q/p.w/scale[i]);
    }
    const o=at(X,Y,-1),d=sub(at(X,Y,1),o);
    const pixel=Math.hypot(...sub(at(X+2/rect.width,Y,-1),o));
    if(!Number.isFinite(pixel)||pixel<=0)throw Error('请重置视角后重试');
    return {o,d,pixel};
  }

  // The editor uses orthographic projection with equal physical axis scales.
  function pickLines(ray,lines,bounds,tolerance){
    const {o,d,pixel}=ray,dd=dot(d,d);
    const reject=v=>add(v,d,-dot(v,d)/dd);
    let hit=null;
    lines.forEach((line,index)=>{
      for(let j=1;j<line.length;j++){
        const a=line[j-1],u=sub(line[j],a),v=reject(u),w=reject(sub(o,a));
        const t=dot(v,v)>1e-24?Math.min(1,Math.max(0,dot(w,v)/dot(v,v))):0;
        const p=add(a,u,t), depth=dot(sub(p,o),d)/dd;
        const dist=Math.hypot(...sub(w,add([0,0,0],v,t)))/pixel;
        if(depth<0||depth>1||dist>tolerance||!inside(p,bounds))continue;
        if(!hit||dist<hit.dist-.25||(Math.abs(dist-hit.dist)<=.25&&depth<hit.depth))
          hit={p,dist,depth,index};
      }
    });
    return hit;
  }

  // FlyingEdges emits spatially coherent triangles. Skip whole groups outside
  // the ray instead of allocating vectors for every triangle on every click.
  const blocks=new WeakMap(),stride=64;
  function meshIndex(mesh){
    if(blocks.has(mesh))return blocks.get(mesh);
    const columns=mesh.columns||{};
    if(!mesh.columns){
      for(let d=0;d<3;d++){
        columns['xyz'[d]]=mesh.points.map(p=>p[d]);
        columns['ijk'[d]]=mesh.faces.map(p=>p[d]);
      }
    }
    const {x,y,z,i,j,k}=columns;
    const boxes=new Float64Array(6*Math.ceil(i.length/stride));
    for(let base=0; base<i.length;base+=stride){
      const q=6*(base/stride);
      for(let d=0;d<3;d++){
        const a=d===0?x:d===1?y:z;
        let lo=Infinity,hi=-Infinity;
        for(let t=base;t<Math.min(base+stride,i.length);t++){
          lo=Math.min(lo,a[i[t]],a[j[t]],a[k[t]]);
          hi=Math.max(hi,a[i[t]],a[j[t]],a[k[t]]);
        }
        boxes[q+2*d]=lo-1e-10;boxes[q+2*d+1]=hi+1e-10;
      }
    }
    const result={...columns,boxes};
    blocks.set(mesh,result);return result;
  }
  function pickMesh({o,d},mesh,bounds){
    const {x,y,z,i,j,k,boxes}=meshIndex(mesh);
    let best=null;
    block:for(let base=0;base<i.length;base+=stride){
      let near=0,far=best?.depth??1;
      for(let axis=0;axis<3;axis++){
        const q=6*(base/stride)+2*axis;
        const a=boxes[q]-o[axis],b=boxes[q+1]-o[axis],v=d[axis];
        if(v===0){if(a>0||b<0)continue block;}
        else{
          near=Math.max(near,(v>0?a:b)/v);
          far=Math.min(far,(v>0?b:a)/v);
          if(near>far)continue block;
        }
      }
      for(let t=base;t<Math.min(base+stride,i.length);t++){
        const a=i[t],b=j[t],c=k[t];
        const ux=x[b]-x[a],uy=y[b]-y[a],uz=z[b]-z[a];
        const vx=x[c]-x[a],vy=y[c]-y[a],vz=z[c]-z[a];
        const hx=d[1]*vz-d[2]*vy,hy=d[2]*vx-d[0]*vz,hz=d[0]*vy-d[1]*vx;
        const det=ux*hx+uy*hy+uz*hz;
        if(Math.abs(det)<1e-14)continue;
        const sx=o[0]-x[a],sy=o[1]-y[a],sz=o[2]-z[a];
        const u=(sx*hx+sy*hy+sz*hz)/det;
        // A projected vertex can land just outside an incident triangle after
        // the inverse camera transform. Keep shared edges pickable.
        if(u< -1e-9||u>1+1e-9)continue;
        const qx=sy*uz-sz*uy,qy=sz*ux-sx*uz,qz=sx*uy-sy*ux;
        const v=(d[0]*qx+d[1]*qy+d[2]*qz)/det;
        if(v< -1e-9||u+v>1+1e-9)continue;
        const depth=(vx*qx+vy*qy+vz*qz)/det;
        if(depth<0||depth>1||(best&&best.depth<=depth))continue;
        const p=add(o,d,depth);
        if(inside(p,bounds))best={p,depth};
      }
    }
    return best;
  }

  function along(line,count,radius,bounds){
    const edges=[];let total=0;
    for(let i=1;i<line.length;i++){
      const a=line[i-1],delta=sub(line[i],a),length=Math.hypot(...delta);
      if(length<1e-12)continue;
      edges.push({a,dir:unit(delta),start:total,end:total+length});
      total+=length;
    }
    if(!edges.length)throw Error('核线没有有效线段');
    const seeds=[];
    for(let i=0;i<count;i++){
      const s=total*(i+.5)/count;
      const e=edges.find(edge=>edge.end>=s);
      let p=add(e.a,e.dir,s-e.start);
      if(i%2 && radius>0){
        const normal=unit(cross(e.dir,Math.abs(e.dir[2])<.9?[0,0,1]:[1,0,0]));
        const binormal=cross(e.dir,normal);
        for(let attempt=0;attempt<12;attempt++){
          const angle=2.39996323*((i-1)/2)+attempt*2.39996323;
          const r=radius*Math.pow(.5,Math.floor(attempt/4));
          const q=add(add(p,normal,r*Math.cos(angle)),binormal,r*Math.sin(angle));
          if(inside(q,bounds)){p=q;break;}
        }
      }
      if(inside(p,bounds))seeds.push(p);
    }
    return seeds;
  }
  function pickPlane({o,d},axis,value,bounds){
    if(Math.abs(d[axis])<1e-10*Math.hypot(...d))return null;
    const depth=(value-o[axis])/d[axis];
    if(depth<0||depth>1)return null;
    const p=add(o,d,depth);
    p[axis]=value;
    return inside(p,bounds)?p:null;
  }
  function nearest(p,lines){
    let best=null;
    lines.forEach((line,index)=>{
      for(let j=1;j<line.length;j++){
        const a=line[j-1],v=sub(line[j],a),r=sub(p,a);
        const t=Math.min(1,Math.max(0,dot(v,r)/(dot(v,v)||1)));
        const dist=Math.hypot(...sub(p,add(a,v,t)));
        if(!best||dist<best.dist)best={index,dist};
      }
    });
    return best;
  }
  return {unproject,pickLines,pickMesh,meshIndex,along,pickPlane,nearest,inside};
})();
if(typeof module!=='undefined')module.exports=SeedGeometry;
