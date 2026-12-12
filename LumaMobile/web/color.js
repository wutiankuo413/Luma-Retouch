'use strict';
const colors=[
 ['red','红',0,'#ff5e57'],['orange','橙',32,'#ffa04b'],['yellow','黄',61,'#ffdc48'],
 ['green','绿',120,'#50c76b'],['cyan','青',178,'#55ccca'],['blue','蓝',231,'#518cfc'],
 ['purple','紫',276,'#be74ee'],['pink','洋红',321,'#ef60a1']
];
const curveKeys={all:['综合','#e6e7ea'],red:['红','#ff685f'],green:['绿','#6bde83'],blue:['蓝','#69aaff']};
const identity=()=>[[0,0],[255,255]];
function sanitizeColor(data){
  const curves={},hsl={};
  for(const k of Object.keys(curveKeys)){
    const a=data.curves?.[k];
    if(!Array.isArray(a)||a.length<2||a.length>16||!a.every(r=>Array.isArray(r)&&r.length===2&&r.every(n=>Number.isInteger(n)&&n>=0&&n<=255)))continue;
    if(a[0][0]||a[a.length-1][0]!==255||a.some(([x],i)=>i&&x<=a[i-1][0]))continue;
    curves[k]=a.map(v=>v.slice())
  }
  for(const [k] of colors){
    const entry=data.hsl?.[k];if(!entry)continue;
    hsl[k]={};for(const n of ['h','s','l'])hsl[k][n]=Number.isFinite(entry[n])?limit(entry[n],-100,100):0
  }
  return {curves,hsl}
}
function curveLUT(knots){
  // Shape-preserving cubic interpolation with zero derivative at extrema.
  const p=knots||identity(),lut=new Uint8Array(256),slopes=[],m=[];
  for(let i=1;i<p.length;i++)slopes.push((p[i][1]-p[i-1][1])/(p[i][0]-p[i-1][0]));
  for(let i=0;i<p.length;i++){
    const a=slopes[Math.max(0,i-1)],b=slopes[Math.min(slopes.length-1,i)];
    m.push(a*b>0?2*a*b/(a+b):0)
  }
  for(let i=0;i<p.length-1;i++){
    const [x0,y0]=p[i],[x1,y1]=p[i+1],w=x1-x0;
    for(let x=x0;x<=x1;x++){
      const u=(x-x0)/w,z=u*u,f=z*(3-2*u);
      lut[x]=limit(Math.round(y0+(y1-y0)*f+w*(u*(1-u)**2*m[i]-z*(1-u)*m[i+1])),0,255)
    }
  }
  return lut
}
function colorPlan(s){
  const curves=s.curves||{},hsl=s.hsl||{};
  const active=Object.keys(curves).some(k=>curves[k].some(([x,y])=>x!==y));
  const tints=Object.values(hsl).some(hasValues);
  if(!active&&!tints)return null;
  const master=curveLUT(curves.all),channels=['red','green','blue'].map(k=>{
    const local=curveLUT(curves[k]);return master.map(v=>local[v])
  });
  let table;
  if(tints){
    table=new Float32Array(360*3);
    for(let i=0;i<colors.length;i++){
      const [name,,start]=colors[i],next=colors[(i+1)%colors.length],end=next[2]||360;
      const a=hsl[name]||{},b=hsl[next[0]]||{};
      for(let deg=start;deg<end;deg++){
        const u=(deg-start)/(end-start),f=u*u*(3-2*u);
        table[3*deg]=.35*((a.h||0)*(1-f)+(b.h||0)*f);
        table[3*deg+1]=.01*((a.s||0)*(1-f)+(b.s||0)*f);
        table[3*deg+2]=.006*((a.l||0)*(1-f)+(b.l||0)*f)
      }
    }
  }
  return {channels,table}
}
function hslPixels(d,p){
  const [cr,cg,cb]=p.channels,H=p.table;
  for(let i=0;i<d.length;i+=4){
    let r=cr[d[i]],g=cg[d[i+1]],b=cb[d[i+2]];
    if(H){
      const hi=Math.max(r,g,b),lo=Math.min(r,g,b),delta=hi-lo;
      if(delta>1){
        let hue=(hi===r?(g-b)/delta:hi===g?2+(b-r)/delta:4+(r-g)/delta)*60;
        if(hue<0)hue+=360;
        const k=(Math.round(hue)%360)*3,fade=Math.min(1,delta/27);
        const shift=H[k]*fade,sat=H[k+1]*fade,lum=H[k+2]*fade;
        const old=(hi+lo)/2,L=old+lum*(lum>0?255-old:old);
        const S=limit(delta/(255-Math.abs(2*old-255))*(1+sat),0,1);
        const h=((hue+shift+360)%360)/60;
        const c=(255-Math.abs(2*L-255))*S,x=c*(1-Math.abs(h%2-1)),m=L-c/2;
        r=m+(h<1||h>=5?c:h<2||h>=4?x:0);
        g=m+(h>=1&&h<3?c:h<1||h>=3&&h<4?x:0);
        b=m+(h>=3&&h<5?c:h>=2&&h<3||h>=5?x:0)
      }
    }
    d[i]=r;d[i+1]=g;d[i+2]=b
  }
}
function pickColorPanel(){
  const wheel=strip(panel,'swatches');
  for(const [key,title,,color] of colors){
    const sample=btn(wheel,title,()=>{session.group=key;controlsPanel()},'colorKey'+(group()===key?' on':''));
    sample.style.setProperty('--sample',color);sample.title=title+'色';
    if(hasValues(state.hsl[key]))sample.classList.add('used')
  }
  const list=GROUPS.HSL[group()];
  if(useInspector())inspector(panel,list,'色调');
  else{
    slider(panel,list.find(r=>r[0]===session.key)||list[0]);
    const row=strip(panel,'groups');
    for(const [key,title] of list)tabButton(row,title,key===session.key,()=>chooseKey(key))
  }
  btn(wheel,'还原色组',()=>{delete state.hsl[group()];commit();controlsPanel();schedule()},'iconOnly','reset')
}
function curvePanel(){
  const tabs=strip(panel,'groups curveChannels');
  for(const [k,[label]] of Object.entries(curveKeys))tabButton(tabs,label,k===group(),()=>{session.group=k;session.point=-1;controlsPanel()});
  const art=el(panel,'curveDisplay','canvas');art.width=640;art.height=344;
  art.setAttribute('aria-label','曲线编辑，点击增加控制点，拖动修改');art.tabIndex=0;
  const row=el(panel,'curveTools'),status=el(row,'','output');
  const points=state.curves[group()]?.map(t=>t.slice())||identity();
  const c=art.getContext('2d'),color=curveKeys[group()][1],key=group();
  const hist=makeCanvas();hist.width=220;hist.height=130;
  const ctx=hist.getContext('2d');ctx.drawImage(canvas,0,0,hist.width,hist.height);
  const pix=ctx.getImageData(0,0,hist.width,hist.height).data,bins=new Float32Array(128);
  for(let i=0;i<pix.length;i+=4){
    if(pix[i+3]<20)continue;
    const v=key==='all'?.2126*pix[i]+.7152*pix[i+1]+.0722*pix[i+2]:pix[i+['red','green','blue'].indexOf(key)];
    bins[Math.min(127,v>>1)]++
  }
  const peak=Math.sqrt(Math.max(1,...bins));
  const px=x=>20+x*600/255,py=y=>324-y*304/255;
  let selected=session.point??-1;
  if(selected>=points.length)selected=-1;
  const remove=btn(row,'删除点',()=>{if(selected>0&&selected<points.length-1){points.splice(selected,1);selected=-1;apply();commit()}});
  btn(row,'复位通道',()=>{selected=-1;points.splice(0,points.length,...identity());apply();commit()});
  function paint(){
    c.fillStyle='#212127';c.fillRect(0,0,640,344);c.fillStyle='#42424a';
    bins.forEach((v,i)=>c.fillRect(20+i*600/128,324,5,-292*Math.sqrt(v)/peak));
    c.beginPath();c.strokeStyle='#ffffff26';c.lineWidth=1;
    for(let i=0;i<=4;i++){c.moveTo(20,20+i*76);c.lineTo(620,20+i*76);c.moveTo(20+i*150,20);c.lineTo(20+i*150,324)}
    c.moveTo(20,324);c.lineTo(620,20);c.stroke();
    c.strokeStyle=color;c.lineWidth=3;c.beginPath();curveLUT(points).forEach((y,x)=>c.lineTo(px(x),py(y)));c.stroke();
    for(let i=0;i<points.length;i++){
      const point=points[i];c.beginPath();c.arc(px(point[0]),py(point[1]),i===selected?10:8,0,Math.PI*2);
      c.fillStyle=i===selected?'#adf01d':color;c.fill();c.strokeStyle='#1c1c22';c.lineWidth=2;c.stroke()
    }
    remove.disabled=selected<=0||selected>=points.length-1;
    status.textContent=selected<0?'点按加点，拖动调节':'输入 '+points[selected][0]+'　输出 '+points[selected][1]
  }
  function apply(){
    if(points.length===2&&points.every(t=>t[0]===t[1]))delete state.curves[key];
    else state.curves[key]=points;
    session.point=selected;paint();schedule(true)
  }
  function coords(e){
    const b=art.getBoundingClientRect();
    return [limit(Math.round(((e.clientX-b.left)/b.width*640-20)*255/600),0,255),
      limit(Math.round((324-(e.clientY-b.top)/b.height*344)*255/304),0,255)]
  }
  function edit(x,y){
    if(selected<0)return;
    if(selected>0&&selected<points.length-1)points[selected][0]=limit(x,points[selected-1][0]+1,points[selected+1][0]-1);
    points[selected][1]=y;apply()
  }
  art.onpointerdown=e=>{
    const [x,y]=coords(e);
    selected=points.findIndex(t=>Math.hypot(px(t[0])-px(x),py(t[1])-py(y))<30);
    if(selected<0)selected=points.findIndex(t=>t[0]===x);
    if(selected<0){
      if(points.length>=16)return tell('每条曲线可设 16 个点');
      selected=points.findIndex(t=>t[0]>x);points.splice(selected,0,[x,y]);apply()
    }
    session.point=selected;art.setPointerCapture(e.pointerId);paint()
  };
  art.onpointermove=e=>{if(art.hasPointerCapture(e.pointerId))edit(...coords(e))};
  art.onlostpointercapture=()=>{commit();schedule()};
  art.onkeydown=e=>{
    if(selected<0)return;
    const d={ArrowRight:[1,0],ArrowLeft:[-1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}[e.key];
    if(!d)return;e.preventDefault();edit(points[selected][0]+d[0],limit(points[selected][1]+d[1],0,255));commit()
  };
  paint()
}
