'use strict';
// Shapes live in local coordinates. Imported meshes retain their original scale.
const solids=(()=>{
  const names={box:'长方体',sphere:'球',cylinder:'圆柱',cone:'圆锥',torus:'圆环',plane:'平面'};
  function primitive(kind){
    const vertices=[],faces=[];
    if(kind==='box'||kind==='plane'){
      for(const z of kind==='box'?[-.5,.5]:[0])for(const y of [-.5,.5])for(const x of [-.5,.5])
        vertices.push([x,y,z]);
      const side=(a,b,c,d)=>faces.push([a,b,c],[a,c,d]);
      side(0,2,3,1);
      if(kind==='box'){
        side(4,5,7,6);side(0,1,5,4);side(1,3,7,5);side(3,2,6,7);side(2,0,4,6);
      }
    }else{
      if(!Object.hasOwn(names,kind))throw Error('不支持的几何类型');
      const n=40,tau=2*Math.PI,rings=[];
      // Share the seam and use a single vertex at each pole or cap center.
      function ring(r,z){
        const start=vertices.length;
        for(let i=0;i<(r===0?1:n);i++)vertices.push([r*Math.cos(tau*i/n),r*Math.sin(tau*i/n),z]);
        rings.push(i=>start+(r===0?0:i%n));
      }
      if(kind==='torus'){
        for(let j=0;j<16;j++)ring(.36+.14*Math.cos(tau*j/16),.14*Math.sin(tau*j/16));
        rings.push(rings[0]);
      }else{
        ring(0,-.5);
        if(kind==='sphere'){
          for(let j=1;j<20;j++)ring(.5*Math.sin(Math.PI*j/20),-.5*Math.cos(Math.PI*j/20));
        }else{
          ring(.5,-.5);
          if(kind==='cylinder')ring(.5,.5);
        }
        ring(0,.5);
      }
      for(let j=1;j<rings.length;j++)for(let i=0;i<n;i++){
        const a=rings[j-1](i),b=rings[j-1](i+1),c=rings[j](i+1),d=rings[j](i);
        if(a!==b)faces.push([a,b,c]);
        if(c!==d)faces.push([a,c,d]);
      }
    }
    return {vertices,faces};
  }
  const triple=v=>Array.isArray(v)&&v.length===3&&v.every(x=>Number.isFinite(x)&&Math.abs(x)<1e20);
  function validate({vertices,faces}){
    if(!Array.isArray(vertices)||!Array.isArray(faces)||!vertices.length||!faces.length||
       vertices.length>900000||faces.length>300000)throw Error('需要非空三角网格，最多 30 万个面');
    if(!vertices.every(triple)||!faces.every(f=>triple(f)&&f.every(i=>Number.isInteger(i)&&i>=0&&i<vertices.length)))
      throw Error('坐标或三角面索引无效');
    return {vertices,faces};
  }
  function read(buffer,extension){
    const vertices=[],faces=[];
    if(extension==='stl'&&buffer.byteLength>=84&&84+50*new DataView(buffer).getUint32(80,true)===buffer.byteLength){
      const data=new DataView(buffer);
      if(data.getUint32(80,true)>300000)throw Error('STL 超过 30 万个面');
      for(let p=84;p<buffer.byteLength;p+=50){
        const a=vertices.length;
        for(let k=0;k<3;k++)vertices.push([0,1,2].map(j=>data.getFloat32(p+12+12*k+4*j,true)));
        faces.push([a,a+1,a+2]);
      }
    }else{
      const text=new TextDecoder().decode(buffer);
      if(extension==='json')return validate(JSON.parse(text));
      if(!['obj','stl'].includes(extension))throw Error('仅支持 OBJ、STL 和网格 JSON');
      for(const row of text.split(/\r?\n/)){
        const [tag,...values]=row.split('#',1)[0].trim().split(/\s+/);
        if(tag==='v'&&extension==='obj'||tag==='vertex'&&extension==='stl')vertices.push(values.slice(0,3).map(Number));
        if(tag==='f'&&extension==='obj'){
          const ids=values.map(s=>{const n=Number(s.split('/')[0]);return n<0?vertices.length+n:n-1;});
          for(let j=2;j<ids.length;j++)faces.push([ids[0],ids[j-1],ids[j]]);
        }
        if(vertices.length>900000||faces.length>300000)throw Error('网格超过上限');
      }
      if(extension==='stl')for(let i=0;i<vertices.length;i+=3)faces.push([i,i+1,i+2]);
    }
    return validate({vertices,faces});
  }
  function bounds(vertices){
    const b=[[Infinity,-Infinity],[Infinity,-Infinity],[Infinity,-Infinity]];
    for(const p of vertices)for(let j=0;j<3;j++){
      b[j][0]=Math.min(b[j][0],p[j]);b[j][1]=Math.max(b[j][1],p[j]);
    }
    return b;
  }
  return {names,primitive,read,validate,bounds,triple};
})();
if(typeof module!=='undefined')module.exports=solids;
