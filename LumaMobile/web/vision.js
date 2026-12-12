'use strict';
// Models, code and pixel data stay under the application's local origin.
const PortraitVision=(()=>{
  const root=new URL('vendor/vision/',document.baseURI).href;
  let runtime,current,currentKind,queue=Promise.resolve(),idle;
  const delay=()=>new Promise(resolve=>setTimeout(resolve,16));
  function dispose(){
    if(current){try{current.close()}catch{}}
    current=currentKind=null;
  }
  async function model(kind){
    if(current&&currentKind===kind)return current;
    dispose();
    const v=await import(root+'bundle.js');
    runtime??=await v.FilesetResolver.forVisionTasks(root.slice(0,-1));
    const [task,file,opts]={
      face:[v.FaceLandmarker,'face.task',{numFaces:6,minFaceDetectionConfidence:.39,minFacePresenceConfidence:.45,outputFaceBlendshapes:true,outputFacialTransformationMatrixes:true}],
      body:[v.PoseLandmarker,'pose.task',{numPoses:3,minPoseDetectionConfidence:.39,minPosePresenceConfidence:.42,outputSegmentationMasks:true}],
      cut:[v.ImageSegmenter,'person.tflite',{outputConfidenceMasks:true,outputCategoryMask:false}]
    }[kind];
    const response=await fetch(root+file);
    if(!response.ok)throw Error('Local model '+response.status);
    const modelAssetBuffer=new Uint8Array(await response.arrayBuffer());
    current=await task.createFromOptions(runtime,{baseOptions:{modelAssetBuffer,delegate:'CPU'},runningMode:'IMAGE',...opts});
    currentKind=kind;
    return current
  }
  function cropCanvas(img,x=0,y=0,w=img.width,h=img.height){
    const k=Math.min(1,960/Math.max(w,h)),c=document.createElement('canvas');
    c.width=Math.max(1,Math.round(w*k));c.height=Math.max(1,Math.round(h*k));
    const ctx=c.getContext('2d',{alpha:false});
    ctx.fillStyle='#aaa';ctx.fillRect(0,0,c.width,c.height);
    ctx.drawImage(img,x,y,w,h,0,0,c.width,c.height);
    return c
  }
  const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
  const pixels=(list,x,y,w,h)=>list.map(p=>({x:x+p.x*w,y:y+p.y*h,z:(p.z||0)*w,v:p.visibility??1}));
  // Trim isolated low-confidence islands, then align the transition to
  // local luminance edges with a two-pass guided filter.
  function refineMask(scores,w,h,src){
    const n=w*h,valid=new Uint8Array(n),stack=new Int32Array(n);
    const q=Float32Array.from(scores),lum=new Float32Array(n);
    const t=document.createElement('canvas');t.width=w;t.height=h;
    const ctx=t.getContext('2d');ctx.drawImage(src,0,0,w,h);
    const d=ctx.getImageData(0,0,w,h).data;
    for(let i=0;i<n;i++)lum[i]=(d[4*i]*.27+d[4*i+1]*.55+d[4*i+2]*.18)/255;
    for(let i=0;i<n;i++){
      if(valid[i]||q[i]<.19)continue;
      stack[0]=i;valid[i]=1;let count=1,peak=0;
      for(let j=0;j<count;j++){
        const k=stack[j];peak=Math.max(peak,q[k]);
        for(let u=0;u<4;u++){
          const id=k+(u===0?-w:u===1?w:u===2?1:-1);
          if(id<0||id>=n||valid[id]||q[id]<.19||u>=2&&Math.abs(k%w-id%w)>1)continue;
          stack[count++]=id;valid[id]=1
        }
      }
      if(count<n*.00085||peak<.48)for(let j=0;j<count;j++)q[stack[j]]=0
    }
    const rad=Math.max(3,Math.round(Math.min(w,h)*.012));
    const I=new Float64Array((w+1)*(h+1)),stride=w+1;
    function mean(arr,other){
      for(let y=0,i=0;y<h;y++){
        let sum=0;
        for(let x=0,j=(y+1)*stride+1;x<w;x++,j++,i++){
          sum+=other?arr[i]*other[i]:arr[i];I[j]=sum+I[j-stride]
        }
      }
      const out=new Float32Array(n);
      for(let y=0,i=0;y<h;y++){
        const a=Math.max(0,y-rad),b=Math.min(h,y+rad+1);
        for(let x=0;x<w;x++,i++){
          const l=Math.max(0,x-rad),r=Math.min(w,x+rad+1);
          out[i]=(I[b*stride+r]-I[b*stride+l]-I[a*stride+r]+I[a*stride+l])/((b-a)*(r-l))
        }
      }
      return out
    }
    const mu=mean(lum),pq=mean(q),varI=mean(lum,lum),cov=mean(lum,q);
    for(let i=0;i<n;i++){
      const slope=(cov[i]-mu[i]*pq[i])/(varI[i]-mu[i]*mu[i]+.00135);
      varI[i]=slope;cov[i]=pq[i]-mu[i]*slope
    }
    const m=mean(varI),b=mean(cov);
    for(let i=0;i<n;i++)q[i]=.24*q[i]+.76*(m[i]*lum[i]+b[i]);
    return q
  }
  function maskToCanvas(mask,source){
    const c=document.createElement('canvas');
    c.width=mask.width;c.height=mask.height;
    const ctx=c.getContext('2d'),frame=ctx.createImageData(c.width,c.height),d=frame.data;
    const raw=mask.getAsFloat32Array();
    const scores=source?refineMask(raw,c.width,c.height,source):raw;
    let coverage=0;
    for(let i=0;i<scores.length;i++){
      const t=Math.min(1,Math.max(0,source?(scores[i]-.26)/.48:(scores[i]-.16)/.68));
      d[4*i+3]=255*t*t*(3-2*t);coverage+=t
    }
    ctx.putImageData(frame,0,0);
    return coverage>scores.length*.001?c:null
  }
  async function detect(kind,img,box,valid){
    clearTimeout(idle);
    const task=await model(kind);
    if(!valid())return null;
    const W=img.width,H=img.height;
    const {x=0,y=0,w=W,h=H}=box||{};
    const src=cropCanvas(img,x,y,w,h);
    try{
      if(kind==='face'){
        const faces=[];
        function collect(input,left,top,width,height){
          const result=task.detect(input);
          for(const [i,points] of result.faceLandmarks.entries()){
            const p=pixels(points,left,top,width,height);
            const matrix=result.facialTransformationMatrixes?.[i]?.data;
            if(matrix)p[0].pose=Array.from(matrix);
            const scores=result.faceBlendshapes?.[i]?.categories||[];
            p[0].expression=Object.fromEntries(scores.filter(s=>/eyeBlink|eyeSquint|jawOpen|mouthSmile|mouthPucker|browDown/.test(s.categoryName)).map(s=>[s.categoryName,s.score]));
            const widthPx=distance(p[234],p[454]);
            if(widthPx<16||p[1].x<0||p[1].x>W||p[1].y<0||p[1].y>H)continue;
            if(faces.some(f=>distance(f[1],p[1])<.46*Math.max(widthPx,distance(f[234],f[454]))))continue;
            faces.push(p)
          }
        }
        collect(src,x,y,w,h);
        // Small or off-center subjects may disappear in a full-frame detection.
        if(!box&&(faces.length===0||distance(faces[0][234],faces[0][454])<.23*Math.max(w,h))){
          const d=Math.min(w,h)*.69;
          for(const k of [0,.5,1]){
            if(!valid()||faces.length>=6)break;
            const left=(w-d)*(w>=h?k:.5),top=(h-d)*(w<h?k:.5);
            const tile=cropCanvas(img,left,top,d,d);
            collect(tile,left,top,d,d);tile.width=1;
            await delay()
          }
        }
        return faces.sort((a,b)=>a[1].x-b[1].x).slice(0,6)
      }
      if(kind==='body'){
        let bodies=[];
        task.detect(src,result=>{
          for(let i=0;i<result.landmarks.length;i++){
            const p=pixels(result.landmarks[i],x,y,w,h);
            if(Math.max(p[11].v,p[12].v)<.4||Math.max(p[23].v,p[24].v)<.38)continue;
            if(Math.min(p[23].y,p[24].y)>H*1.1)continue;
            bodies.push({points:p,mask:result.segmentationMasks?.[i]?maskToCanvas(result.segmentationMasks[i]):null});
          }
        });
        return bodies.sort((a,b)=>a.points[23].x-b.points[23].x)
      }
      let output;
      task.segment(src,r=>{if(r.confidenceMasks?.length)output=maskToCanvas(r.confidenceMasks[0],src)});
      return output||null
    }finally{src.width=1;idle=setTimeout(dispose,35000)}
  }
  function get(kind,img,valid=()=>true,box=null){
    const go=async()=>{if(!valid())return null;await delay();return detect(kind,img,box,valid)};
    const job=queue.then(go,go);
    queue=job.catch(e=>{console.warn('Local analysis',kind,e);dispose()});
    return job
  }
  return {get,release:()=>queue.then(dispose)}
})();
