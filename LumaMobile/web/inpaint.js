'use strict';
// Local large-area repair. The input mask is straight alpha (opaque means remove).
const PortraitInpaint=(()=>{
  const clamp=(n,l,h)=>n<l?l:n>h?h:n;
  const pause=()=>new Promise(r=>setTimeout(r,18));
  const surface=(w,h)=>{if(typeof document==='undefined')return new OffscreenCanvas(w,h);const c=document.createElement('canvas');c.width=w;c.height=h;return c};
  const read=c=>c.getContext('2d',{willReadFrequently:true});
  const scaled=(source,box,w,h)=>{
    const c=surface(w,h),ctx=read(c);ctx.imageSmoothingQuality='high';
    ctx.drawImage(source,box.x,box.y,box.w,box.h,0,0,w,h);
    const frame=ctx.getImageData(0,0,w,h);c.width=1;return frame
  };
  function region(mask){
    const {width:W,height:H}=mask,m=read(mask);
    const strip=Math.max(1,Math.floor(300000/W));
    let l=W,t=H,r=-1,b=-1,n=0;
    for(let y=0;y<H;y+=strip){
      const rows=Math.min(strip,H-y);
      const p=m.getImageData(0,y,W,rows).data;
      for(let i=3;i<p.length;i+=4){
        if(!p[i])continue;
        const j=(i-3)>>2,x=j%W,py=y+(j/W|0);
        l=Math.min(l,x);t=Math.min(t,py);r=Math.max(r,x);b=Math.max(b,py);n++
      }
    }
    if(!n)throw Error('请先涂抹要消除的区域');
    if(n>=.87*W*H)throw Error('涂抹范围太大，请留出一些周围背景');
    // Give the model enough unmasked context on both sides of the selection.
    const span=Math.max(r-l+1,b-t+1),size=Math.ceil(Math.max(128,span*2.6));
    const w=Math.min(W,size),h=Math.min(H,size);
    return {x:clamp((l+r+1-w)>>1,0,W-w),y:clamp((t+b+1-h)>>1,0,H-h),w,h}
  }
  function exclusion(mask,box,w,h){
    // Max-pooling retains narrow brush strokes even on large camera photos.
    const m=read(mask),out=new Uint8Array(w*h);
    const strip=Math.max(1,Math.floor(300000/box.w));
    for(let row=0;row<box.h;row+=strip){
      const rows=Math.min(strip,box.h-row);
      const p=m.getImageData(box.x,box.y+row,box.w,rows).data;
      for(let y=0,i=3;y<rows;y++){
        const a=Math.floor((row+y)*h/box.h),b=Math.max(a+1,Math.floor((row+y+1)*h/box.h));
        for(let x=0;x<box.w;x++,i+=4){
          if(!p[i])continue;
          const l=Math.floor(x*w/box.w),r=Math.max(l+1,Math.floor((x+1)*w/box.w));
          for(let j=a;j<b;j++)out.fill(1,j*w+l,j*w+r)
        }
      }
    }
    return out
  }
  function expand(mask,w,h,d){
    const mid=new Uint8Array(mask.length),result=new Uint8Array(mask.length);
    for(let y=0;y<h;y++){
      let sum=0;
      for(let x=-d;x<w;x++){
        if(x+d<w)sum+=mask[y*w+x+d];
        if(x>d)sum-=mask[y*w+x-d-1];
        if(x>=0&&sum)mid[y*w+x]=1
      }
    }
    for(let x=0;x<w;x++){
      let sum=0;
      for(let y=-d;y<h;y++){
        if(y+d<h)sum+=mid[(y+d)*w+x];
        if(y>d)sum-=mid[(y-d-1)*w+x];
        if(y>=0&&sum)result[y*w+x]=1
      }
    }
    return result
  }
  // Keep WASM inference bounded independently of output dimensions. MI-GAN
  // receives known=255 / hole=0, RGB uint8, NCHW. Mirror padding avoids
  // distorting wide or tall source regions into a square.
  async function neural(source,mask,box,report,shared){
    const ort=await getORT();
    const N=512,k=N/Math.max(box.w,box.h);
    const w=clamp(Math.round(box.w*k),1,N),h=clamp(Math.round(box.h*k),1,N);
    const pixels=scaled(source,box,w,h),img=pixels.data;
    const unknown=expand(exclusion(mask,box,w,h),w,h,5);
    const n=N*N,colors=new Uint8Array(n*3),known=new Uint8Array(n);
    const xo=(N-w)>>1,yo=(N-h)>>1;
    const reflect=(j,s)=>{const i=j<0?-j-1:j;return i%s===i?i:Math.min(i%(2*s),2*s-1-i%(2*s))};
    for(let y=0,p=0;y<N;y++){
      const offset=reflect(y-yo,h)*w;
      for(let x=0;x<N;x++,p++){
        const j=offset+reflect(x-xo,w);
        known[p]=unknown[j]?0:255;
        colors[p]=img[4*j];colors[p+n]=img[4*j+1];colors[p+2*n]=img[4*j+2]
      }
    }
    if(!shared.model){
      const url=globalThis.repairFiles?.model||new URL('vendor/inpaint/migan.onnx',globalThis.location.href);
      const response=await fetch(url);if(!response.ok)throw Error('缺少本地消除模型');
      const bytes=new Uint8Array(await response.arrayBuffer());
      shared.model=await ort.InferenceSession.create(bytes,{
        executionProviders:['wasm'],graphOptimizationLevel:'all',enableCpuMemArena:false
      })
    }
    const session=shared.model;
    const inputs={
      image:new ort.Tensor('uint8',colors,[1,3,N,N]),
      mask:new ort.Tensor('uint8',known,[1,1,N,N])
    };
    let output;
    try{
      report('正在根据周围画面补全内容…');await pause();
      output=await session.run(inputs);
      const tensor=output[session.outputNames[0]];
      if(tensor.type!=='uint8'||tensor.data.length!==n*3)throw Error('模型输出尺寸不符');
      const data=tensor.data;
      for(let y=0,i=0;y<h;y++)for(let x=0,j=(y+yo)*N+xo;x<w;x++,j++,i+=4){
        img[i]=data[j];img[i+1]=data[j+n];img[i+2]=data[j+2*n];img[i+3]=255
      }
      return pixels
    }finally{
      for(const tensor of [...Object.values(inputs),...Object.values(output||{})])tensor.dispose?.();
    }
  }
  // Build a pyramid from known pixels only. Keeping a conservative mask in
  // each layer prevents colors from the unwanted object entering the search.
  function reduce(level){
    const {w,h,d,hole}=level,W=Math.ceil(w/2),H=Math.ceil(h/2);
    const pixels=new Uint8ClampedArray(W*H*4),bits=new Uint8Array(W*H);
    for(let y=0,y2=0;y<h;y+=2,y2++)for(let x=0;x<w;x+=2){
      const to=y2*W+(x>>1);
      let r=0,g=0,b=0,total=0,unknown=0;
      for(let j=y;j<Math.min(h,y+2);j++)for(let i=x;i<Math.min(w,x+2);i++){
        const from=j*w+i;
        if(hole[from]){unknown++;continue}
        r+=d[4*from];g+=d[4*from+1];b+=d[4*from+2];total++
      }
      bits[to]=unknown?1:0;
      if(total){pixels[4*to]=r/total;pixels[4*to+1]=g/total;pixels[4*to+2]=b/total}
      pixels[4*to+3]=255
    }
    return {w:W,h:H,d:pixels,hole:bits}
  }
  function initialize(level,prev){
    const {w,h,d,hole}=level;
    const first=new Int32Array(w*h),centers=new Int32Array(w*h);
    let count=0;
    for(let i=0;i<w*h;i++)if(!hole[i]){first[i]=i+1;centers[count++]=i}
    if(!count)return false;
    // Interior initialization from the nearest known color. It is replaced
    // by the propagated correspondence field at all finer resolutions.
    if(!prev){
      for(let j=0;j<count;j++){
        const i=centers[j],x=i%w,y=(i/w)|0;
        for(const k of [x>0?i-1:i,x<w-1?i+1:i,y>0?i-w:i,y<h-1?i+w:i]){
          if(first[k])continue;
          first[k]=first[i];centers[count++]=k
        }
      }
    }
    const match=new Int32Array(w*h);match.fill(-1);
    for(let i=0;i<w*h;i++)if(hole[i]){
      const x=i%w,y=i/w|0;
      const j=prev?(y>>1)*prev.w+(x>>1):first[i]-1;
      const colors=prev?prev.d:d;
      d[4*i]=colors[4*j];d[4*i+1]=colors[4*j+1];d[4*i+2]=colors[4*j+2];d[4*i+3]=255;
      if(prev&&prev.match[j]>=0){
        const src=prev.match[j];
        const xx=2*(src%prev.w)+(x&1),yy=2*(src/prev.w|0)+(y&1);
        if(xx<w&&yy<h)match[i]=yy*w+xx
      }
    }
    level.match=match;return true
  }
  function solve(level,rand){
    const {w,h,d,hole,match}=level;
    const n=w*h,valid=new Uint8Array(n),available=new Int32Array(n),holes=new Int32Array(n);
    const radius=2;
    let total=0,size=0;
    const forbid=expand(hole,w,h,radius);
    for(let i=0;i<n;i++){
      const x=i%w,y=i/w|0;
      if(hole[i])holes[total++]=i;
      else if(!forbid[i]&&x>=radius&&x<w-radius&&y>=radius&&y<h-radius){
        valid[i]=1;available[size++]=i
      }
    }
    if(size<2)return;
    const work=new Uint8ClampedArray(d);
    const patch=[0,-1,1,-w,w,-w-1,-w+1,w-1,w+1,-2,2,-2*w,2*w,-2*w-2,-2*w+2,2*w-2,2*w+2];
    const drift=2.4/(w*w+h*h);
    let idx=0,tx=0,ty=0,best=-1,score=Infinity;
    function attempt(j){
      if(!valid[j]||j===best)return;
      const sx=(j%w)-tx,sy=(j/w|0)-ty;
      let dist=drift*(sx*sx+sy*sy);
      const interior=tx>=2&&tx<w-2&&ty>=2&&ty<h-2;
      for(let k=0;k<patch.length;k++){
        const a=idx+patch[k],b=j+patch[k];
        if(!interior&&(a<0||a>=n||Math.abs(a%w-tx)>2))continue;
        const rr=d[4*a]-d[4*b],gg=d[4*a+1]-d[4*b+1],bb=d[4*a+2]-d[4*b+2];
        dist+=(rr*rr+gg*gg*2+bb*bb)*(hole[a]?1:5);
        if(dist>=score)return
      }
      score=dist;best=j
    }
    const passes=w*h<12000?6:3;
    for(let pass=0;pass<passes;pass++){
      const dir=(pass%2)?-1:1;
      for(let index=0;index<total;index++){
        idx=holes[dir>0?index:total-index-1];tx=idx%w;ty=idx/w|0;
        best=-1;score=Infinity;
        attempt(match[idx]);
        const neighbor=idx-dir,above=idx-w*dir;
        if((dir>0?tx>0:tx<w-1)&&match[neighbor]>=0)attempt(match[neighbor]+dir);
        if(match[above]>=0)attempt(match[above]+dir*w);
        if(best<0||pass<2)attempt(available[Math.floor(rand()*size)]);
        if(score>1)for(let span=Math.max(w,h)>>1;span>0;span>>=1){
          const x=(best%w)+Math.floor(rand()*(2*span+1))-span;
          const y=(best/w|0)+Math.floor(rand()*(2*span+1))-span;
          if(x>=0&&y>=0&&x<w&&y<h)attempt(y*w+x)
        }
        match[idx]=best
      }
      // Vote overlapping best patches instead of pasting isolated samples.
      for(let n=0;n<total;n++){
        const i=holes[n],x=i%w;
        let r=0,g=0,b=0,count=0;
        const weight=pass===passes-1?3:1;
        for(let k=0;k<9;k++){
          const offset=patch[k],q=i+offset;
          if(match[q]==null||match[q]<0||Math.abs(q%w-x)>1)continue;
          const sample=4*(match[q]-offset),a=k===0?weight:1;
          r+=a*d[sample];g+=a*d[sample+1];b+=a*d[sample+2];count+=a
        }
        if(count){work[i*4]=r/count;work[i*4+1]=g/count;work[i*4+2]=b/count}
      }
      d.set(work)
    }
  }
  async function patches(source,mask,box,report){
    const max=globalThis.PrismNative?380:520;
    const k=Math.min(1,max/Math.max(box.w,box.h));
    const w=Math.max(1,Math.round(box.w*k)),h=Math.max(1,Math.round(box.h*k));
    const frame=scaled(source,box,w,h),raw=exclusion(mask,box,w,h);
    let bits=expand(raw,w,h,1);if(!bits.includes(0))bits=raw;
    const layers=[{w,h,d:frame.data,hole:bits}];
    while(Math.min(layers[0].w,layers[0].h)>24&&layers.length<6)layers.unshift(reduce(layers[0]));
    let seed=0x1fba9e12;
    function rand(){seed^=seed<<13;seed^=seed>>>17;seed^=seed<<5;return (seed>>>0)/4294967296}
    let prev=null;
    for(let index=0;index<layers.length;index++){
      const level=layers[index];
      report('匹配背景纹理 '+(index+1)+' / '+layers.length);await pause();
      if(!initialize(level,prev))continue;
      solve(level,rand);prev=level
    }
    if(!prev)throw Error('没有足够的背景，请缩小消除范围');
    return frame
  }
  // Locate long straight features crossing a known edge. Estimate their
  // trajectories from contrast on both sides, rejecting one-sided shadows.
  function guideLines(pixel,l,r,y,sign,depth){
    const lines=[];
    for(let x=l+4;x<r-4;x++){
      let best=0,slope=0;
      for(let a=-22;a<=22;a++){
        const k=a/32;
        let dark=0,bright=0,first=0;
        for(let t=0;t<depth;t+=2){
          const u=Math.round(x+k*t),v=y+sign*t;
          const center=(pixel(u-1,v)+2*pixel(u,v)+pixel(u+1,v))*.25;
          const diff1=pixel(u-5,v)-center,diff2=pixel(u+5,v)-center;
          dark+=clamp(Math.min(diff1,diff2),-30,65);
          bright+=clamp(-Math.max(diff1,diff2),-30,65);
          if(t<10)first+=Math.max(0,Math.min(diff1,diff2),-Math.max(diff1,diff2))
        }
        const score=2*Math.max(dark,bright)/depth;
        if(score>best&&first>36){best=score;slope=k}
      }
      if(best>10)lines.push({x,slope,best})
    }
    const peaks=[];
    for(const item of lines.sort((a,b)=>b.best-a.best)){
      if(peaks.every(p=>Math.abs(p.x-item.x)>19))peaks.push(item)
    }
    return peaks.sort((a,b)=>a.x-b.x)
  }

  function extendLines(source,dst,holes,w,h,vertical){
    const W=vertical?h:w,H=vertical?w:h,index=(x,y)=>vertical?x*w+y:y*w+x;
    let left=W,right=-1,top=H,bottom=-1;
    for(let y=0;y<H;y++)for(let x=0;x<W;x++){
      if(!holes[index(x,y)])continue;
      left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y)
    }
    const span=right-left+1,high=bottom-top+1;
    if(span<88||high<88)return;
    const band=Math.min(left,W-right-1,Math.round(.23*span));
    if(band<20)return;
    function value(x,y){
      const j=4*index(x,y);return (source[j]+2*source[j+1]+source[j+2])*.25
    }
    for(const sign of [1,-1]){
      const edge=sign===1?bottom+1:top-1;
      const open=sign===1?H-edge:edge+1;
      const depth=Math.min(open,Math.round(high*.2),88);
      if(depth<25)continue;
      const max=Math.min(Math.floor(high*.31),128);
      // Continue structure only as far as the next matching cross-line.
      const profiles=new Float32Array(max*2);
      for(let k=0;k<max;k++){
        const y=edge-sign*k;
        for(let a=1;a<=band;a++){
          profiles[k]+=value(left-a,y)/band;
          profiles[max+k]+=value(right+a,y)/band
        }
      }
      let score=0,limit=0;
      for(let j=9;j<max-3;j++){
        const gradient=k=>profiles[k-2]+profiles[k-1]-profiles[k]-profiles[k+1];
        const a=gradient(j),b=gradient(j+max);
        if(a*b<=0)continue;
        const t=Math.min(Math.abs(a),Math.abs(b));
        if(t>score){score=t;limit=j-1}
      }
      if(score<36||limit<13)continue;
      const paths=guideLines(value,left,right,edge,sign,depth).filter(q=>q.best>=16);
      if(!paths.length)continue;
      const smooth=u=>{const t=clamp(u,0,1);return t*t*(3-2*t)};
      for(let j=1;j<=limit;j++){
        const y=edge-sign*j;
        const offset=Math.min(depth-1,Math.round((j-1)*Math.min(.82,(depth-1)/limit)));
        const sy=edge+sign*offset;
        let a=0;
        for(let x=left;x<=right;x++){
          const p=index(x,y);if(!holes[p])continue;
          while(a<paths.length&&paths[a].x-j*paths[a].slope<x)a++;
          const previous=paths[Math.max(0,a-1)],next=paths[Math.min(paths.length-1,a)];
          const ux=previous.x-j*previous.slope,vx=next.x-j*next.slope;
          const ratio=clamp((x-ux)/Math.max(1,vx-ux),0,1);
          const slope=previous.slope+(next.slope-previous.slope)*ratio;
          const src=x+slope*(j+offset),xx=Math.floor(src),f=src-xx;
          if(xx<0||xx>=W-1)continue;
          const a1=4*index(xx,sy),a2=4*index(xx+1,sy);
          const weight=smooth(Math.min(x-left+1,right-x+1)/35)*smooth((limit-j+2)/5);
          for(let c=0;c<3;c++){
            const ref=(1-f)*source[a1+c]+f*source[a2+c];
            dst[4*p+c]+=weight*(ref-dst[4*p+c])
          }
        }
      }
    }
  }
  // Recover image detail using the model as a guide. Overlapping donor tiles
  // are sampled from unmasked, full-resolution context around the selection.
  function retexture(source,mask,box,guide,ai,hd){
    const cap=hd?(globalThis.PrismNative?1500:2080):(globalThis.PrismNative?1230:1450);
    const scale=Math.min(1,cap/Math.max(box.w,box.h));
    const w=Math.max(1,Math.round(box.w*scale)),h=Math.max(1,Math.round(box.h*scale));
    if(w<90||h<90)return guide;
    const holes=exclusion(mask,box,w,h);
    let count=0;
    for(let i=0;i<holes.length;i++)count+=holes[i];
    if(count<1500)return guide;
    const original=scaled(source,box,w,h).data;
    const pc=surface(guide.width,guide.height);read(pc).putImageData(guide,0,0);
    const result=scaled(pc,{x:0,y:0,w:pc.width,h:pc.height},w,h),dst=result.data;
    pc.width=1;
    const cell=clamp(Math.round(Math.min(w,h)/165),3,9);
    const W=Math.ceil(w/cell),H=Math.ceil(h/cell),n=W*H;
    const want=new Float32Array(n*3),base=new Float32Array(n*3);
    const blocked=new Uint8Array(n),bounds=expand(holes,w,h,2);
    // Block means over observed and predicted pixels distinguish true subject
    // boundaries from hallucinated colors inside a large erased region.
    for(let y=0;y<H;y++)for(let x=0;x<W;x++){
      const id=y*W+x,k=3*id,ex=Math.min(w,(x+1)*cell),ey=Math.min(h,(y+1)*cell);
      let sum=0;
      for(let j=y*cell;j<ey;j++)for(let i=x*cell;i<ex;i++){
        const a=j*w+i,f=holes[a]?dst:original;
        if(bounds[a])blocked[id]=1;
        for(let c=0;c<3;c++){want[k+c]+=f[a*4+c];base[k+c]+=original[a*4+c]}
        sum++
      }
      for(let c=0;c<3;c++){want[k+c]/=sum;base[k+c]/=sum}
    }
    // If the two exposed edges carry matching bands, keep the donor
    // aligned to their axis. This preserves e.g. stair edges or a horizon.
    function continuity(vertical){
      const lanes=vertical?W:H,axis=vertical?H:W,step=vertical?W:1;
      const data=new Float32Array(lanes*6),ok=new Uint8Array(lanes);
      const average=new Float64Array(6);
      let count=0;
      for(let y=0;y<lanes;y++){
        const start=vertical?y:y*W;
        let left=0,right=axis-1;
        while(left<axis&&!blocked[start+left*step])left++;
        while(right>=left&&!blocked[start+right*step])right--;
        if(right-left<5||left<6||right>axis-7)continue;
        for(let i=1;i<=6;i++)for(let c=0;c<3;c++){
          data[6*y+c]+=base[3*(start+(left-i)*step)+c]/6;
          data[6*y+c+3]+=base[3*(start+(right+i)*step)+c]/6
        }
        ok[y]=1;count++;for(let c=0;c<6;c++)average[c]+=data[6*y+c]
      }
      if(count<8)return 0;
      let energy=0,cross=0;
      for(let y=0;y<lanes;y++)if(ok[y])for(let c=0;c<3;c++){
        const a=data[6*y+c]-average[c]/count,b=data[6*y+c+3]-average[c+3]/count;
        energy+=a*a+b*b;cross+=2*a*b
      }
      return clamp(cross/(energy+count*180),0,1)
    }
    const rowTrust=continuity(false),columnTrust=continuity(true);
    const rowAligned=rowTrust>.46&&rowTrust>columnTrust+.18;
    const columnAligned=columnTrust>.46&&columnTrust>rowTrust+.18;


    const mean=new Float32Array(12),available=new Uint8Array(4);
    const guidance=new Float32Array(n*3),axes=new Float32Array(n);
    for(let y=0;y<H;y++)for(let x=0;x<W;x++){
      const p=y*W+x,k=3*p;
      if(!blocked[p]){for(let c=0;c<3;c++)guidance[k+c]=base[k+c];continue}
      mean.fill(0);available.fill(0);
      for(let dir=0;dir<4;dir++){
        const dx=dir<2?(dir?1:-1):0,dy=dir<2?0:(dir===2?-1:1);
        for(let u=x+dx,v=y+dy;u>=0&&u<W&&v>=0&&v<H;u+=dx,v+=dy){
          const j=v*W+u;if(blocked[j])continue;
          available[dir]++;
          for(let c=0;c<3;c++)mean[dir*3+c]+=base[3*j+c];
          if(available[dir]===7)break
        }
        if(available[dir])for(let c=0;c<3;c++)mean[dir*3+c]/=available[dir];
      }
      let best=0,axis=-1;
      for(let dir=0;dir<4;dir+=2){
        if(!available[dir]||!available[dir+1])continue;
        let delta=0,residual=0;
        for(let c=0;c<3;c++){
          const v=mean[dir*3+c],u=mean[dir*3+c+3];
          delta+=Math.abs(v-u);residual+=Math.abs(want[k+c]-(u+v)/2)
        }
        const trust=clamp(1-delta/148,0,1)*clamp(1-residual/355,.2,1);
        if(trust>best){best=trust;axis=dir}
      }
      if(rowAligned&&available[0]&&available[1]){axis=0;best=Math.max(best,.95)}
      if(columnAligned&&available[2]&&available[3]){axis=2;best=Math.max(best,.95)}
      axes[p]=axis===0?best:-best;
      for(let c=0;c<3;c++){
        const pred=want[k+c],prior=axis<0?pred:.5*(mean[axis*3+c]+mean[axis*3+c+3]);
        const gain=clamp(best*(ai?.60:.53)+Math.abs(pred-prior)*best*.009,0,.93);
        guidance[k+c]=pred+(prior-pred)*gain
      }
    }
    const radius=4,step=5,side=2*radius+1,span=side*cell;
    const bad=expand(blocked,W,H,radius);
    const candidates=[];
    for(let y=radius;y<H-radius-1;y+=2)for(let x=radius;x<W-radius-1;x+=2){
      const j=y*W+x;if(!bad[j])candidates.push(j)
    }
    if(candidates.length<10)return guide;
    const xCount=Math.ceil(W/step),yCount=Math.ceil(H/step);
    const cells=new Int32Array(xCount*yCount);cells.fill(-1);
    const reuse=new Float32Array(n);
    const costs=new Float32Array(cells.length);costs.fill(Infinity);
    const offsets=[0,-3,3,-3*W,3*W,-3*W-3,3*W-3,-3*W+3,3*W+3];
    const active=expand(blocked,W,H,radius);
    let tx=0,ty=0,cellId=0,id=0,ax=0,ay=0,best=Infinity,sourceId=-1;
    function score(q){
      const u=q%W,v=(q/W)|0;
      if(u<radius||u>=W-radius-1||v<radius||v>=H-radius-1||bad[q])return;
      const dx=u-tx,dy=v-ty;
      let energy=reuse[q]+.00075*(dx*dx+dy*dy)+ax*Math.abs(dx)+ay*Math.abs(dy);
      for(let k=0;k<offsets.length;k++){
        const a=id+offsets[k];if(a<0||a>=n||Math.abs(a%W-tx)>radius)continue;
        const b=q+offsets[k];
        const r=guidance[3*a]-base[3*b],g=guidance[3*a+1]-base[3*b+1],bl=guidance[3*a+2]-base[3*b+2];
        energy+=(Math.abs(r)+1.4*Math.abs(g)+Math.abs(bl))*(blocked[a]?1:1.8);
        if(energy>=best)return
      }
      best=energy;sourceId=q
    }
    for(let j=0;j<yCount;j++)for(let i=0;i<xCount;i++){
      tx=i*step;ty=j*step;id=ty*W+tx;cellId=j*xCount+i;
      if(!active[id])continue;
      best=Infinity;sourceId=-1;
      let axis=0,total=0;
      for(const off of offsets){
        const k=id+off;if(blocked[k]){axis+=axes[k];total++}
      }
      axis/=Math.max(1,total);
      ax=.16+Math.max(0,-axis)*4;ay=.16+Math.max(0,axis)*4;
      if(rowAligned)for(let x=radius;x<W-radius-1;x++)score(ty*W+x);
      if(columnAligned)for(let y=radius;y<H-radius-1;y++)score(y*W+tx);
      if(sourceId<0)for(let c=0;c<candidates.length;c++)score(candidates[c]);
      // Coherent offsets preserve long lines, pavers and repeating details.
      const bx=sourceId%W,by=sourceId/W|0;
      for(let v=by-1;v<=by+1;v++)for(let u=bx-1;u<=bx+1;u++)if((!rowAligned||v===ty)&&(!columnAligned||u===tx))score(v*W+u);
      const globalCost=best,globalSource=sourceId;
      best=globalCost*1.40+38;
      if(i&&cells[cellId-1]>=0)score(cells[cellId-1]+step);
      if(j&&cells[cellId-xCount]>=0)score(cells[cellId-xCount]+step*W);
      if(sourceId===globalSource)best=globalCost;
      cells[cellId]=sourceId;costs[cellId]=best;
      for(let u=-4;u<=4;u++)for(let v=-4;v<=4;v++)reuse[sourceId+u+v*W]+=Math.max(0,1-Math.hypot(u,v)/4.8)*135
    }
    const weights=new Float32Array(span);
    for(let i=0;i<span;i++){
      const d=Math.min(i+.5,span-i-.5)/(cell*3);
      weights[i]=Math.min(1,d*d*d)
    }
    const sum=new Float32Array(w*h*4);
    const boundsWide=expand(holes.map(v=>1-v),w,h,Math.min(28,cell*3));
    const ring=expand(holes,w,h,cell);
    for(let j=0;j<yCount;j++)for(let i=0;i<xCount;i++){
      const index=j*xCount+i,donor=cells[index];if(donor<0)continue;
      const px=(i*step-radius)*cell,py=(j*step-radius)*cell;
      const u=(donor%W-radius)*cell,v=((donor/W|0)-radius)*cell;
      const tx=clamp(i*step,0,W-1),ty=clamp(j*step,0,H-1);
      const delta=[0,1,2].map(ch=>clamp(guidance[(ty*W+tx)*3+ch]-base[donor*3+ch],-22,22)*.65);
      const quality=1/(50+costs[index]);
      for(let y=Math.max(0,-py);y<Math.min(h-py,span);y++){
        let q=(py+y)*w+px;
        for(let x=Math.max(0,-px);x<Math.min(w-px,span);x++){
          const point=q+x;if(!ring[point])continue;
          const k=4*point,a=4*((v+y)*w+u+x);
          const t=weights[y]*weights[x]*quality;
          sum[k+3]+=t;
          for(let ch=0;ch<3;ch++)sum[k+ch]+=t*(original[a+ch]+delta[ch])
        }
      }
    }
    for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i++){
      const j=i*4,den=sum[j+3];
      if(!den||!holes[i])continue;
      const u=3*((y/cell|0)*W+(x/cell|0));
      let diff=0;
      for(let ch=0;ch<3;ch++)diff+=Math.abs(sum[j+ch]/den-guidance[u+ch]);
      const k=(rowAligned||columnAligned)?.98:clamp(1-diff/650,.6,1)*(ai?.945:.978);
      for(let ch=0;ch<3;ch++)dst[j+ch]+=(sum[j+ch]/den-dst[j+ch])*k
    }
    // Match low frequency light and color on either side of the seam.
    // The correction fades over a short band inside the user's stroke.
    const border=Math.min(28,cell*3);
    for(let y=0;y<h;y++)for(let x=0;x<w;x++){
      const i=y*w+x,j=4*i;
      if(!holes[i]||!boundsWide[i])continue;
      let nr=0,ng=0,nb=0,norm=0;
      for(let dir=0;dir<4;dir++){
        const dx=dir<2?dir?1:-1:0,dy=dir<2?0:dir===2?1:-1;
        for(let t=1;t<border;t++){
          const a=x+t*dx,b=y+t*dy;if(a<0||b<0||a>=w||b>=h)break;
          const q=a+b*w;if(holes[q])continue;
          const r=Math.min(6,Math.round(1+t*.35));
          for(let shift=-r;shift<=r;shift++){
            const l=a+shift*dy,k=b+shift*dx;if(l<0||k<0||l>=w||k>=h)continue;
            const p=l+k*w,d=p*4,div=sum[d+3];
            if(holes[p]||!div)continue;
            const weight=((border-t)/border)**2/(1+Math.abs(shift));
            nr+=clamp(original[d]-sum[d]/div,-53,53)*weight;
            ng+=clamp(original[d+1]-sum[d+1]/div,-53,53)*weight;
            nb+=clamp(original[d+2]-sum[d+2]/div,-53,53)*weight;
            norm+=1/(1+Math.abs(shift))
          }
          break
        }
      }
      if(norm){dst[j]+=nr/norm;dst[j+1]+=ng/norm;dst[j+2]+=nb/norm}
    }

    if(rowAligned||columnAligned)extendLines(original,dst,holes,w,h,columnAligned);
    return result
  }
  // Start with the full context prediction. Re-run overlapping windows at a
  // smaller field of view. For a large hole, its coarse interior supplies the
  // context outside each window's repair core; never use the removed object.
  async function refineTiles(source,mask,box,guide,shared,report){
    const cap=globalThis.PrismNative?1200:1792;
    const k=Math.min(1,cap/Math.max(box.w,box.h));
    const w=Math.max(1,Math.round(box.w*k)),h=Math.max(1,Math.round(box.h*k));
    if(Math.min(w,h)<100)return guide;
    const bits=exclusion(mask,box,w,h);
    let x0=w,x1=0,y0=h,y1=0;
    for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i++)if(bits[i]){
      x0=Math.min(x,x0);x1=Math.max(x,x1);y0=Math.min(y,y0);y1=Math.max(y,y1)
    }
    const guideLayer=surface(guide.width,guide.height);read(guideLayer).putImageData(guide,0,0);
    const big=scaled(guideLayer,{x:0,y:0,w:guide.width,h:guide.height},w,h);
    const original=scaled(source,box,w,h);
    const seed=surface(w,h),ctx=read(seed),expanded=expand(bits,w,h,3);
    for(let i=0;i<w*h;i++)if(expanded[i]){
      for(let c=0;c<3;c++)original.data[i*4+c]=big.data[i*4+c]
    }
    ctx.putImageData(original,0,0);
    const nx=clamp(Math.ceil((x1-x0+1)/352),1,globalThis.PrismNative?2:3);
    const ny=clamp(Math.ceil((y1-y0+1)/352),1,globalThis.PrismNative?2:3);
    const sw=(x1-x0+1)/nx,sh=(y1-y0+1)/ny;
    const windows=[],pad=Math.max(8,Math.round(Math.min(sw,sh)*.15));
    for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
      const l=Math.max(0,Math.floor(x0+i*sw)-pad),r=Math.min(w,Math.ceil(x0+(i+1)*sw)+pad);
      const t=Math.max(0,Math.floor(y0+j*sh)-pad),b=Math.min(h,Math.ceil(y0+(j+1)*sh)+pad);
      let num=0;for(let y=t;y<b;y++)for(let x=l;x<r;x++)num+=bits[y*w+x];
      if(num<20)continue;
      const d=Math.max(116,Math.round(1.78*Math.max(r-l,b-t)));
      const width=Math.min(w,d),height=Math.min(h,d);
      windows.push({l,r,t,b,x:clamp(Math.round((r+l-width)/2),0,w-width),y:clamp(Math.round((b+t-height)/2),0,h-height),w:width,h:height})
    }
    shared.tiles=windows.length;
    const sum=new Float32Array(w*h*4);
    for(const [i,region] of windows.entries()){
      const {l,r,t,b}=region;
      const sub=surface(w,h),m=read(sub),piece=m.createImageData(r-l,b-t);
      for(let y=t,j=0;y<b;y++)for(let x=l;x<r;x++,j+=4)piece.data[j+3]=bits[y*w+x]*255;
      m.putImageData(piece,l,t);
      const status=()=>report('高清修补 · 区域 '+(i+1)+' / '+windows.length);
      status();await pause();
      const guess=await neural(seed,sub,region,status,shared);
      sub.width=1;
      const tile=surface(guess.width,guess.height);read(tile).putImageData(guess,0,0);
      const view=scaled(tile,{x:0,y:0,w:guess.width,h:guess.height},region.w,region.h).data;
      tile.width=1;
      for(let y=t;y<b;y++)for(let x=l;x<r;x++){
        const id=y*w+x;if(!bits[id])continue;
        const edge=clamp(Math.min(x-l+1,r-x,y-t+1,b-y)/pad,0,1);
        const off=4*((y-region.y)*region.w+x-region.x),p=id*4;
        const error=(Math.abs(view[off]-big.data[p])+Math.abs(view[off+1]-big.data[p+1])+Math.abs(view[off+2]-big.data[p+2]))/3;
        const weight=edge*edge*(3-2*edge)*clamp(1.15-error/50,.06,1);
        for(let c=0;c<3;c++)sum[p+c]+=view[off+c]*weight;
        sum[p+3]+=weight
      }
    }
    for(let j=0;j<sum.length;j+=4)if(sum[j+3]>0){
      const weight=.56*Math.min(sum[j+3],1);
      for(let c=0;c<3;c++)big.data[j+c]+=(sum[j+c]/sum[j+3]-big.data[j+c])*weight
    }
    seed.width=guideLayer.width=1;
    return big
  }
  // Diffuse low-frequency boundary residuals into the restored region.
  // Neumann-like clamping avoids importing hard lines from only one side.
  function softSeam(source,mask,box,frame){
    const {width:w,height:h,data:d}=frame;
    if(w<30||h<30)return;
    const raw=scaled(source,box,w,h).data,holes=exclusion(mask,box,w,h);
    const rim=[],N=w*h;
    const dist=new Uint8Array(N);dist.fill(255);
    for(let i=0;i<N;i++)if(!holes[i])dist[i]=0;
    for(let i=w;i<N;i++)if(holes[i])dist[i]=Math.min(dist[i],dist[i-1]+1,dist[i-w]+1);
    for(let i=N-1-w;i>=0;i--)if(holes[i])dist[i]=Math.min(dist[i],dist[i+1]+1,dist[i+w]+1);
    const band=clamp(Math.round(Math.min(w,h)*.014),5,18);
    for(let y=1;y<h-1;y++)for(let x=1,i=y*w+1;x<w-1;x++,i++)if(dist[i]&&dist[i]<band)rim.push(i);
    const correction=new Float32Array(N);
    for(let ch=0;ch<3;ch++){
      correction.fill(0);
      for(const i of rim){
        if(dist[i]!==1)continue;
        let n=0,delta=0;
        for(const k of [i-1,i+1,i-w,i+w])if(!holes[k]){
          const a=raw[k*4+ch]-d[i*4+ch];
          if(Math.abs(a)<53){n++;delta+=a}
        }
        if(n)correction[i]=clamp(delta/n,-20,20)
      }
      for(let n=0;n<band;n++){
        for(let j=0;j<rim.length;j++){
          const i=rim[n%2?rim.length-1-j:j];if(dist[i]===1)continue;
          correction[i]=.235*(correction[i-1]+correction[i+1]+correction[i-w]+correction[i+w])
        }
      }
      for(const i of rim)d[4*i+ch]+=.58*correction[i]*(1-dist[i]/band)
    }
  }

  function compose(source,mask,box,frame){
    const result=surface(source.width,source.height),ctx=read(result);
    ctx.drawImage(source,0,0);
    const tile=surface(frame.width,frame.height);read(tile).putImageData(frame,0,0);
    // Only allocate a strip of the original resolution at once. Compositing
    // against the original mask keeps every untargeted pixel unchanged.
    const rows=Math.max(1,Math.floor(380000/box.w));
    const strip=surface(box.w,Math.min(rows,box.h)),layer=read(strip);
    layer.imageSmoothingQuality='high';
    ctx.globalCompositeOperation='source-atop';
    for(let y=0;y<box.h;y+=rows){
      const count=Math.min(rows,box.h-y);
      layer.globalCompositeOperation='copy';layer.drawImage(tile,0,-y,box.w,box.h);
      layer.globalCompositeOperation='destination-in';
      layer.drawImage(mask,box.x,box.y+y,box.w,count,0,0,box.w,count);
      ctx.drawImage(strip,0,0,box.w,count,box.x,box.y+y,box.w,count)
    }
    ctx.globalCompositeOperation='source-over';
    tile.width=strip.width=1;
    return result
  }
  async function run(source,mask,report=()=>{},method='ai'){
    if(!source?.width||!source?.height||source.width!==mask?.width||source.height!==mask.height)
      throw Error('请使用与照片同尺寸的涂抹区域');
    if(typeof report!=='function')report=()=>{};
    const box=region(mask);
    const hd=method==='hd',shared={};
    let frame,fallback=false;
    if(method==='ai'||hd){
      report('正在加载本地消除模型…');await pause();
      try{
        frame=await neural(source,mask,box,report,shared);
        if(hd)frame=await refineTiles(source,mask,box,frame,shared,report)
      }
      catch(error){
        frame=null;
        fallback=true;console.warn('Local model unavailable',error);
        report('模型不可用，正在改用纹理修补…');await pause()
      }finally{await shared.model?.release()}
    }
    if(!frame)frame=await patches(source,mask,box,report);
    report('正在还原背景纹理…');await pause();
    frame=retexture(source,mask,box,frame,!fallback&&method!=='patch',hd);
    if(hd)softSeam(source,mask,box,frame);
    const result=compose(source,mask,box,frame);
    result.fallback=fallback;result.method=fallback?'patch':method;result.tiles=shared.tiles||0;return result
  }
  return {run}
})();







