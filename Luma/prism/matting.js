'use strict';
// Local MODNet portrait matte. Only the final white alpha mask is retained.
globalThis.PortraitMatting = (() => {
  const model = new URL('vendor/matting/modnet.onnx', document.baseURI).href;
  const tick = () => new Promise(resolve => setTimeout(resolve, 16));
  const canvas = (w, h) => {
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    return c;
  };

  function inputImage(img, phone) {
    // Preserve the aspect ratio; the exported model requires multiples of 32.
    const W = img.width, H = img.height;
    const k = Math.min((phone ? 416 : 512) / Math.min(W,H), (phone ? 608 : 768) / Math.max(W,H));
    const w = Math.max(64, Math.round(W*k/32)*32), h = Math.max(64, Math.round(H*k/32)*32);
    const image = canvas(w,h), context = image.getContext('2d', {alpha:false, willReadFrequently:true});
    context.fillStyle = '#bbb';
    context.fillRect(0,0,w,h);
    context.imageSmoothingQuality = 'high';
    context.drawImage(img,0,0,w,h);
    const rgba = context.getImageData(0,0,w,h).data, n = w*h;
    const rgb = new Float32Array(n*3);
    for(let i=0; i<n; i++) {
      rgb[i] = rgba[4*i] / 127.5 - 1;
      rgb[i+n] = rgba[4*i+1] / 127.5 - 1;
      rgb[i+2*n] = rgba[4*i+2] / 127.5 - 1;
    }
    image.width = 1;
    return {w,h,rgb};
  }

  async function infer(img, phone, report) {
    const ort = await getORT();
    const response = await fetch(model);
    if(!response.ok) throw new Error('无法读取本地发丝抠图模型');
    let session, input, output;
    try {
      session = await ort.InferenceSession.create(new Uint8Array(await response.arrayBuffer()), {
        executionProviders:['wasm'], graphOptimizationLevel:'all',
        enableCpuMemArena:false, enableMemPattern:false
      });
      const {w,h,rgb} = inputImage(img,phone);
      input = new ort.Tensor('float32',rgb,[1,3,h,w]);
      report('正在分离发丝和人像…');
      await tick();
      output = (await session.run({[session.inputNames[0]]:input}))[session.outputNames[0]];
      if(!output || output.data.length!==w*h) throw new Error('抠图尺寸异常');
      return {w,h,alpha:Float32Array.from(output.data)};
    } finally {
      output?.dispose();
      input?.dispose();
      if(session) await session.release();
    }
  }

  // Keep subject components and soft fringe. A weak disjoint island outside
  // the original person mask should not become a floating patch of background.
  function clean(raw,quick) {
    const {w,h,alpha} = raw, n = alpha.length;
    const seen = new Uint8Array(n), queue = new Int32Array(n);
    let core = 0, quickPixels;
    if(quick?.width>0 && quick?.height>0) {
      const c = canvas(w,h), ctx = c.getContext('2d');
      ctx.drawImage(quick,0,0,w,h);
      quickPixels = ctx.getImageData(0,0,w,h).data;
      c.width = 1;
    }
    for(let i=0;i<n;i++) {
      if(seen[i] || alpha[i]<.035) continue;
      let count=1, peak=0, supported=0;
      queue[0]=i;seen[i]=1;
      for(let j=0;j<count;j++) {
        const p=queue[j];
        if(alpha[p]>peak) peak=alpha[p];
        if(quickPixels?.[p*4+3]>180) supported++;
        for(let d=0;d<4;d++) {
          const q=p+(d===0?-w:d===1?w:d===2?-1:1);
          if(q<0 || q>=n || seen[q] || alpha[q]<.035 || (d>1 && Math.abs(p%w-q%w)>1)) continue;
          seen[q]=1;
          queue[count++]=q;
        }
      }
      if((count < n*.0008 && supported<count*.25) || peak<.11) {
        for(let j=0;j<count;j++) alpha[queue[j]]=0;
      } else if(peak>.75) core+=count;
    }
    if(core<n*.0015) throw new Error('未找到清晰的人像，请保留当前抠图或手动修边');
  }

  // Estimate alpha at an original image pixel by fitting a regularized local
  // linear RGB model. Work only in the transition band. This retains edges
  // between colors of similar luminance and avoids hard-thresholding hair.
  function guidedPixel(data, alpha, W, x, y, top, st, value, H) {
    let r=0,g=0,b=0,a=0,rr=0,gg=0,bb=0,rg=0,rb=0,gb=0,ra=0,ga=0,ba=0;
    let low=255,high=0,n=0;
    for(let v=-3;v<=3;v++) {
      const yy=Math.max(0,Math.min(H-1,y+st*v));
      for(let u=-3;u<=3;u++) {
        const xx=Math.max(0,Math.min(W-1,x+st*u)), idx=yy*W+xx;
        const k=4*(idx-top*W), R=data[k],G=data[k+1],B=data[k+2],A=alpha[idx];
        r+=R;g+=G;b+=B;a+=A;
        rr+=R*R;gg+=G*G;bb+=B*B;rg+=R*G;rb+=R*B;gb+=G*B;
        ra+=R*A;ga+=G*A;ba+=B*A;
        if(A>high)high=A;
        if(A<low)low=A;
        n++;
      }
    }
    if(high-low<7) return value;
    const norm=1/n;
    r*=norm;g*=norm;b*=norm;a*=norm;
    rr=rr*norm-r*r+49;gg=gg*norm-g*g+49;bb=bb*norm-b*b+49;
    rg=rg*norm-r*g;rb=rb*norm-r*b;gb=gb*norm-g*b;
    ra=ra*norm-r*a;ga=ga*norm-g*a;ba=ba*norm-b*a;
    const m00=gg*bb-gb*gb,m01=rb*gb-rg*bb,m02=rg*gb-rb*gg;
    const m11=rr*bb-rb*rb,m12=rg*rb-rr*gb,m22=rr*gg-rg*rg;
    const div=1/(rr*m00+rg*m01+rb*m02);
    const k=4*((y-top)*W+x);
    const corr=(data[k]-r)*(m00*ra+m01*ga+m02*ba)
      +(data[k+1]-g)*(m01*ra+m11*ga+m12*ba)
      +(data[k+2]-b)*(m02*ra+m12*ga+m22*ba);
    const pred=Math.min(high+4,Math.max(low-4,a+corr*div));
    const mix=.48+.30*Math.min(1,(high-low)/150);
    return value+(pred-value)*mix;
  }

  async function refine(img, raw, phone) {
    const {w,h,alpha}=raw;
    const scale=Math.min(1,(phone?1792:2200)/Math.max(img.width,img.height));
    const W=Math.max(1,Math.round(img.width*scale)), H=Math.max(1,Math.round(img.height*scale));
    const tiny=canvas(w,h), tinyCtx=tiny.getContext('2d'), coarse=tinyCtx.createImageData(w,h);
    for(let i=0;i<w*h;i++)coarse.data[4*i+3]=255*alpha[i];
    tinyCtx.putImageData(coarse,0,0);
    const final=canvas(W,H), ctx=final.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(tiny,0,0,W,H);
    tiny.width=1;
    const a=new Uint8Array(W*H);
    const stripe=128;
    for(let start=0;start<H;start+=stripe) {
      const data=ctx.getImageData(0,start,W,Math.min(stripe,H-start)).data;
      for(let i=0;i<data.length;i+=4)a[start*W+i/4]=data[i+3];
    }
    const step=Math.max(1,Math.round(.87*Math.min(W/w,H/h))), border=3*step;
    const photo=canvas(W,stripe+2*border), c=photo.getContext('2d',{willReadFrequently:true});
    c.imageSmoothingQuality='high';
    let last=performance.now();
    for(let start=0;start<H;start+=stripe) {
      const end=Math.min(H,start+stripe), top=Math.max(0,start-border);
      const rows=Math.min(H,end+border)-top;
      c.clearRect(0,0,W,photo.height);
      c.drawImage(img,0,-top,W,H);
      const colors=c.getImageData(0,0,W,rows).data;
      const frame=ctx.createImageData(W,end-start), out=frame.data;
      for(let y=start,pos=0;y<end;y++)for(let x=0;x<W;x++,pos+=4) {
        const i=y*W+x;
        let v=a[i];
        if(v>2 && v<253) v=guidedPixel(colors,a,W,x,y,top,step,v,H);
        // Suppress low-opacity haze without binarizing isolated bright strands.
        const q=Math.max(0,Math.min(1,(v-8)/240));
        out[pos]=out[pos+1]=out[pos+2]=255;
        out[pos+3]=255*q*(.24+.76*q*(3-2*q));
      }
      ctx.putImageData(frame,0,start);
      if(performance.now()-last>40){await tick();last=performance.now()}
    }
    photo.width=1;
    return final;
  }

  async function get(img,quickMask,report=()=>{}) {
    if(!img?.width||!img?.height)throw new Error('请先导入照片');
    const phone=!!window.PrismNative;
    report('正在加载本地发丝模型…');
    await tick();
    const raw=await infer(img,phone,report);
    clean(raw,quickMask);
    report('正在按原图颜色修细边…');
    await tick();
    return refine(img,raw,phone);
  }
  return {get};
})();
