'use strict';
// A cached render-to-texture pass. Orbiting the scene never retraces streamlines.
const licGPU=(()=>{
  const vertex=`#version 300 es
    out vec2 uv;
    void main(){
      uv=vec2(gl_VertexID==1?2.:0.,gl_VertexID==2?2.:0.);
      gl_Position=vec4(uv*2.-1.,0.,1.);
    }`;
  const fragment=`#version 300 es
    precision highp float;
    precision highp int;
    precision highp sampler2D;
    in vec2 uv;
    out vec4 result;
    uniform sampler2D field;
    uniform vec2 dims, pitch, delta;
    uniform int steps,seed;
    uniform float contrast;
    uniform bool rk4,colored;
    // Integer hashing gives the same noise coordinates across frames.
    float noiseAt(vec2 p){
      uvec2 b=uvec2(floor(p*dims));
      uint x=b.x*1664525u+b.y*1013904223u+uint(seed);
      x=(x^(x>>16u))*2246822519u;
      x=(x^(x>>13u))*3266489917u;
      return float(x^(x>>16u))/4294967296.;
    }
    vec4 sampleAt(vec2 p){
      return texture(field,p*(1.-pitch)+.5*pitch);
    }
    vec2 direction(vec2 p){
      vec4 s=sampleAt(p);
      float m=length(s.xy);
      return s.a<.5||m<1.e-6 ? vec2(0.) : s.xy/m;
    }
    void main(){
      vec4 value=sampleAt(uv);
      // A missing measurement is transparent. A valid stagnation point stays visible.
      if(value.a<.5){result=vec4(0.);return;}
      float sum=noiseAt(uv),weight=1.;
      for(int side=-1;side<=1;side+=2){
        vec2 pos=uv;
        vec2 h=float(side)*delta;
        for(int j=0;j<steps;j++){
          vec2 a=direction(pos);
          if(dot(a,a)<.01)break;
          if(rk4){
            vec2 b=direction(pos+.5*h*a);
            vec2 c=direction(pos+.5*h*b);
            vec2 d=direction(pos+h*c);
            if(min(dot(b,b),min(dot(c,c),dot(d,d)))<.01)break;
            a=(a+2.*b+2.*c+d)/6.;
          }
          pos+=h*a;
          if(any(lessThan(pos,vec2(0.)))||any(greaterThan(pos,vec2(1.)))||sampleAt(pos).a<.5)break;
          float w=1.-.75*float(j)/float(steps);
          sum+=w*noiseAt(pos);weight+=w;
        }
      }
      float l=weight==1. ? .5 : clamp(.5+contrast*sqrt(weight)*.59*(sum/weight-.5),.02,.98);
      float s=clamp(value.z/max(value.w,.001),0.,1.);
      vec3 base=mix(mix(vec3(.13,.26,.49),vec3(.06,.69,.69),smoothstep(0.,.55,s)),
                    vec3(1.,.76,.28),smoothstep(.5,1.,s));
      vec3 ink=mix(base*.3,vec3(1.),l*l);
      result=vec4(colored?mix(ink,base*l*1.65,.45):vec3(l),1.);
    }`;
  function create(gl){
    const program=gl.createProgram();
    for(const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
      const s=gl.createShader(type);
      gl.shaderSource(s,source);gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(program,s);gl.deleteShader(s);
    }
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
    const loc=name=>gl.getUniformLocation(program,name);
    const buffer=gl.createFramebuffer(),vao=gl.createVertexArray();
    function texture(w,h,values=null){
      const t=gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D,t);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
      for(const coord of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,coord,gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D,0,values?gl.RGBA16F:gl.RGBA8,w,h,0,gl.RGBA,values?gl.FLOAT:gl.UNSIGNED_BYTE,values);
      return t;
    }
    return function render({data,size,pixels,step,steps,method,contrast,color,seed}){
      const prev=gl.getParameter(gl.CURRENT_PROGRAM);
      const pitch=Math.max(...size)/pixels;
      const [w,h]=size.map(x=>Math.max(2,Math.round(x/pitch)));
      const out=texture(w,h);
      gl.bindFramebuffer(gl.FRAMEBUFFER,buffer);
      gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,out,0);
      const src=texture(data.width,data.height,data.pixels);
      try{
        if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('LIC 纹理不可用');
        gl.useProgram(program);gl.bindVertexArray(vao);
        gl.disable(gl.BLEND);gl.disable(gl.DEPTH_TEST);gl.viewport(0,0,w,h);
        gl.uniform2f(loc('dims'),w,h);
        gl.uniform2f(loc('pitch'),1/data.width,1/data.height);
        gl.uniform2f(loc('delta'),pitch*step/size[0],pitch*step/size[1]);
        gl.uniform1f(loc('contrast'),contrast);
        gl.uniform1i(loc('steps'),steps);gl.uniform1i(loc('seed'),seed);
        gl.uniform1i(loc('rk4'),method==='rk4');
        gl.uniform1i(loc('colored'),color==='speed');
        gl.drawArrays(gl.TRIANGLES,0,3);
      }finally{
        gl.deleteTexture(src);gl.bindFramebuffer(gl.FRAMEBUFFER,null);
        gl.bindVertexArray(null);gl.useProgram(prev);gl.enable(gl.DEPTH_TEST);
      }
      return out;
    };
  }
  return {create};
})();
