'use strict';
// WebGL is used for common preview controls. The native-size exporter always
// uses the deterministic CPU implementation, including fine-grained operations.
const GradeGPU=(()=>{
  let canvas,gl,program,tex,failed=false,mode='auto',last='待使用';
  try{mode=localStorage.getItem('prism.acceleration')||'auto'}catch{}
  const vertex=`#version 300 es
  void main(){
    vec2 p=vec2(float((gl_VertexID<<1)&2),float(gl_VertexID&2));
    gl_Position=vec4(p*2.0-1.0,0.,1.);
  }`;
  const fragment=`#version 300 es
  precision highp float;
  precision highp sampler2D;
  uniform sampler2D original;
  uniform vec4 gains;
  uniform vec4 color;
  uniform vec4 extra;
  uniform vec2 fx;
  out vec4 outPixel;
  void main(){
    ivec2 wh=textureSize(original,0);ivec2 pt=ivec2(gl_FragCoord.xy);
    vec4 raw=texelFetch(original,ivec2(pt.x,wh.y-1-pt.y),0);
    vec3 rgb=raw.rgb*255.;
    float light=dot(rgb,vec3(.2126,.7152,.0722)),t=light/255.;
    float spread=(max(max(rgb.r,rgb.g),rgb.b)-min(min(rgb.r,rgb.g),rgb.b))/255.;
    float factor=gains.x*gains.z*max(0.,1.+extra.w*.012*(1.-spread));
    float mid=light*gains.x+gains.y+extra.x*t*t*.85+extra.y*(1.-t)*(1.-t)*.85+extra.z*2.62*t*(1.-t);
    vec3 pixel=vec3(mid)+(rgb-vec3(light))*factor+color.rgb+vec3(1.,-.39,-.94)*color.a*(t-.5);
    vec2 uv=gl_FragCoord.xy/vec2(wh)-.5;
    float vig=max(.05,1.-fx.x*.022*max(0.,dot(uv,uv)-.075));
    pixel=(pixel*(1.-gains.w)+vec3(145.,144.,155.)*gains.w)*vig;
    outPixel=vec4(clamp(pixel/255.,0.,1.),raw.a);
  }`;
  function release(){
    if(gl&&!gl.isContextLost()){if(tex)gl.deleteTexture(tex);if(program)gl.deleteProgram(program)}
    if(canvas)canvas.width=1;gl=null;program=null;tex=null;canvas=null
  }
  function init(){
    canvas=makeCanvas();
    gl=canvas.getContext('webgl2',{premultipliedAlpha:false,antialias:false,depth:false,stencil:false,preserveDrawingBuffer:true});
    if(!gl)throw Error('WebGL 2 unavailable');
    canvas.addEventListener('webglcontextlost',()=>{failed=true;last='CPU · 图形上下文中断'});
    program=gl.createProgram();
    for(const [kind,text] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
      const s=gl.createShader(kind);gl.shaderSource(s,text);gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(program,s);gl.deleteShader(s)
    }
    gl.linkProgram(program);if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
    tex=gl.createTexture();gl.useProgram(program);gl.bindTexture(gl.TEXTURE_2D,tex);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);gl.disable(gl.DITHER)
  }
  function apply(ctx,p){
    if(mode==='cpu'||failed||p.sharp||p.structure||p.grain){last='CPU';return false}
    try{
      if(!gl)init();
      if(gl.isContextLost())throw Error('Context lost');
      const W=ctx.canvas.width,H=ctx.canvas.height;
      if(canvas.width!==W||canvas.height!==H){canvas.width=W;canvas.height=H}
      gl.viewport(0,0,W,H);gl.useProgram(program);
      gl.bindTexture(gl.TEXTURE_2D,tex);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,ctx.canvas);
      const u=k=>gl.getUniformLocation(program,k),gain=2**(p.contrast/110);
      gl.uniform4f(u('gains'),gain,128*(1-gain)+p.light*.93,Math.max(0,1+p.sat*.011),p.fade*.004);
      gl.uniform4f(u('color'),p.temp*.52+p.tint*.14,-p.tint*.35,-p.temp*.52+p.tint*.14,p.split);
      gl.uniform4f(u('extra'),p.high,p.shadow,p.lux,p.vibrance);gl.uniform2f(u('fx'),p.vignette,0);
      gl.drawArrays(gl.TRIANGLES,0,3);
      if(gl.getError()!==gl.NO_ERROR||gl.isContextLost())throw Error('Preview unavailable');
      ctx.save();ctx.globalCompositeOperation='copy';ctx.drawImage(canvas,0,0);ctx.restore();
      last='WebGL 2';return true
    }catch(err){failed=true;release();last='CPU · 自动回退';console.warn('Using CPU color preview',err);return false}
  }
  function toggle(){
    mode=mode==='cpu'?'auto':'cpu';failed=false;if(mode==='cpu')release();
    try{localStorage.setItem('prism.acceleration',mode)}catch{}
    schedule();tell(mode==='cpu'?'预览已切换为 CPU':'已开启自动图形加速')
  }
  return {get mode(){return mode},get status(){return last},apply,toggle,release}
})();
