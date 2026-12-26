const assert=require('node:assert/strict');
const s=require('./rapidflowvis/ui/space.js'),m=require('./rapidflowvis/ui/solids.js');
const samples=require('./rapidflowvis/ui/glyph-sampling.js');
const box=[[-1,1],[-1,1],[-1,1]],center=[0,0,0];
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-7,[a,b].join(' vs '));
for(const angles of [[0,0,0],[0,90,0],[38,49,27],[97,-20,182],[0,-90,-24]]){
  const [u,v,n]=s.basis(angles),round=s.basis(s.euler([u,v,n]));
  round.forEach((a,i)=>near(s.dot(a,[u,v,n][i]),1));
  const cut=s.section(box,center,u,v);
  assert.ok(cut.polygon.length>=4&&cut.polygon.length<=6);
  for(const p of cut.polygon)near(s.dot(n,p),0);
  for(const pattern of ['grid','random','halton']){
    const r=samples.cutPoints(cut,{pattern,n:8,count:331},box);
    if(pattern!=='grid')assert.equal(r.points.length,331);
    for(const p of r.points){
      near(s.dot(p,n),0);
      assert.ok(samples.inside(p,box));
    }
  }
  const hit=s.intersect({o:s.mul(n,-3),d:s.mul(n,6)},cut,box);
  near(Math.hypot(...hit),0);
}
assert.equal(s.section(box,[0,0,2],s.axes[0],s.axes[1]),null);
assert.equal(s.section(box,[0,0,1],s.axes[0],s.axes[1]).polygon.length,4);
assert.equal(samples.nativeGrid({shape:[17,17,1],bounds:[box[0],box[1],[0,0]]},4).points.length,25);
for(const k of Object.keys(m.names)){
  const {vertices,faces}=m.validate(m.primitive(k)),edges=new Map();
  for(const f of faces){
    const [a,b,c]=f.map(i=>vertices[i]);
    assert.ok(Math.hypot(...s.cross(s.sub(b,a),s.sub(c,a)))>1e-10,k+' has a degenerate face');
    for(let j=0;j<3;j++){
      const p=f[j],q=f[(j+1)%3],key=[Math.min(p,q),Math.max(p,q)].join('/');
      const list=edges.get(key)||[];
      list.push(Math.sign(q-p));edges.set(key,list);
    }
  }
  // Closed surfaces must share each edge between two oppositely wound faces.
  if(k!=='plane')for(const list of edges.values())assert.deepEqual(list.sort(),[-1,1],k);
}
const read=(str,ext)=>m.read(new TextEncoder().encode(str).buffer,ext);
const obj='v 1 0 0\nv 0 1 0\nv 0 0 1\nv 1 1 0\nf -4 -3 -2 -1';
assert.deepEqual(read(obj,'obj').faces,[[0,1,2],[0,2,3]]);
assert.throws(()=>read(obj+'\nf 1 2 9','obj'));
assert.throws(()=>read('v 0 0 0','obj'));
assert.equal(read('solid x\nvertex 0 0 0\nvertex 1 0 0\nvertex 1 1 0\nendsolid x','stl').faces.length,1);
const binary=new ArrayBuffer(134),view=new DataView(binary);
view.setUint32(80,1,true);view.setFloat32(96,1.5,true);
assert.equal(m.read(binary,'stl').vertices[0][0],1.5);
console.log('Plane transforms, clipping, seeding and mesh formats OK');
