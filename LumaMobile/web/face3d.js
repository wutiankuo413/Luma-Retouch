'use strict';
// X increases to the right, Y down the image and Z away from the camera.
// A regularized 3D fit uses MediaPipe's rigid pose and the per-photo vertex depths.
// The projection remains registered to the detected eyes, lips and jaw.
const FaceSurface=(()=>{
  const cache=new WeakMap();
  function normal(v){const n=Math.hypot(...v)||1;return v.map(a=>a/n)}
  function cross(a,b){return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]}
  function fit(p){
    if(cache.has(p))return cache.get(p);
    const mat=p[0]?.pose||[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1];
    const vertices=faceReference.vertices.map(([x,y,z])=>[
      mat[0]*x+mat[4]*y+mat[8]*z,
      -mat[1]*x-mat[5]*y-mat[9]*z,
      -mat[2]*x-mat[6]*y-mat[10]*z
    ]);
    const mean=[0,0,0],base=[0,0,0],n=vertices.length;
    const observed=vertices.map((q,i)=>[p[i].x,p[i].y,p[i].z||0]);
    for(let i=0;i<n;i++)for(let k=0;k<3;k++){mean[k]+=observed[i][k]/n;base[k]+=vertices[i][k]/n}
    let cov=0,variance=0;
    for(let i=0;i<n;i++)for(let k=0;k<3;k++){
      const d=vertices[i][k]-base[k];
      cov+=d*(observed[i][k]-mean[k]);variance+=d*d
    }
    const scale=cov/(variance||1);
    const mesh=vertices.map((q,i)=>q.map((v,k)=>{
      const projected=(v-base[k])*scale+mean[k],weight=k===2?(p[0].pose ? .30 : 1):.12;
      return projected*weight+observed[i][k]*(1-weight)
    }));
    const normals=mesh.map(()=>[0,0,0]);
    for(const [a,b,c] of faceReference.triangles){
      const v=cross(mesh[b].map((x,k)=>x-mesh[a][k]),mesh[c].map((x,k)=>x-mesh[a][k]));
      for(const id of [a,b,c])for(let k=0;k<3;k++)normals[id][k]+=v[k]
    }
    // Ensure the nose faces toward the viewer even for a reversed mesh winding.
    const sign=normals[1][2]>0?-1:1;
    for(let i=0;i<normals.length;i++)normals[i]=normal(normals[i]).map(t=>t*sign);
    const e=p[0].expression||{},yaw=limit(-mat[2],-.98,.98);
    const blink=[e.eyeBlinkRight||0,e.eyeBlinkLeft||0],smile=[e.mouthSmileRight||0,e.mouthSmileLeft||0];
    const sideScale=[0,1].map(i=>{
      const [inner,outer]=i?[362,263]:[133,33];
      const screen=Pt.dist(p[inner],p[outer]);
      const depth=Math.abs(mesh[inner][2]-mesh[outer][2]);
      const visibility=screen/(Math.hypot(screen,depth)||1);
      const far=Math.max(0,(i?1:-1)*yaw);
      return {visibility,weight:limit(1-.66*far*far-.43*(1-visibility),.26,1),
        blink:blink[i],smile:smile[i],squint:(i?e.eyeSquintLeft:e.eyeSquintRight)||0}
    });
    const value={mesh,normals,sideScale,yaw,pitch:mat[9],jaw:e.jawOpen||0,smile:Math.max(...smile)};
    cache.set(p,value);return value
  }
  function lighting(points,source,m,w,h,v){
    const {mesh,normals}=fit(source);
    const k=Math.hypot(m.a,m.b)||1;
    const intensity=normals.map(([x,y,z])=>{
      const nx=(m.a*x+m.c*y)/k,ny=(m.b*x+m.d*y)/k,nz=Math.max(0,-z);
      return ((v.fillKey||0)*.43*Math.pow(nz,.8)+(v.sideKey||0)*.42*nx-(v.topKey||0)*.40*ny+
        (v.relief||0)*.54*(nz-.68))*limit(nz*4,0,1)
    });
    const out=new Float32Array(w*h),depth=new Float32Array(w*h).fill(Infinity);
    for(const [i,j,k] of faceReference.triangles){
      const a=points[i],b=points[j],c=points[k],ux=b.x-a.x,uy=b.y-a.y,vx=c.x-a.x,vy=c.y-a.y;
      const det=ux*vy-uy*vx;
      if(Math.abs(det)<.001)continue;
      const left=Math.max(0,Math.floor(Math.min(a.x,b.x,c.x))),right=Math.min(w-1,Math.ceil(Math.max(a.x,b.x,c.x)));
      const top=Math.max(0,Math.floor(Math.min(a.y,b.y,c.y))),bottom=Math.min(h-1,Math.ceil(Math.max(a.y,b.y,c.y)));
      for(let y=top;y<=bottom;y++)for(let x=left;x<=right;x++){
        const dx=x+.5-a.x,dy=y+.5-a.y,u=(dx*vy-dy*vx)/det,t=(dy*ux-dx*uy)/det,s=1-u-t;
        if(u<0||t<0||s<0)continue;
        const pos=y*w+x,d=s*mesh[i][2]+u*mesh[j][2]+t*mesh[k][2];
        if(d>=depth[pos])continue;
        depth[pos]=d;out[pos]=s*intensity[i]+u*intensity[j]+t*intensity[k]
      }
    }
    // Feather triangle boundaries at the face contour and mouth openings.
    const r=Math.min(12,Math.max(1,Math.round(Math.min(w,h)*.009)));
    function blur(input,across){
      const result=new Float32Array(input.length),len=across?w:h,step=across?1:w;
      for(let row=0;row<(across?h:w);row++){
        const start=across?row*w:row;
        let sum=0;
        for(let i=-r;i<len;i++){
          if(i+r<len)sum+=input[start+(i+r)*step];
          if(i>r)sum-=input[start+(i-r-1)*step];
          if(i>=0)result[start+i*step]=sum/(2*r+1)
        }
      }
      return result
    }
    return blur(blur(out,true),false)
  }
  return {fit,lighting}
})();
