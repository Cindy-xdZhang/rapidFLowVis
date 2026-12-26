'use strict';
// Each layer owns one VAO. Position / normal / index buffers live as long as
// the geometry does. Scalars, palette and draw parameters have separate lifetimes.
const flowGPU=(()=>{
  const vertex=`#version 300 es
    precision highp float;
    precision highp int;
    layout(location=0) in vec3 position;
    layout(location=1) in vec3 direction;
    layout(location=2) in float scalar;
    uniform mat4 mvp;
    uniform vec2 viewport;
    uniform float width;
    uniform int kind;
    out vec3 world;
    out vec3 normal;
    out float value;
    void main(){
      world=position;
      normal=direction;
      value=scalar;
      gl_Position=mvp*vec4(position,1.);
      if(kind==1){
        vec2 t=(mvp*vec4(direction,0.)).xy*viewport;
        vec2 n=vec2(-t.y,t.x)/max(length(t),1.e-12);
        float side=(gl_VertexID&1)==0?-1.:1.;
        gl_Position.xy+=n*side*width/viewport;
      }
      gl_PointSize=width;
    }`;
  const fragment=`#version 300 es
    precision highp float;
    precision highp int;
    in vec3 world;
    in vec3 normal;
    in float value;
    uniform int kind;
    uniform vec3 lower,upper,eye,solid;
    uniform float opacity;
    uniform bool mapped;
    uniform vec2 limits;
    uniform sampler2D ramp;
    uniform vec3 planeOrigin,planeU,planeV;
    out vec4 rgba;
    void main(){
      if(any(lessThan(world,lower))||any(greaterThan(world,upper)))discard;
      if(kind==3){
        vec3 q=world-planeOrigin;
        vec2 uv=vec2(dot(q,planeU),dot(q,planeV));
        vec4 pixel=texture(ramp,uv);
        if(pixel.a<.5)discard;
        rgba=vec4(pixel.rgb/pixel.a,opacity);
        return;
      }
      if(kind==2&&distance(gl_PointCoord,vec2(.5))>.5)discard;
      float t=clamp((value-limits.x)/(limits.y-limits.x),0.,1.);
      vec3 c=mapped?texture(ramp,vec2(t,.5)).rgb:solid;
      if(kind==0){
        float light=abs(dot(normalize(normal),eye));
        c*=mapped?(.86+.14*light):(.62+.38*light);
      }
      rgba=vec4(c,opacity);
    }`;

  function program(gl){
    const p=gl.createProgram();
    for(const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
      const shader=gl.createShader(type);
      gl.shaderSource(shader,source);gl.compileShader(shader);
      if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
      gl.attachShader(p,shader);gl.deleteShader(shader);
    }
    gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    return Object.fromEntries('mvp viewport width kind lower upper eye solid opacity mapped limits ramp planeOrigin planeU planeV'.split(' ')
      .map(name=>[name,gl.getUniformLocation(p,name)]));
  }

  // Screen-space ribbons support widths above the 1px WebGL line limit.
  // Two vertices share each center point. Null separators break the strip.
  function geometry(t,kind){
    const {x,y,z}=t,n=x.length,lines=kind===1;
    const xyz=new Float32Array(n*(lines?6:3)),dir=new Float32Array(xyz.length);
    const ids=new Uint32Array(kind===0?3*t.i.length:lines?n*6:0);
    let count=0;
    for(let a=0;a<n;a++){
      const p=a*(lines?6:3);
      if(x[a]==null)continue;
      xyz[p]=x[a];xyz[p+1]=y[a];xyz[p+2]=z[a];
      if(!lines)continue;
      const prev=x[a-1]==null?a:a-1,next=x[a+1]==null?a:a+1;
      xyz[p+3]=x[a];xyz[p+4]=y[a];xyz[p+5]=z[a];
      dir[p]=dir[p+3]=x[next]-x[prev];
      dir[p+1]=dir[p+4]=y[next]-y[prev];
      dir[p+2]=dir[p+5]=z[next]-z[prev];
      if(prev!==a){
        const j=2*a;
        ids[count++]=j-2;ids[count++]=j-1;ids[count++]=j;
        ids[count++]=j;ids[count++]=j-1;ids[count++]=j+1;
      }
    }
    if(kind===0){
      for(let f=0;f<t.i.length;f++){
        const a=t.i[f]*3,b=t.j[f]*3,c=t.k[f]*3;
        ids[count++]=t.i[f];ids[count++]=t.j[f];ids[count++]=t.k[f];
        const u=xyz[b]-xyz[a],v=xyz[b+1]-xyz[a+1],w=xyz[b+2]-xyz[a+2];
        const r=xyz[c]-xyz[a],s=xyz[c+1]-xyz[a+1],q=xyz[c+2]-xyz[a+2];
        const nx=v*q-w*s,ny=w*r-u*q,nz=u*s-v*r;
        for(const p of [a,b,c]){dir[p]+=nx;dir[p+1]+=ny;dir[p+2]+=nz;}
      }
    }
    return {xyz,dir,indices:ids.subarray(0,count)};
  }

  function rgb(hex){
    const v=parseInt(hex.slice(1),16);
    return [v>>16,(v>>8)&255,v&255];
  }
  function equal(a,b){
    if(a===b)return true;
    if(!a||!b||a.length!==b.length)return false;
    for(let i=0;i<a.length;i++)if(a[i]!==b[i])return false;
    return true;
  }
  function create(gl){
    const loc=program(gl),layers=new Map();
    let computeLIC;
    const stats={lic:0,geometry:0,scalars:0,palettes:0,draws:0};
    gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
    gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    gl.clearColor(1,1,1,1);
    gl.uniform1i(loc.ramp,0);
    // Even a solid-color draw must have a complete texture bound.
    function texture(bytes){
      const tex=gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D,tex);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,bytes.length/4,1,0,gl.RGBA,gl.UNSIGNED_BYTE,bytes);
      return tex;
    }
    const white=texture(new Uint8Array([255,255,255,255]));
    function remove(layer){
      gl.deleteVertexArray(layer.vao);
      for(const b of layer.buffers)gl.deleteBuffer(b);
      if(layer.tex)gl.deleteTexture(layer.tex);
    }
    function buffer(layer,index,data,width){
      const target=width?gl.ARRAY_BUFFER:gl.ELEMENT_ARRAY_BUFFER;
      const b=layer.buffers[index]??=gl.createBuffer();
      gl.bindBuffer(target,b);
      gl.bufferData(target,data,gl.STATIC_DRAW);
      if(width){
        gl.enableVertexAttribArray(index);
        gl.vertexAttribPointer(index,width,gl.FLOAT,false,0,0);
      }
    }

    function update(layer,t){
      const {kind}=layer;
      const style=t.line||t.marker||t;
      const map=t.intensity||(Array.isArray(style.color)?style.color:null);
      const color=map?'#ffffff':style.color;
      const opacity=t.opacity??style.opacity??1;
      const size=style.width??style.size??1;
      const lo=style.cmin??0,hi=style.cmax??1;
      const dt=layer.data;
      const changed=!dt||!equal(dt.x,t.x)||!equal(dt.y,t.y)||!equal(dt.z,t.z)||
        (kind===0&&(!equal(dt.i,t.i)||!equal(dt.j,t.j)||!equal(dt.k,t.k)));
      let dirty=changed||color!==layer.color||opacity!==layer.opacity||size!==layer.size||
        lo!==layer.lo||hi!==layer.hi||!!map!==layer.mapped;
      if(changed){
        const {xyz,dir,indices}=geometry(t,kind);
        gl.bindVertexArray(layer.vao);
        buffer(layer,0,xyz,3);
        buffer(layer,1,dir,3);
        if(kind!==2)buffer(layer,3,indices,0);
        gl.disableVertexAttribArray(2);
        layer.count=kind===2?t.x.length:indices.length;
        layer.values=null;
        stats.geometry++;
      }
      if(t.lic&&layer.lic!==t.lic){
        computeLIC??=licGPU.create(gl);
        const texture=computeLIC(t.lic);
        if(layer.tex)gl.deleteTexture(layer.tex);
        layer.tex=texture;layer.lic=t.lic;stats.lic++;dirty=true;
      }
      if(map&&!equal(layer.values,map)){
        gl.bindVertexArray(layer.vao);
        const values=new Float32Array(map.length*(kind===1?2:1));
        if(kind===1){
          for(let j=0;j<map.length;j++)values[j*2]=values[j*2+1]=map[j];
        }else values.set(map);
        buffer(layer,2,values,1);
        layer.values=map;
        stats.scalars++;dirty=true;
      }
      if(map&&style.colorscale!==layer.scale){
        const colors=style.colorscale.flatMap(pair=>[...rgb(pair[1]),255]);
        if(layer.tex)gl.deleteTexture(layer.tex);
        layer.tex=texture(new Uint8Array(colors));
        layer.scale=style.colorscale;
        stats.palettes++;dirty=true;
      }
      Object.assign(layer,{data:t,color,opacity,size,lo,hi,mapped:!!map});
      return dirty;
    }
    function sync(traces,newFrame){
      const active=new Set(),occurrences=new Map();
      let dirty=false;
      for(const t of traces){
        const id=t.uid||t.name,ordinal=occurrences.get(id)||0;
        occurrences.set(id,ordinal+1);
        const key=id+'#'+ordinal;
        let layer=layers.get(key);
        const visible=t.visible!==false&&t.x.length>0;
        if(!visible&&(!layer||newFrame||!t.x.length))continue;
        if(!layer){
          const kind=t.type==='mesh3d'?0:t.mode==='markers'?2:1;
          layer={kind,vao:gl.createVertexArray(),buffers:[]};
          layers.set(key,layer);
        }
        active.add(key);
        if(visible!==layer.visible)dirty=true;
        layer.visible=visible;
        if(visible&&update(layer,t))dirty=true;
      }
      for(const [k,l] of layers){
        if(!active.has(k)){remove(l);layers.delete(k);dirty=true;}
      }
      gl.bindVertexArray(null);
      return dirty;
    }
    function draw(view){
      const {width,height}=gl.canvas;
      gl.viewport(0,0,width,height);
      gl.depthMask(true);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      gl.uniformMatrix4fv(loc.mvp,false,view.matrix.toFloat32Array());
      gl.uniform2f(loc.viewport,width,height);
      gl.uniform3fv(loc.eye,view.eye);
      gl.uniform3fv(loc.lower,view.bounds.map(b=>b[0]-1e-6*Math.max(1,b[1]-b[0])));
      gl.uniform3fv(loc.upper,view.bounds.map(b=>b[1]+1e-6*Math.max(1,b[1]-b[0])));
      // Composite a flat LIC base below opaque markers as well as translucent lines.
      const flat=view.bounds[2][0]===view.bounds[2][1];
      for(const pass of flat?[-1,0,1]:[0,1]){
        if(pass)gl.enable(gl.BLEND);else gl.disable(gl.BLEND);
        gl.depthMask(pass===0);
        for(const layer of layers.values()){
          const order=flat&&layer.lic?-1:Number(layer.opacity<1);
          if(!layer.visible||layer.opacity<=0||order!==pass)continue;
          const {kind,size,color,opacity,lo,hi,mapped}=layer;
          gl.bindVertexArray(layer.vao);
          gl.uniform1i(loc.kind,layer.lic?3:kind);
          if(layer.lic){
            const {origin,u,v,size}=layer.lic;
            gl.uniform3fv(loc.planeOrigin,origin);
            gl.uniform3fv(loc.planeU,u.map(x=>x/size[0]));
            gl.uniform3fv(loc.planeV,v.map(x=>x/size[1]));
          }
          gl.uniform1f(loc.width,size*view.ratio);
          gl.uniform3fv(loc.solid,rgb(color).map(v=>v/255));
          gl.uniform1f(loc.opacity,opacity);
          gl.uniform1i(loc.mapped,mapped);
          gl.uniform2f(loc.limits,lo,hi);
          gl.bindTexture(gl.TEXTURE_2D,mapped||layer.lic?layer.tex:white);
          if(kind===2)gl.drawArrays(gl.POINTS,0,layer.count);
          else gl.drawElements(gl.TRIANGLES,layer.count,gl.UNSIGNED_INT,0);
        }
      }
      gl.bindVertexArray(null);gl.depthMask(true);
      stats.draws++;
    }
    return {sync,draw,stats};
  }
  return {create,geometry};
})();
if(typeof module!=='undefined')module.exports=flowGPU;
