const assert=require('node:assert/strict');
const g=require('./rapidflowvis/ui/geometry.js');
const bounds=[[-2,2],[-2,2],[-2,2]];
const ray={o:[.25,.25,-2],d:[0,0,4],pixel:.002};
const mesh={points:[[0,0,1],[1,0,1],[0,1,1],[0,0,0],[1,0,0],[0,1,0]],faces:[[0,1,2],[3,5,4]]};
assert.deepEqual(g.pickMesh(ray,mesh,bounds).p,[.25,.25,0]);
assert.equal(g.pickMesh({...ray,o:[1,1,-2]},mesh,bounds),null);
// The nearest triangle is in the last, incomplete block of a binary mesh.
const columns={};
for(let axis=0;axis<3;axis++){
  columns['xyz'[axis]]=Float64Array.from(mesh.points,p=>p[axis]);
  const idx=columns['ijk'[axis]]=new Uint32Array(65).fill(mesh.faces[0][axis]);
  idx[64]=mesh.faces[1][axis];
}
const binaryMesh={columns};
assert.deepEqual(g.pickMesh(ray,binaryMesh,bounds).p,[.25,.25,0]);
assert.deepEqual(g.pickMesh({o:[.25,.25,2],d:[0,0,-4]},binaryMesh,bounds).p,[.25,.25,1]);
assert.equal(g.pickMesh({...ray,o:[1.5,.25,-2]},binaryMesh,bounds),null);
assert.equal(g.meshIndex(binaryMesh),g.meshIndex(binaryMesh));
assert.ok(g.pickMesh({...ray,o:[.5,.5+1e-14,-2]},binaryMesh,bounds));
const line=[[0,.25,0],[1,.25,0]];
assert.deepEqual(g.pickLines(ray,[line],bounds,5).p,[.25,.25,0]);
assert.equal(g.pickLines({...ray,o:[.25,.28,-2]},[line],bounds,5),null);
const seeds=g.along(line,6,.125,bounds);
assert.equal(seeds.length,6);
seeds.forEach(([x,y,z],i)=>{
  assert.ok(Math.abs(x-(i+.5)/6)<1e-8);
  assert.ok(Math.abs(Math.hypot(y-.25,z)-(i%2)*.125)<1e-8);
});
const planeRay={o:[.25,-.2,-2],d:[0,0,4]};
assert.deepEqual(g.pickPlane(planeRay,2,.5,bounds),[.25,-.2,.5]);
assert.equal(g.pickPlane(planeRay,0,.1,bounds),null);
assert.equal(g.pickPlane(planeRay,2,5,bounds),null);
assert.equal(g.pickPlane({o:[4,0,-1],d:[0,0,2]},2,0,bounds),null);
assert.equal(g.nearest([.6,.75,0],[line]).dist,.5);

// Vector glyphs use a uniform physical lattice without a frame solver.
const glyphs=require('./rapidflowvis/ui/glyphs.js');
const box=[[-2,6],[-1,1],[1,5]];
for(const axis of [0,1,2]){
  const {points,step}=glyphs.grid(box,axis,.25,8);
  assert.equal(points.length,[45,45,27][axis]);
  assert.equal(step,axis===0?.5:1);
  const value=box[axis][0]+.25*(box[axis][1]-box[axis][0]);
  for(const point of points){
    assert.equal(point[axis],value);
    assert.ok(g.inside(point,box));
  }
}
assert.throws(()=>glyphs.grid(box,0,0,5.5));
assert.throws(()=>glyphs.grid(box,0,2,10));
const vectors=[[0,0,0],[2,0,0],[0,0,-1],[1,2,3]];
const grid={points:vectors.map(()=>[0,0,0]),vectors,step:1};
const arrows=glyphs.geometry(grid,1,'unit');
assert.equal(arrows.lines.length,15);
assert.equal(arrows.owners.length,3*arrows.lines.length);
assert.deepEqual(arrows.lines[0][1],[.85,0,0]);
assert.deepEqual(arrows.lines[5][1],[0,0,-.85]);
arrows.lines.forEach(([a,b],i)=>{
  assert.ok(a.concat(b).every(Number.isFinite));
  const id=1+Math.floor(i/5);
  assert.deepEqual(arrows.owners.slice(3*i,3*i+3),[id,id,null]);
});
const outliers={points:Array(20).fill([0,0,0]),vectors:[...Array(19).fill([1,0,0]),[100,0,0]],step:2};
const clipped=glyphs.geometry(outliers,1,'p90');
assert.equal(clipped.reference,1);
assert.equal(clipped.max,100);
assert.equal(clipped.lines[95][1][0],1.7);
assert.equal(glyphs.geometry(outliers,1,'linear').lines[0][1][0],.017);
assert.deepEqual(glyphs.geometry({points:[[0,0,0]],vectors:[[0,0,0]],step:1},1,'linear').lines,[]);
assert.throws(()=>glyphs.geometry({...grid,vectors:[[NaN,0,0],...vectors.slice(1)]},1,'unit'));

// Seeding positions are reusable independently of the vector field.
const sampler=require('./rapidflowvis/ui/glyph-sampling.js');
for(const axis of [0,1,2]){
  const recipe={axis,fraction:.25,n:8,pattern:'grid',count:37};
  const generate=options=>sampler.generate(box,{...recipe,...options}).points;
  assert.equal(generate({}).length,64);
  assert.deepEqual(generate({n:1,volume:true})[4],[2,0,3]);
  assert.equal(generate({volume:true}).length,9*64);
  for(const pattern of ['random','halton']){
    const plane=generate({pattern});
    assert.equal(plane.length,37);
    assert.deepEqual(plane,generate({pattern}));
    assert.notDeepEqual(plane,generate({pattern,batch:1}));
    assert.deepEqual(plane,generate({pattern,count:77}).slice(0,37));
    assert.ok(plane.every(p=>g.inside(p,box)&&p[axis]===generate({n:1})[0][axis]));
    const cloud=generate({pattern,volume:true});
    assert.ok(cloud.every(p=>g.inside(p,box)));
    assert.equal(new Set(cloud.map(p=>p[axis])).size,pattern==='random'?9:37);
    assert.equal(new Set(generate({pattern,volume:true,stratified:false}).map(p=>p[axis])).size,37);
  }
  assert.throws(()=>generate({pattern:'random',count:8001}));
  assert.throws(()=>generate({volume:true,n:30}));
}
const native={bounds:box,shape:[17,5,9]};
assert.deepEqual(sampler.nativeGrid(native,4).layout,[5,2,3]);
const crop=[[-1,3],[-1,1],[1.1,3.5]];
assert.deepEqual(sampler.nativeGrid(native,4,crop).points,
  sampler.nativeGrid(native,4).points.filter(p=>g.inside(p,crop)));
const large={bounds:box,shape:[55,314,55]};
const estimate=sampler.nativeGrid(large,1);
assert.equal(estimate.count,55*314*55);
assert.equal(estimate.points,undefined);
assert.equal(estimate.suggested,5);
assert.equal(sampler.nativeGrid(large,5).points.length,7623);
const path=Array.from({length:6},(_,i)=>[i,0,2,i+2,1,0,.1*i]);
const along=sampler.along([path],2,true,box);
assert.deepEqual(along.points,[[1,0,2],[3,0,2]]);
assert.deepEqual(along.vectors,[[3,1,0],[5,1,0]]);
assert.deepEqual(along.times,[path[1][6],path[3][6]]);
assert.deepEqual(sampler.along([path],2,false,box).points,[[0,0,2],[2,0,2],[4,0,2]]);
assert.throws(()=>sampler.along([path],0,true,box));
const larger=glyphs.geometry(grid,1,'unit',1.5);
assert.deepEqual(larger.lines[0],arrows.lines[0]);
assert.notDeepEqual(larger.lines[1],arrows.lines[1]);

const gpu=require('./rapidflowvis/ui/gpu.js');
const ribbon={name:'curve',x:[0,1,null,1,2],y:[1,1,null,0,0],z:[0,0,null,0,0],
  line:{width:3,color:'#009966'}};
const segments=gpu.geometry(ribbon,1);
assert.deepEqual([...segments.indices],[0,1,2,2,1,3,6,7,8,8,7,9]);
assert.deepEqual([...segments.dir.slice(0,3)],[1,0,0]);
const surface={type:'mesh3d',uid:'sphere',color:'#00ff00',...columns};
const tri=gpu.geometry(surface,0);
assert.equal(tri.indices.length,195);
assert.equal(tri.dir[2],64);
assert.equal(tri.dir[11],-1);
// Count GL writes independently of renderer statistics.
let uploads=0,images=0,released=0;
const fake=new Proxy({
  bufferData(){uploads++;},texImage2D(){images++;},deleteBuffer(){released++;}
},{get:(obj,k)=>obj[k]||(()=>({}))});
const layers=gpu.create(fake);
assert.equal(layers.sync([surface,ribbon],true),true);
assert.equal(uploads,6);
assert.equal(layers.sync([surface,ribbon],false),false);
const tinted={...surface,opacity:.2};
assert.ok(layers.sync([tinted,{...ribbon,line:{...ribbon.line,width:8}}],false));
assert.equal(uploads,6);
const mapped={...tinted,intensity:[0,1,2,3,4,5],colorscale:[[0,'#eeeeee'],[1,'#777777']],cmin:0,cmax:5};
layers.sync([mapped,ribbon],false);
assert.equal(uploads,7);
const initial=images;
layers.sync([{...mapped,cmax:6,colorscale:[[0,'#eeeeee'],[1,'#ffffff']]},ribbon],false);
assert.equal(images,initial+1);
assert.equal(uploads,7);
layers.sync([ribbon],true);
assert.equal(released,4);
