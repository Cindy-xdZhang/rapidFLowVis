'use strict';
// Decode compact response arrays only for the high-volume preview APIs.
// Normal JSON (including pending jobs and errors) remains supported.
const flowArrays=(()=>{
  const mime='application/x-coreline-arrays';
  function rows(data,start,end,width){
    const result=new Array(end-start);
    for(let i=start;i<end;i++){
      const p=i*width;
      result[i-start]=width===3?[data[p],data[p+1],data[p+2]]:
        [data[p],data[p+1],data[p+2],data[p+3],data[p+4],data[p+5],data[p+6]];
    }
    return result;
  }
  function decode(buffer){
    const len=new DataView(buffer).getUint32(0,true);
    const r=JSON.parse(new TextDecoder().decode(new Uint8Array(buffer,4,len)));
    let p=4+len;
    if(r.layout==='plane'){
      r.pixels=new Float32Array(buffer,p);
    }else if(r.layout==='surface'){
      const mesh={columns:{}};
      for(const k of 'xyz'){
        mesh.columns[k]=new Float64Array(buffer,p,r.vertices);p+=r.vertices*8;
      }
      for(const k of 'ijk'){
        mesh.columns[k]=new Uint32Array(buffer,p,r.triangles);p+=r.triangles*4;
      }
      // Coordinate triples are only needed to sample the field for color mapping.
      let pts;
      Object.defineProperty(mesh,'points',{get(){
        const {x,y,z}=mesh.columns;
        return pts??=Array.from(x,(v,i)=>[v,y[i],z[i]]);
      }});
      r.surface=mesh;
    }else if(r.layout==='lines'){
      const offsets=new Uint32Array(buffer,p,r.count+1);
      p+=8*Math.ceil(offsets.length/2);
      const data=new Float64Array(buffer,p);
      r.lines=Array.from({length:r.count},(_,i)=>rows(data,offsets[i],offsets[i+1],7));
    }else if(r.layout==='vectors'){
      const data=new Float64Array(buffer,p);
      r.vectors=rows(data,0,data.length/3,3);
    }else throw Error('未知的流场数据格式');
    return r;
  }
  async function read(response){
    if(response.headers.get('Content-Type')!==mime)return response.json();
    return decode(await response.arrayBuffer());
  }
  return {mime,read,decode};
})();
if(typeof module!=='undefined')module.exports=flowArrays;
