'use strict';
// The adjustment is stored as three independent values. Warnings never enter exports.
const LightBalance=(()=>{
 const keys=['drLift','drRoll','drMid'];
 const names=['提亮暗部','压低高光','中间调'];
 const modes={auto:'自动平衡',bright:'只压高光',dark:'只提暗部',off:'复位'};
 const clamp=x=>Math.max(0,Math.min(1,x));
 const radius=(w,h)=>Math.max(2,Math.min(96,Math.round(.016*Math.min(w,h))));
 function measure(photo){
    const pic=makeCanvas(),scale=Math.min(1,600/Math.max(photo.width,photo.height));
    const w=pic.width=Math.max(1,Math.round(photo.width*scale)),h=pic.height=Math.max(1,Math.round(photo.height*scale));
    const ctx=pic.getContext('2d',{willReadFrequently:true});ctx.drawImage(photo,0,0,w,h);
    const d=ctx.getImageData(0,0,w,h).data,levels=new Uint32Array(256);
    let seen=0,black=0,white=0,low=0,high=0;
    for(let i=0;i<d.length;i+=4){
      if(d[i+3]<128)continue;
      const y=Math.round(.2126*d[i]+.7152*d[i+1]+.0722*d[i+2]);
      seen++;levels[y]++;low+=y<64;high+=y>193;
      black+=Math.max(d[i],d[i+1],d[i+2])<=2;
      white+=Math.min(d[i],d[i+1],d[i+2])>=253;
    }
    pic.width=1;
    if(!seen)return {name:'无可见区域',lo:0,hi:0,mid:0,white:0,black:0};
    const at=p=>{
       let total=0;
       for(let k=0;k<256;k++){total+=levels[k];if(total>=p*seen)return k}
       return 255;
    };
    const a=at(.02),b=at(.10),c=at(.5),e=at(.9),f=at(.98),pos=x=>Math.max(0,x);
    const wide=e-b>=164||(a<36&&f>218);
    let lo=pos(73-b)*.64+pos(28-a)*.46+low/seen*26;
    let hi=pos(e-180)*.64+pos(f-224)*.51+high/seen*26;
    let mid=pos(98-c)*.65-pos(c-158)*.65;
    if(wide){lo*=1.1;hi*=1.1;mid*=.48}
    let name=wide?'大光比':c<90?'整体偏暗':c>166?'整体偏亮':'明暗适中';
    if((black+white)/seen>.94){
      name='可用细节很少';
      if(f-a<3)lo=hi=mid=0;
    }
    return {lo:Math.round(Math.min(85,lo)),hi:Math.round(Math.min(85,hi)),mid:Math.round(limit(mid,-56,56)),
       white:white/seen,black:black/seen,name};
 }
 function settings(m,mode){
    let {lo,hi,mid}=m;
    if(mode==='bright'){hi=Math.max(hi,58);lo=0;mid=0}
    if(mode==='dark'){lo=Math.max(lo,58);hi=0;mid=0}
    if(mode==='off')lo=hi=mid=0;
    return {drRoll:hi,drLift:lo,drMid:mid};
 }
 function set(mode){
    if(!img||busy||loading||session)return;
    const m=analysis.exposure??=measure(img);
    const values=settings(m,mode);
    if(mode==='auto'&&!Object.values(values).some(Boolean)){
       tell('没有明显可补偿的明暗区域，可手动调整');controlsPanel();draw();return;
    }
    Object.assign(state,values);
    commit();controlsPanel();draw();
    if(mode!=='off'&&(m.white>.01||m.black>.01))tell('部分区域接近纯白或纯黑，丢失的纹理无法还原。',3700);
 }
 function open(){
    tab='光比';set('auto');
 }
 function context(bar){
    const m=analysis.exposure??=measure(img);
    const show=!!analysis.warnLimits;
    btn(bar,show?'关闭预警':'红蓝预警',()=>{
       analysis.warnLimits=!show;showContext();draw();
       if(!show)tell('红色接近纯白，蓝色接近纯黑。预警不会导出。',3800);
    },show?'pill on':'pill');
    el(bar,'limitNote','span',show?'红近白 · 蓝近黑':m.name+' · 全图');
 }
 function controls(host){
    const m=analysis.exposure??=measure(img);
    const area=el(host,'recoveryBox');
    const actions=el(area,'recoveryActions');
    for(const [id,name] of Object.entries(modes)){
       btn(actions,name,()=>set(id),id==='auto'?'activeRecovery':'');
    }
    keys.forEach((k,i)=>{
       const row=el(area,'recoveryRow','label');
       el(row,'','span',names[i]);
       const input=el(row,'','input');
       input.type='range';input.min=k==='drMid'?-100:0;input.max=100;input.step=1;
       input.value=state[k]||0;input.setAttribute('aria-label',names[i]);
       const out=el(row,'','output',input.value);
       input.oninput=()=>{state[k]=Number(input.value);out.value=input.value;schedule()};
       input.onchange=()=>{commit();draw()};
    });
    el(area,'recoveryReadout','div','原片预览　近白 '+(100*m.white).toFixed(1)+'%　近黑 '+(100*m.black).toFixed(1)+'%');
 }
 function overlay(canvas){
    const ctx=canvas.getContext('2d',{willReadFrequently:true}),w=canvas.width,h=canvas.height;
    const a=ctx.getImageData(0,0,w,h),d=a.data;
    for(let i=0;i<d.length;i+=4){
       if(d[i+3]<128)continue;
       if(Math.min(d[i],d[i+1],d[i+2])>=253){d[i]=255;d[i+1]=65;d[i+2]=97}
       else if(Math.max(d[i],d[i+1],d[i+2])<=2){d[i]=44;d[i+1]=145;d[i+2]=255}
    }
    ctx.putImageData(a,0,0);
 }
 // Bounded windows with a carry of original rows. Never feed an already
 // brightened strip into the illumination estimate for the next strip.
 function apply(ctx,s){
    const W=ctx.canvas.width,H=ctx.canvas.height,rad=radius(W,ctx.fullHeight||H);
    const stride=Math.max(rad+1,Math.floor(265000/W)),span=rad*2+1,weight=1/(span*span);
    const lift=limit(s.drLift||0,0,100)*.037,roll=limit(s.drRoll||0,0,100)*.037;
    const gain=2**(limit(s.drMid||0,-100,100)/62);
    if(!lift&&!roll&&gain===1)return;
    const N=8192,lut=new Float32Array(N+1);
    for(let i=0;i<=N;i++){
        const y=i/N,p=y*gain/(1+(gain-1)*y),u=2*Math.min(p,1-p),a=(p<.5?lift:roll)*u;
        lut[i]=p+(p < .5 ? .5 : -.5)*a*(1-u)**2/(1+a)-y;
    }
    let carry;
    for(let y=0;y<H;y+=stride){
       const count=Math.min(stride,H-y),read=Math.min(count+rad,H-y);
       const frame=ctx.getImageData(0,y,W,read),d=frame.data;
       const Y=new Float32Array((count+2*rad)*W);
       for(let i=0;i<W*read;i++)Y[i+rad*W]=(.2126*d[4*i]+.7152*d[4*i+1]+.0722*d[4*i+2])/255;
       if(carry)Y.set(carry);
       else for(let i=0;i<rad;i++)Y.copyWithin(i*W,rad*W,(rad+1)*W);
       for(let i=read;i<count+rad;i++)Y.copyWithin((i+rad)*W,(read+rad-1)*W,(read+rad)*W);
       carry=Y.slice(count*W,(count+rad)*W);
       const sum=new Float64Array(W),sq=new Float64Array(W);
       for(let i=0;i<span;i++)for(let x=0;x<W;x++){
          const z=Y[i*W+x];sum[x]+=z;sq[x]+=z*z;
       }
       for(let j=0;j<count;j++){
          if(j)for(let x=0;x<W;x++){
             const old=Y[(j-1)*W+x],next=Y[(j+span-1)*W+x];
             sum[x]+=next-old;sq[x]+=next*next-old*old;
          }
          let total=0,squares=0;
          for(let x=-rad;x<=rad;x++){
             const col=Math.min(W-1,Math.max(0,x));
             total+=sum[col];squares+=sq[col];
          }
          for(let x=0;x<W;x++){
             if(x){
                const left=Math.max(0,x-rad-1),right=Math.min(W-1,x+rad);
                total+=sum[right]-sum[left];squares+=sq[right]-sq[left];
             }
             const off=(j*W+x)*4;
             if(!d[off+3])continue;
             const mean=total*weight,v=Y[(j+rad)*W+x],err=mean-v;
             const influence=.0016/(.0016+Math.max(0,squares*weight-mean*mean));
             const base=v+err*influence/(1+320*err*err);
             let delta=lut[Math.round(v*N)];
             if(delta===0)continue;
             delta+=.68*limit(lut[Math.round(base*N)]-delta,-.018,.018)*clamp(Math.abs(delta)*70)*clamp(Math.min(v,1-v)*24);
             const target=clamp(v+delta);
             const red=d[off]/255-v,green=d[off+1]/255-v,blue=d[off+2]/255-v;
             const sat=Math.min(1+1.5*Math.abs(delta),target/Math.max(1e-7,-red,-green,-blue),(1-target)/Math.max(1e-7,red,green,blue));
             d[off]=(target+red*sat)*255;d[off+1]=(target+green*sat)*255;d[off+2]=(target+blue*sat)*255;
          }
       }
       ctx.putImageData(frame,0,y,0,0,W,count);
    }
 }
 $('exposureOpen').onclick=()=>pick('光比');
 return {keys,open,measure,settings,context,controls,apply,overlay,radius};
})();
