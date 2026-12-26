'use strict';
// World-space geometry shared by the LIC sampler, ray picker and transform handles.
const space=(()=>{
  const axes=[[1,0,0],[0,1,0],[0,0,1]];
  const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const add=(a,b,k=1)=>a.map((v,j)=>v+k*b[j]);
  const sub=(a,b)=>add(a,b,-1);
  const mul=(a,k)=>a.map(v=>v*k);
  const unit=a=>mul(a,1/Math.hypot(...a));
  const center=b=>b.map(([a,b])=>(a+b)/2);
  function rotate(p,n,a){
    const c=Math.cos(a);
    return add(add(mul(p,c),cross(n,p),Math.sin(a)),n,dot(n,p)*(1-c));
  }
  function basis(angles){
    return axes.map(v=>axes.reduce((p,n,i)=>rotate(p,n,angles[i]*Math.PI/180),v));
  }
  function euler([x,y,z]){
    const a=Math.asin(Math.min(1,Math.max(-1,-x[2])));
    const r=Math.abs(Math.cos(a))<1e-7?[Math.atan2(-z[1],y[1]),a,0]:
      [Math.atan2(y[2],z[2]),a,Math.atan2(x[1],x[0])];
    return r.map(t=>t*180/Math.PI);
  }
  function point(center,basis,local){
    return local.reduce((p,q,j)=>add(p,basis[j],q),center);
  }
  function section(bounds,center,u,v){
    const normal=unit(cross(u,v)),polygon=[];
    const eps=1e-8*Math.max(...bounds.map(([a,b])=>b-a));
    // Intersect all twelve edges. Deduplicate vertices when the cut touches a corner.
    for(let k=0;k<3;k++)for(const a of bounds[(k+1)%3])for(const b of bounds[(k+2)%3]){
      if(Math.abs(normal[k])<1e-12)continue;
      const p=center.slice();
      p[(k+1)%3]=a;p[(k+2)%3]=b;
      p[k]-=dot(sub(p,center),normal)/normal[k];
      if(p[k]<bounds[k][0]-eps||p[k]>bounds[k][1]+eps)continue;
      p[k]=Math.max(bounds[k][0],Math.min(bounds[k][1],p[k]));
      if(!polygon.some(q=>Math.hypot(...sub(p,q))<eps))polygon.push(p);
    }
    if(polygon.length<3)return null;
    const mid=mul(polygon.reduce((a,b)=>add(a,b)),1/polygon.length);
    const theta=p=>Math.atan2(dot(v,sub(p,mid)),dot(u,sub(p,mid)));
    polygon.sort((a,b)=>theta(a)-theta(b));
    const ranges=[u,v].map(axis=>{
      const values=polygon.map(p=>dot(axis,sub(p,center)));
      return [Math.min(...values),Math.max(...values)];
    });
    const origin=point(center,[u,v],ranges.map(r=>r[0]));
    const size=ranges.map(([a,b])=>b-a);
    if(Math.min(...size)<eps)return null;
    return {polygon,origin,center,u,v,normal,size};
  }
  const onPlane=(s,x,y)=>point(s.origin,[s.u,s.v],[x*s.size[0],y*s.size[1]]);
  function intersect(ray,s,bounds){
    const den=dot(s.normal,ray.d);
    if(Math.abs(den)<1e-12)return null;
    const t=dot(sub(s.center,ray.o),s.normal)/den;
    if(t<0||t>1)return null;
    const p=add(ray.o,ray.d,t);
    return p.every((x,i)=>x>=bounds[i][0]-1e-8&&x<=bounds[i][1]+1e-8)?p:null;
  }
  function mesh(points,faces){
    const columns={};
    for(let i=0;i<3;i++){
      columns['xyz'[i]]=points.map(p=>p[i]);
      columns['ijk'[i]]=faces.map(f=>f[i]);
    }
    return columns;
  }
  return {axes,dot,cross,add,sub,mul,unit,center,rotate,basis,euler,point,section,onPlane,intersect,mesh};
})();
if(typeof module!=='undefined')module.exports=space;
