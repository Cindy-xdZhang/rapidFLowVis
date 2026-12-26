'use strict';
// Locations are independent of field selection, arrow length, and appearance.
// The same locations can be passed straight to either integration tool.
const glyphSampling=(()=>{
  const limit=8000;
  const maxDensity=volume=>Math.floor(Math.sqrt(limit/(volume?9:1)));
  const width=([lo,hi])=>hi-lo;
  const at=([lo,hi],t)=>t===1?hi:lo+t*(hi-lo);
  const inside=(p,b)=>p.every((x,i)=>x>=b[i][0]-1e-7&&x<=b[i][1]+1e-7);
  function integer(x,lo,hi){
    if(!Number.isInteger(x)||x<lo||x>hi)throw Error('请输入 '+lo+' 到 '+hi+' 的整数');
    return x;
  }
  function random(batch){
    // Reproducible per batch, without changing the global random source.
    let state=(batch+1)>>>0;
    return ()=>{
      state=(state+0x6D2B79F5)>>>0;
      let t=state;
      t=Math.imul(t^(t>>>15),t|1);
      t^=t+Math.imul(t^(t>>>7),t|61);
      return ((t^(t>>>14))>>>0)/4294967296;
    };
  }
  function radical(i,base){
    let value=0;
    for(let f=1/base;i>0;f/=base,i=Math.floor(i/base))value+=(i%base)*f;
    return value;
  }
  function generate(bounds,{axis,fraction,volume,pattern,n,count,batch=0,stratified=true,aspect=false}){
    integer(axis,0,2);
    if(!volume&&!(fraction>=0&&fraction<=1))throw Error('无效的切片位置');
    const a=(axis+1)%3,b=(axis+2)%3,span=bounds.map(width),points=[];
    const layers=volume?9:1;
    let step;
    function push(u,v,w){
      const p=[];
      p[a]=at(bounds[a],u);p[b]=at(bounds[b],v);p[axis]=at(bounds[axis],volume?w:fraction);
      points.push(p);
    }
    if(pattern==='grid'){
      integer(n,1,maxDensity(volume));
      step=Math.max(span[a],span[b])/Math.max(n-1,1);
      const size=i=>aspect&&n>1?Math.max(2,Math.round(span[i]/step)+1):n;
      const na=size(a),nb=size(b);
      if(!aspect)step=Math.min(span[a],span[b])/Math.max(n-1,1);
      if(volume)step=Math.min(step,span[axis]/10);
      // Keep streamline seeds just inside the faces, as on the desktop.
      const coordinate=(i,n)=>n===1 ? .5 : .001+.998*i/(n-1);
      for(let z=1;z<=layers;z++)for(let j=0;j<nb;j++)for(let i=0;i<na;i++)
        push(coordinate(i,na),coordinate(j,nb),z/10);
      return {points,step,layout:[na,nb,...(volume?[layers]:[])]};
    }
    integer(count,1,limit);integer(batch,0,100000);
    const rng=random(batch);
    if(pattern==='halton'){
      for(let i=1;i<=count;i++){
        const k=i+batch*limit;
        if(volume)points.push(bounds.map((range,j)=>at(range,radical(k,[2,3,5][j]))));
        else push(radical(k,2),radical(k,3),fraction);
      }
    }else if(pattern==='random'){
      const uniform=()=>.001+.998*rng();
      // Match the nine offset slices of the desktop tool, also allowing
      // arbitrary totals and genuinely independent samples throughout 3D.
      const depth=volume&&stratified&&count>=9?
        [.05,...Array.from({length:7},(_,i)=>(i+1.5+rng())/10),.95]:null;
      for(let i=0;i<count;i++)push(uniform(),uniform(),depth?depth[i%9]:uniform());
    }else throw Error('未知的采样方式');
    step=volume?Math.cbrt(span[0]*span[1]*span[2]/count):Math.sqrt(span[a]*span[b]/count);
    return {points,step:Math.min(step,span[a],span[b],...(volume?[span[axis]]:[]))};
  }
  function nativeGrid({shape,bounds},skip,clip){
    integer(skip,1,Math.max(1,...shape,8));
    const spacing=bounds.map((range,j)=>shape[j]===1?Infinity:width(range)/(shape[j]-1));
    // Keep the full grid origin even in a focused view. Estimate before allocation.
    function ranges(s){
      return shape.map((n,i)=>{
        const [lo,hi]=clip?.[i]||bounds[i],start=bounds[i][0],dx=spacing[i]*s;
        const first=Math.max(0,Math.ceil((lo-start)/dx-1e-7));
        const end=Math.min(Math.floor((hi-start)/dx+1e-7)+1,Math.ceil(n/s));
        return {first,count:Math.max(0,end-first)};
      });
    }
    const total=rows=>rows.reduce((value,r)=>value*r.count,1);
    const rows=ranges(skip),count=total(rows);
    if(count>limit){
      let suggested=skip;
      while(total(ranges(++suggested))>limit){}
      return {count,suggested};
    }
    const axes=rows.map(({first,count},j)=>Array.from({length:count},(_,k)=>
      at(bounds[j],(first+k)*skip/Math.max(1,shape[j]-1))));
    const points=[];
    for(const z of axes[2])for(const y of axes[1])for(const x of axes[0])points.push([x,y,z]);
    return {points,step:Math.min(...spacing)*skip,layout:axes.map(a=>a.length)};
  }
  function along(lines,stride,curve,bounds,clip){
    integer(stride,1,100000);
    const points=[],vectors=[],times=[];
    let count=0;
    for(const line of lines){
      for(let j=curve?1:0;j<line.length-(curve?1:0);j+=stride){
        const row=line[j],p=row.slice(0,3);
        if(!inside(p,bounds)||clip&&!inside(p,clip))continue;
        if(++count>limit)continue;
        points.push(p);
        if(curve){vectors.push(row.slice(3,6));times.push(row[6]);}
      }
    }
    return count>limit?{count}:{points,...(curve?{vectors,times}:{})};
  }
  function cutPoints(cut,options,bounds){
    const math=typeof module==='undefined'?space:require('./space.js');
    const [w,h]=cut.size;
    const result=generate([[0,w],[0,h],[0,0]],{...options,axis:2,fraction:0});
    if(options.pattern==='grid'){
      result.points=result.points.map(([x,y])=>math.point(cut.origin,[cut.u,cut.v],[x,y])).filter(p=>inside(p,bounds));
      return result;
    }
    // Pick a triangle proportionally to its area, then transform a uniform
    // pair into barycentric weights. Even a tiny corner cut gets the exact count.
    const [a,...p]=cut.polygon;
    let total=0;
    const areas=p.slice(1).map((q,j)=>{
      total+=Math.hypot(...math.cross(math.sub(p[j],a),math.sub(q,a)))/2;
      return total;
    });
    result.points=result.points.map(([x,y])=>{
      const s=x/w*total,index=areas.findIndex(v=>s<v),prev=areas[index-1]||0;
      const r=Math.sqrt((s-prev)/(areas[index]-prev));
      return math.add(math.add(a,math.sub(p[index],a),r*(1-y/h)),math.sub(p[index+1],a),r*y/h);
    });
    result.step=Math.sqrt(total/options.count);
    return result;
  }
  return {limit,maxDensity,generate,nativeGrid,along,inside,cutPoints};
})();
if(typeof module!=='undefined')module.exports=glyphSampling;
