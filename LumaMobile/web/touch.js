'use strict';
// Projection is shared with the cropper. Strokes are stored in original image coordinates.
function pathBrush(ctx,points,r){
  ctx.lineCap='round';ctx.lineJoin='round';ctx.lineWidth=2*r;
  if(points.length===1){ctx.beginPath();ctx.arc(points[0].x,points[0].y,r,0,2*Math.PI);ctx.fill();return}
  ctx.beginPath();ctx.moveTo(points[0].x,points[0].y);
  for(let i=1;i<points.length;i++)ctx.lineTo(points[i].x,points[i].y);
  ctx.stroke()
}
function projectMark(mark,m){
  return {r:Math.max(1,mark.radius*Math.hypot(m.a,m.b)),pts:mark.points.map(([x,y])=>m.transformPoint({x,y}))}
}
function maskCanvas(c,img,s,a,local,band=null){
  const output=makeCanvas(),W=c.canvas.width,H=band?.height||c.canvas.height,m=band?.matrix||local;
  const k=Math.min(1,2200/Math.max(W,H));
  output.width=Math.max(1,Math.round(k*W));output.height=Math.max(1,Math.round(k*H));
  const ctx=output.getContext('2d');
  const mask=s.hair&&a.hair?a.hair:a.mask;
  if(mask){
    ctx.save();ctx.setTransform(m.a*k,m.b*k,m.c*k,m.d*k,m.e*k,m.f*k);
    ctx.drawImage(mask,0,0,img.width,img.height);ctx.restore()
  }else{ctx.fillRect(0,0,output.width,output.height)}
  if(s.edge)adjustBoundary(ctx,s.edge);
  ctx.scale(k,k);
  for(const mark of s.trim){
    const {r,pts}=projectMark(mark,m);
    ctx.save();
    ctx.globalAlpha=(mark.opacity??100)/100;
    if(mark.soft)ctx.filter='blur('+Math.max(.6,k*r*.20)+'px)';
    ctx.globalCompositeOperation=mark.mode==='保留'?'source-over':'destination-out';
    pathBrush(ctx,pts,r);ctx.restore()
  }
  if(s.invertMask){ctx.setTransform(1,0,0,1,0,0);ctx.globalCompositeOperation='xor';ctx.fillRect(0,0,output.width,output.height)}
  c.save();c.globalCompositeOperation='destination-in';
  if(s.feather)c.filter='blur('+Math.min(W,H)*s.feather*.00014+'px)';
  c.drawImage(output,0,-(band?.top||0),W,H);c.restore();output.width=1
  if(s.hair&&s.despill&&!s.invertMask)Fringe.clean(c,img,mask,local,s.despill)
}
function backdrop(ctx,img,s,a,local,white,band=null){
  const W=ctx.canvas.width,H=band?.height||ctx.canvas.height,m=band?.matrix||local;
  ctx.save();ctx.translate(0,-(band?.top||0));ctx.globalCompositeOperation='destination-over';
  if(s.cut){
    if(s.background==='blur'){
      const radius=Math.min(W,H)*s.blurBG*.00048;
      const expand=1+radius*5/Math.min(W,H);
      ctx.save();ctx.translate(W/2,H/2);ctx.scale(expand,expand);ctx.translate(-W/2,-H/2);ctx.transform(m.a,m.b,m.c,m.d,m.e,m.f);
      ctx.filter='blur('+radius+'px)';ctx.drawImage(band?.source||img,0,0,img.width,img.height);if(s.patches.length)drawPatches(ctx,s,a);ctx.restore()
    }else if(s.background==='photo'){
      const bg=a.backgrounds?.[s.backgroundId];
      if(bg){const k=Math.max(W/bg.width,H/bg.height);ctx.drawImage(bg,(W-k*bg.width)/2,(H-k*bg.height)/2,k*bg.width,k*bg.height)}
    }else if(s.background!=='transparent'){
      ctx.fillStyle=s.background;ctx.fillRect(0,0,W,H)
    }
  }
  if(white){ctx.fillStyle='#fff';ctx.fillRect(0,0,W,H)}
  ctx.restore()
}
// A bounded, edge-inward interpolation for small unwanted objects. The
// detail term reintroduces surrounding high-frequency texture on larger marks.
function repair(c,x0,y0,w,h,alpha,radius){
  const region=c.getImageData(x0,y0,w,h),d=region.data,n=w*h;
  const blocked=new Uint8Array(n),order=new Int32Array(n);
  let end=0;
  for(let k=0;k<n;k++)blocked[k]=alpha[4*k+3]>24?1:0;
  for(let k=w+1;k<n-w-1;k++)if(blocked[k]===1&&(!blocked[k-1]||!blocked[k+1]||!blocked[k-w]||!blocked[k+w])){
    blocked[k]=2;order[end++]=k
  }
  if(end===0)return;
  const steps=[-1,1,w,-w,w-1,w+1,1-w,-1-w];
  for(let index=0;index<end;index++){
    const k=order[index],xx=k%w;
    let a=0,b=0,u=0,weight=0;
    for(let j=0;j<steps.length;j++){
      const i=k+steps[j];
      if(i<0||i>=n||Math.abs(i%w-xx)>1)continue;
      if(blocked[i]===1){if(j<4){blocked[i]=2;order[end++]=i}continue}
      if(blocked[i]===2||!d[4*i+3])continue;
      const factor=j<4?1:.707;
      a+=d[4*i]*factor;b+=d[4*i+1]*factor;u+=d[4*i+2]*factor;weight+=factor
    }
    if(weight){d[k*4]=a/weight;d[k*4+1]=b/weight;d[k*4+2]=u/weight}
    blocked[k]=0
  }
  const span=Math.max(1,Math.round(radius*.24));
  for(let delta=span;delta>0;delta=Math.floor(delta*.57)){
    for(let i=end-1;i>=0;i--){
      const k=order[i],x=k%w;
      if(x<delta||x+delta>=w||k<w*delta||k>=n-w*delta)continue;
      const e=4*delta,v=e*w;
      for(let ch=0;ch<3;ch++){
        const j=k*4+ch;
        d[j]=(d[j-e]+d[j+e]+d[j-v]+d[j+v]+4*d[j])/8
      }
    }
  }
  c.putImageData(region,x0,y0)
}
function brushPass(c,mark,m){
  const {r,pts}=projectMark(mark,m),mode=mark.mode;
  let x0=Infinity,y0=Infinity,maxX=-Infinity,maxY=-Infinity;
  for(const p of pts){x0=Math.min(x0,p.x);y0=Math.min(y0,p.y);maxX=Math.max(maxX,p.x);maxY=Math.max(maxY,p.y)}
  const pad=Math.ceil(1.85*r+4);
  x0=Math.max(0,Math.floor(x0)-pad);y0=Math.max(0,Math.floor(y0)-pad);
  const W=Math.min(c.canvas.width,Math.ceil(maxX)+pad)-x0,H=Math.min(c.canvas.height,Math.ceil(maxY)+pad)-y0;
  if(W<=1||H<=1)return;
  const strength=mark.power/100;
  const paint=makeCanvas();paint.width=W;paint.height=H;
  const t=paint.getContext('2d',{willReadFrequently:true});
  t.save();t.translate(-x0,-y0);
  if(!['方格','涂黑','消除','祛痘','修复'].includes(mode))t.filter='blur('+Math.max(.65,r*.19)+'px)';
  pathBrush(t,pts,r);t.restore();
  if(['消除','祛痘','修复'].includes(mode)){
    repair(c,x0,y0,W,H,t.getImageData(0,0,W,H).data,r);paint.width=1;return
  }
  t.globalCompositeOperation='source-in';
  if(mode==='方格'){
    const small=makeCanvas(),size=Math.max(2,r*.52);
    small.width=Math.max(1,Math.round(W/size));small.height=Math.max(1,Math.round(H/size));
    small.getContext('2d').drawImage(c.canvas,x0,y0,W,H,0,0,small.width,small.height);
    t.imageSmoothingEnabled=false;t.drawImage(small,0,0,W,H);small.width=1
  }else if(mode==='涂黑'){
    t.fillStyle='#131415';t.fillRect(0,0,W,H)
  }else{
    if(mode==='磨皮'||mode==='模糊'||mode==='淡化')t.filter='blur('+Math.max(1,r*(mode==='模糊'?.47:.108))+'px)';
    if(mode==='亮眼')t.filter='brightness(133%) contrast(108%)';
    if(mode==='美白')t.filter='brightness(124%) saturate(83%)';
    t.drawImage(c.canvas,x0,y0,W,H,0,0,W,H)
  }
  c.save();c.globalAlpha=['方格','涂黑','模糊'].includes(mode)?1:strength*(mode==='淡化'?.67:1);
  c.drawImage(paint,x0,y0);c.restore();paint.width=1
}
function textLayers(c,m,layers,img){
  for(const l of layers){
    if(!l.text.trim())continue;
    const at=m.transformPoint({x:l.x,y:l.y}),scale=Math.hypot(m.a,m.b),px=Math.min(img.width,img.height)*scale*l.fontSize/100;
    c.save();c.translate(at.x,at.y);c.rotate(l.angle*Math.PI/100);c.globalAlpha=l.opacity/100;
    c.font=(l.bold?'bold ':'')+px+'px "Microsoft YaHei UI",sans-serif';c.textAlign='center';c.textBaseline='middle';
    c.fillStyle=l.color;c.shadowColor='rgba(0,0,0,.42)';c.shadowBlur=px*.06;c.shadowOffsetY=px*.025;
    const lines=l.text.split('\n');lines.forEach((v,i)=>c.fillText(v,0,(i-(lines.length-1)/2)*px*1.22));c.restore()
  }
}
