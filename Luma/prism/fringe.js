'use strict';
// Recover foreground color at a semi-transparent pixel without hard-thresholding
// its alpha. Estimate both sides using the color of nearby reliable samples.
const Fringe=(()=>{
  const cache=new WeakMap();
  const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
  function nearest(alpha,w,h,inside){
    const index=new Int32Array(w*h);index.fill(-1);
    const distance=new Float32Array(w*h);distance.fill(1e4);
    function visit(i,j,cost){
      const value=distance[j]+cost;
      if(value<distance[i]){index[i]=index[j];distance[i]=value}
    }
    for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i++){
      const t=alpha[i*4+3];
      if(inside?t>=237:t<=12){index[i]=i;distance[i]=0;continue}
      if(x>0)visit(i,i-1,1);
      if(y>0){visit(i,i-w,1);if(x>0)visit(i,i-w-1,1.41);if(x+1<w)visit(i,i-w+1,1.41)}
    }
    for(let y=h-1,i=w*h-1;y>=0;y--)for(let x=w-1;x>=0;x--,i--){
      if(distance[i]===0)continue;
      if(x+1<w)visit(i,i+1,1);
      if(y+1<h){visit(i,i+w,1);if(x>0)visit(i,i+w-1,1.41);if(x+1<w)visit(i,i+w+1,1.41)}
    }
    return {index,distance}
  }
  function build(mask,img){
    const k=Math.min(1,1320/Math.max(mask.width,mask.height));
    const w=Math.max(1,Math.round(mask.width*k)),h=Math.max(1,Math.round(mask.height*k));
    const layer=makeCanvas();layer.width=w;layer.height=h;
    const ctx=layer.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(mask,0,0,w,h);
    const alpha=ctx.getImageData(0,0,w,h).data;
    ctx.clearRect(0,0,w,h);ctx.drawImage(img,0,0,w,h);
    const data=ctx.getImageData(0,0,w,h).data;layer.width=1;
    const fg=nearest(alpha,w,h,true),bg=nearest(alpha,w,h,false);
    const deltas=new Int8Array(3*w*h),span=Math.max(9,Math.min(w,h)*.045);
    for(let i=0;i<w*h;i++){
      const j=i*4,t=alpha[j+3]/255;
      if(t<.016||t>.98||fg.index[i]<0||bg.index[i]<0)continue;
      const a=4*fg.index[i],b=4*bg.index[i];
      const near=clamp(1-(fg.distance[i]+bg.distance[i])/(span*2),0,1);
      const light=k=>.21*data[k]+.72*data[k+1]+.07*data[k+2];
      const local=light(j),back=light(b),front=light(a);
      // Preserve rim lighting and highlights that do not look like a mixture.
      const highlight=clamp((local-Math.max(front,back)-4)/32,0,1);
      const colorGap=Math.abs((data[a]-data[a+1])-(data[b]-data[b+1]))+Math.abs((data[a+2]-data[a+1])-(data[b+2]-data[b+1]));
      const mix=(1-highlight)*near*(1-t)*(.35+.65*clamp(colorGap/45,0,1));
      for(let c=0;c<3;c++){
        const backgroundCast=data[b+c]-back,foregroundHue=data[a+c]-front;
        const reverse=(data[j+c]-data[b+c])/Math.max(.24,t);
        const chroma=foregroundHue-backgroundCast;
        const projected=.25*reverse+.54*chroma+.21*(data[a+c]-data[j+c]);
        deltas[3*i+c]=clamp(Math.round(mix*projected),-78,78)
      }
    }
    return {w,h,deltas}
  }
  function clean(c,img,mask,m,strength){
    if(!strength||!mask)return;
    let map=cache.get(mask);if(!map){map=build(mask,img);cache.set(mask,map)}
    const {w,h,deltas}=map,inv=m.inverse(),a=inv.a*w/img.width,b=inv.b*h/img.height;
    const W=c.canvas.width,H=c.canvas.height,rows=Math.max(1,Math.floor(320000/W));
    for(let y=0;y<H;y+=rows){
      const strip=c.getImageData(0,y,W,Math.min(H-y,rows)),d=strip.data;
      let changed=false;
      for(let j=0,pos=0;j<strip.height;j++){
        let col=(inv.c*(y+j+.5)+inv.e)*w/img.width+.5*a-.5;
        let row=(inv.d*(y+j+.5)+inv.f)*h/img.height+.5*b-.5;
        for(let x=0;x<W;x++,pos+=4,col+=a,row+=b){
          if(d[pos+3]<6||d[pos+3]>249||col<0||row<0||col>=w-1||row>=h-1)continue;
          const l=col|0,top=row|0,ox=col-l,oy=row-top,idx=3*(top*w+l);
          for(let i=0;i<3;i++){
            const u=idx+i,v=u+3*w;
            const correction=(1-oy)*(deltas[u]*(1-ox)+deltas[u+3]*ox)+oy*(deltas[v]*(1-ox)+deltas[v+3]*ox);
            d[pos+i]+=correction*strength/100
          }
          changed=true
        }
      }
      if(changed)c.putImageData(strip,0,y)
    }
  }
  return {clean}
})();
async function detailProtection(){
  if(!session||busy||loading)return;
  if(!state.fineProtect&&!analysis.hair){
    setBusy('正在提取细致轮廓…');
    try{
      if(analysis.tasks.cut)await analysis.tasks.cut.catch(()=>null);
      await PortraitVision.release();analysis.hair=await PortraitMatting.get(img,analysis.mask,progress)
    }catch(e){tell('未找到清晰的人像，已保留原有保护设置');return}
    finally{setBusy()}
  }
  state.fineProtect=!(state.fineProtect&&state.protect);state.protect=true;
  commit();controlsPanel();draw()
}
function applyMattePreview(){
  canvas.style.background=tool()==='抠图'?['','#17181b','#f9faf7','#689bdd'][session.checkColor||0]:''
}
