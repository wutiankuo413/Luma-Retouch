'use strict';
// Local masks stay in source coordinates; edits still align after crop, rotation and mirror.
const LocalColor=(()=>{
  const keys=[['exposure','曝光',-100],['chroma','饱和度',-100],['warm','色温',-100],['punch','对比度',-100],['soft','柔边']];
  const create=()=>({marks:[],soft:50,exposure:0,chroma:0,warm:0,punch:0,invert:false});
  const modes=['画笔','橡皮擦','径向','渐变','移动'];
  function current(){
    if(!state.local.length){state.local.push(create());session.zone=0}
    session.zone=limit(session.zone||0,0,state.local.length-1);return state.local[session.zone]
  }
  function init(){
    session.zone=Math.max(0,state.local.length-1);session.group='画笔';session.key='size';
    session.showMask=true;session.size=16;session.power=100;current()
  }
  function finish(){
    state.local=state.local.filter(zone=>zone?.marks.length||zone?.invert)
  }
  function maskLine(c,mark,m,soft){
    const {r,pts}=projectMark(mark,m),start=pts[0],end=pts[pts.length-1];
    if(!start)return;
    c.save();c.globalAlpha=(mark.opacity??100)/100;
    if(mark.mode==='径向'||mark.mode==='渐变'){
      const d=Pt.dist(start,end);
      if(d<1){c.restore();return}
      let g;
      if(mark.mode==='径向'){
        g=c.createRadialGradient(start.x,start.y,0,start.x,start.y,d);
        g.addColorStop(Math.min(.994,1-soft*.0099),'white')
      }else{
        const u=.5-soft*.005,v=.5+soft*.005;
        const a=Pt.mix(start,end,u-.001),b=Pt.mix(start,end,v+.001);
        g=c.createLinearGradient(a.x,a.y,b.x,b.y);g.addColorStop(0,'white')
      }
      g.addColorStop(1,'rgba(255,255,255,0)');c.fillStyle=g;
      c.fillRect(0,0,c.canvas.width,c.canvas.height)
    }else{
      if(mark.mode==='橡皮擦')c.globalCompositeOperation='destination-out';
      c.strokeStyle=c.fillStyle='white';
      if(soft)c.filter='blur('+Math.max(.5,r*soft*.004)+'px)';
      pathBrush(c,pts,r)
    }
    c.restore()
  }
  function mask(zone,m,w,h){
    const canvas=makeCanvas();canvas.width=w;canvas.height=h;
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    for(const mark of zone.marks)maskLine(ctx,mark,m,zone.soft);
    if(zone.invert){ctx.globalCompositeOperation='xor';ctx.fillRect(0,0,w,h);ctx.globalCompositeOperation='source-over'}
    return canvas
  }
  function renderLocal(c,m,s){
    const W=c.canvas.width,H=c.canvas.height;
    for(const zone of s.local){
      if(!zone||!zone.invert&&!zone.marks.length||!(zone.exposure||zone.chroma||zone.warm||zone.punch))continue;
      const layer=mask(zone,m,W,H),ctx=layer.getContext('2d');
      const gain=2**(zone.exposure/88),contrast=2**(zone.punch/100),sat=1+zone.chroma*.01;
      const rows=Math.max(1,Math.floor(315000/W));
      for(let y=0;y<H;y+=rows){
        const h=Math.min(rows,H-y),bits=ctx.getImageData(0,y,W,h).data;
        const colors=c.getImageData(0,y,W,h),d=colors.data;
        for(let i=0;i<d.length;i+=4){
          const a=bits[i+3]/255;if(!a||!d[i+3])continue;
          const lum=.2126*d[i]+.7152*d[i+1]+.0722*d[i+2];
          for(let channel=0;channel<3;channel++){
            const v=d[i+channel],temp=(1-channel)*zone.warm*.49;
            const result=((lum+(v-lum)*sat-128)*contrast+128)*gain+temp;
            d[i+channel]=v+(result-v)*a
          }
        }
        c.putImageData(colors,0,y)
      }
      layer.width=1
    }
  }
  function overlay(c,m,W,H){
    if(!session.showMask)return;
    const zone=current(),layer=mask(zone,m,W,H),ctx=layer.getContext('2d');
    ctx.globalCompositeOperation='source-in';ctx.fillStyle='rgba(255,65,85,.48)';ctx.fillRect(0,0,W,H);c.drawImage(layer,0,0);layer.width=1;
    const mark=zone.marks[zone.marks.length-1];
    if(mark&&['渐变','径向'].includes(mark.mode)){
      const {pts}=projectMark(mark,m),pt=pts[0],end=pts[pts.length-1];
      c.save();c.lineWidth=1.2;c.strokeStyle='#fff';c.fillStyle='#adf01d';c.shadowColor='#111';c.shadowBlur=3;
      c.beginPath();c.moveTo(pt.x,pt.y);c.lineTo(end.x,end.y);c.stroke();
      if(mark.mode==='径向'){c.beginPath();c.arc(pt.x,pt.y,Pt.dist(pt,end),0,Math.PI*2);c.stroke()}
      for(const s of [pt,end]){c.beginPath();c.arc(s.x,s.y,4,0,Math.PI*2);c.fill();c.stroke()}
      c.restore()
    }
  }
  function options(bar){
    const zone=current();
    btn(bar,'蒙版',()=>{session.showMask=!session.showMask;showContext();drawOverlay()},'pill'+(session.showMask?' on':''),'眼睛');
    btn(bar,'反选',()=>{zone.invert=!zone.invert;commit();showContext();schedule()},'pill'+(zone.invert?' on':''));
    btn(bar,'新增',()=>{if(!zone.marks.length&&!zone.invert)return tell('先画出一个选区');session.zone=state.local.push(create())-1;session.showMask=true;commit();controlsPanel();drawOverlay()},'pill','plus')
  }
  function tools(){
    const zone=current(),row=strip(panel,'groups localZones');
    state.local.forEach((z,i)=>tabButton(row,'选区 '+(i+1),session.zone===i,()=>{session.zone=i;session.showMask=true;controlsPanel();drawOverlay()}));
    btn(row,'删除选区',()=>{state.local.splice(session.zone,1);current();commit();controlsPanel();schedule()},'deleteLocal');
    const groupRow=strip(panel,'groups localModes');
    for(const t of modes)tabButton(groupRow,t,group()===t,()=>{
      session.group=t;session.pan=t==='移动';session.showMask=!session.pan;
      if(session.key==='size'&&!['画笔','橡皮擦'].includes(t))session.key='exposure';
      controlsPanel();drawOverlay()
    });
    const list=['画笔','橡皮擦'].includes(group())?[['size','大小',1],...keys]:keys;
    if(useInspector())inspector(panel,list,'调节');
    else{
      slider(panel,list.find(r=>r[0]===session.key)||keys[0]);
      const tabs=strip(panel,'groups localProps');
      for(const [key,title] of list)tabButton(tabs,title,key===session.key,()=>chooseKey(key))
    }
  }
  function change(key,value){
    if(key==='size'){session.size=value;flashBrush();return}
    current()[key]=value;
    const visible=key==='soft';
    if(visible!==session.showMask){session.showMask=visible;showContext()}
    schedule(true)
  }
  return {current,init,finish,mask,overlay,renderLocal,options,tools,keys,change}
})();
