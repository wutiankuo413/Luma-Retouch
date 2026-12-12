'use strict';
let area={x:0,y:0,w:1,h:1},gesture=null,pinch=null,brushTimer,guideBox=null,zoomTime;
const fingers=new Map();
const cropMode=()=>tool()==='构图'&&group()==='裁剪';
const isPainting=()=>session&&(session.lockMode||brushTool())&&!session.pan&&!session.retarget;
function fit(){zoom=1;dx=dy=0;layout();schedule()}
function toggleDetail(){
  if(session.detail){
    const saved=session.detail;session.detail=null;
    zoom=saved.zoom;dx=saved.dx;dy=saved.dy;layout();schedule()
  }else{session.detail={zoom,dx,dy};focusFace()}
  showContext()
}
function focusFace(){
  const face=analysis.faces?.[faceIndex];if(!face)return;
  const target=({'眼睛':[33,263],'眉毛':[70,300],'鼻子':[6,1],'嘴巴':[13,14]})[group()]||[10,152];
  const center=Pt.center(face,...target),W=stage.clientWidth,H=stage.clientHeight;
  const size=Pt.dist(face[234],face[454]),factor=({'眼睛':.94,'眉毛':1.02,'鼻子':.78,'嘴巴':.75})[group()]||1.26;
  const baseW=area.w/zoom,baseH=area.h/zoom;
  const m=viewMatrix(img,state,baseW,baseH);
  zoom=limit(Math.min(W,H*1.18)/(size*Math.hypot(m.a,m.b)*factor),1,8);
  const pt=m.transformPoint(center);
  dx=(baseW/2-pt.x)*zoom;dy=(baseH/2-pt.y)*zoom;layout();schedule()
}
function enlarge(factor,ax=0,ay=0){
  const prev=zoom;zoom=limit(zoom*factor,1,8);
  dx=ax+(dx-ax)*zoom/prev;dy=ay+(dy-ay)*zoom/prev;
  layout();schedule(true)
}
$('plus').onclick=()=>enlarge(1.25);$('minus').onclick=()=>enlarge(.8);$('scale').onclick=fit;
stage.onwheel=e=>{
  e.preventDefault();if(busy||!img)return;
  const a=stage.getBoundingClientRect();
  enlarge(e.deltaY<0?1.12:1/1.12,e.clientX-a.left-a.width/2,e.clientY-a.top-a.height/2)
};
function compare(on){
  if(!img||busy||loading||comparing===on)return;
  comparing=on;$('original').hidden=!on;draw()
}
$('compare').onpointerdown=e=>{e.currentTarget.setPointerCapture(e.pointerId);compare(true)};
$('compare').onlostpointercapture=window.onblur=()=>compare(false);
$('compare').oncontextmenu=e=>e.preventDefault();
function schedule(low=false){
  if(!img)return;
  clearTimeout(refineTimer);
  previewing=low;
  if(low)refineTimer=setTimeout(()=>schedule(false),170);
  if(!frame)frame=requestAnimationFrame(()=>draw(previewing))
}
function draw(low=false){
  cancelAnimationFrame(frame);frame=0;if(!img)return;
  try{
    const max=low?(mobile?680:890):Math.min(mobile?1940:3000,(mobile?1130:1540)*zoom);
    const effect=comparing?{...fresh(),rot:state.rot,flip:state.flip,ratio:state.ratio,zoom:state.zoom,x:state.x,y:state.y}:state;
    render(canvas,img,effect,max,false,analysis);
    if(tab==='光比'&&!comparing&&!session&&analysis.warnLimits)LightBalance.overlay(canvas);
    renderError=false;
  }catch(e){
    console.error('Preview error',e);renderError=true;tell('预览失败，请撤销上一步或换一张较小的照片')
  }
  layout();historyState()
}
function layout(){
  if(!img)return;
  const w=stage.clientWidth,h=stage.clientHeight;if(!w||!h)return;
  const {cw,ch}=crop(img,state),pad=w<730?0:20;
  const k=Math.max(.01,Math.min((w-pad)/cw,(h-pad)/ch))*zoom;
  const W=cw*k,H=ch*k;
  const rx=Math.max(0,(W-w)/2),ry=Math.max(0,(H-h)/2);
  dx=limit(dx,-rx,rx);dy=limit(dy,-ry,ry);
  area={x:(w-W)/2+dx,y:(h-H)/2+dy,w:W,h:H};
  Object.assign(canvas.style,{width:W+'px',height:H+'px',left:area.x+'px',top:area.y+'px'});
  layoutSplit();
  stage.style.cursor=isPainting()?'crosshair':(cropMode()||zoom>1||tool()==='手动美体'||tool()==='文字')?'grab':'default';
  $('scale').textContent=Math.round(zoom*100)+'%';
  $('minus').disabled=zoom<=1;$('plus').disabled=zoom>=8;
  const dimension=one('#context .stat');if(dimension)dimension.textContent=cw+' × '+ch;
  drawOverlay()
}
new ResizeObserver(layout).observe(stage);
function toDisplay(){
  return new DOMMatrix().translate(area.x,area.y).multiply(viewMatrix(img,state,area.w,area.h))
}
function sourcePoint(p){return toDisplay().inverse().transformPoint(p)}
function stagePoint(e){
  const b=stage.getBoundingClientRect();return{x:e.clientX-b.left,y:e.clientY-b.top}
}
function inside(p){return p.x>=area.x&&p.y>=area.y&&p.x<=area.x+area.w&&p.y<=area.y+area.h}
function regionBounds(region,m=toDisplay()){
  const p=m.transformPoint(region),k=Math.hypot(m.a,m.b);
  const w=region.areaW*img.width*k/100,h=region.areaH*img.height*k/100;
  return {...(state.rot%2?{w:h,h:w}:{w,h}),x:p.x,y:p.y}
}
function flashGuide(){
  clearTimeout(guideTimer);focusGuide=true;drawOverlay();
  guideTimer=setTimeout(()=>{focusGuide=false;drawOverlay()},1800)
}
function drawOverlay(){
  if(!img)return;
  const W=stage.clientWidth,H=stage.clientHeight,r=Math.min(2,devicePixelRatio);
  if(W<=0||H<=0)return;
  if(overlay.width!==Math.round(W*r))overlay.width=Math.round(W*r);
  if(overlay.height!==Math.round(H*r))overlay.height=Math.round(H*r);
  const c=overlay.getContext('2d');c.setTransform(r,0,0,r,0,0);c.clearRect(0,0,W,H);
  if(comparing||!session||loading)return;
  const m=toDisplay();
  c.save();c.beginPath();c.rect(area.x,area.y,area.w,area.h);c.clip();
  if(tool()==='消除笔'&&state.selection.length)selectionPreview(c,m,W,H);
  if(tool()==='局部调节')LocalColor.overlay(c,m,W,H);
  c.strokeStyle='white';c.lineWidth=1.4;
  if(cropMode()){
    c.strokeRect(area.x+1,area.y+1,area.w-2,area.h-2);
    c.strokeStyle='#ffffff88';c.lineWidth=.9;
    c.beginPath();
    for(let i=1;i<=2;i++){
      const x=area.x+i*area.w/3,y=area.y+i*area.h/3;
      c.moveTo(x,area.y);c.lineTo(x,area.y+area.h);c.moveTo(area.x,y);c.lineTo(area.x+area.w,y)
    }
    c.stroke()
  }
  if(tool()==='手动美体'){
    const cur=state.regions[session.regionIndex];
    if(cur){
      const {x,y,w,h}=regionBounds(cur,m);
      c.setLineDash([5,4]);c.strokeStyle='#ffffff';c.shadowBlur=3;c.shadowColor='#000';
      c.beginPath();c.ellipse(x,y,w/2,h/2,0,0,Math.PI*2);c.stroke();c.setLineDash([]);
      for(const [u,v] of [[0,0],[w/2,0],[-w/2,0],[0,h/2],[0,-h/2]]){
        c.beginPath();c.arc(x+u,y+v,u||v?6:4,0,Math.PI*2);c.fillStyle='#c2ff42';c.fill();c.stroke()
      }
      c.shadowBlur=0
    }
  }
  if(session.lockMode||tool()==='瘦脸瘦身'&&['保护','解除保护'].includes(group())){
    for(const mark of state.warps){
      if(!['保护','解除保护'].includes(mark.mode))continue;
      const {r,pts}=projectMark(mark,m);
      c.globalCompositeOperation=mark.mode==='保护'?'source-over':'destination-out';
      c.fillStyle=c.strokeStyle='#a8ed4699';pathBrush(c,pts,r)
    }
    c.globalCompositeOperation='source-over'
  }
  if(focusGuide&&isFaceTool(tool())){
    for(const [id,f] of (analysis.faces||[]).entries()){
      const pts=contour.map(i=>m.transformPoint(f[i])),xs=pts.map(p=>p.x),ys=pts.map(p=>p.y);
      const l=Math.min(...xs),t=Math.min(...ys),w=Math.max(...xs)-l,h=Math.max(...ys)-t;
      const color=id===faceIndex?'#bcff38':'#ffffffbb';
      c.lineWidth=1.7;c.strokeStyle=color;
      for(const [x,y,s,d] of [[l,t,1,1],[l+w,t,-1,1],[l,t+h,1,-1],[l+w,t+h,-1,-1]]){
        c.beginPath();c.moveTo(x+s*13,y);c.lineTo(x,y);c.lineTo(x,y+d*13);c.stroke()
      }
      if(id===faceIndex&&side){
        const p=m.transformPoint(f[side==='L_'?468:473]);c.fillStyle=color;
        c.beginPath();c.arc(p.x,p.y,3,0,2*Math.PI);c.fill()
      }
    }
  }
  if(focusGuide&&tool()==='自动美体'){
    const p=analysis.bodies?.[bodyIndex]?.points;if(p){
      c.fillStyle='#c2ff42';c.strokeStyle='#fff';
      for(const i of [11,12,23,24,25,26]){
        const q=m.transformPoint(p[i]);if(p[i].v<.35)continue;
        c.beginPath();c.arc(q.x,q.y,3.6,0,Math.PI*2);c.fill();c.stroke()
      }
    }
  }
  if(guideBox){
    c.strokeStyle='#c2ff42';c.strokeRect(guideBox.x,guideBox.y,guideBox.w,guideBox.h)
  }
  c.restore();
  if(gesture?.mark&&gesture.current&&gesture.type==='paint'&&group()!=='框选'){
    const p=gesture.current,diameter=Math.min(124,W*.31,H*.35);
    const sx=(p.x-area.x)*canvas.width/area.w,sy=(p.y-area.y)*canvas.height/area.h;
    const d=diameter*.48*canvas.width/area.w;
    const left=p.x<W*.48?W-diameter-10:10;
    c.save();c.beginPath();c.arc(left+diameter/2,10+diameter/2,diameter/2,0,2*Math.PI);c.clip();
    c.fillStyle='#181818';c.fillRect(left,10,diameter,diameter);
    c.drawImage(canvas,sx-d/2,sy-d/2,d,d,left,10,diameter,diameter);
    c.strokeStyle='white';c.lineWidth=2;c.stroke();
    c.translate(left+diameter/2,10+diameter/2);
    c.strokeStyle='#baff36';c.lineWidth=1.5;
    c.beginPath();c.moveTo(-6,0);c.lineTo(6,0);c.moveTo(0,-6);c.lineTo(0,6);c.stroke();
    c.restore()
  }
}
function brushRadius(){
  const {cw,ch}=crop(img,state);
  return Math.min(cw,ch)*(session.size||10)*.005
}
function cursor(p){
  if(!isPainting())return;
  if(group()==='框选'){$('pointer').style.display='none';return}
  const r=brushRadius()*Math.hypot(toDisplay().a,toDisplay().b);
  Object.assign($('pointer').style,{display:'block',width:r*2+'px',height:r*2+'px',left:p.x+'px',top:p.y+'px'})
}
function flashBrush(){
  cursor({x:stage.clientWidth*.5,y:stage.clientHeight*.5});
  clearTimeout(brushTimer);
  brushTimer=setTimeout(()=>{$('pointer').style.display='none'},590)
}
function pushPoint(mark,pt){
  const x=Math.round(pt.x*10)/10,y=Math.round(pt.y*10)/10;
  const last=mark.points[mark.points.length-1];
  if(last&&Math.hypot(last[0]-x,last[1]-y)<Math.max(.5,mark.radius*.028))return;
  mark.points.push([x,y])
}
function makeStroke(p){
  const warping=tool()==='瘦脸瘦身'||!!session.lockMode,trimming=tool()==='抠图';
  const mark={mode:session.lockMode||group(),radius:brushRadius(),power:session.power,tool:tool(),points:[]};
  pushPoint(mark,sourcePoint(p));
  if(tool()==='局部调节'){
    LocalColor.current().marks.push(mark);session.showMask=true;showContext();
    gesture.mark=mark;gesture.local=true;cursor(p);schedule(true);return
  }
  if(trimming){
    state.cut=true;
    mark.opacity=session.power;mark.soft=session.power<100;
    if(state.invertMask)mark.mode=mark.mode==='保留'?'擦除':'保留'
  }
  const selecting=tool()==='消除笔'&&group()!=='修复';
  (warping?state.warps:trimming?state.trim:selecting?state.selection:state.marks).push(mark);
  gesture.selecting=selecting;gesture.mark=mark;gesture.current=p;cursor(p);
  if(selecting){drawOverlay();updateRemoval()}else schedule(true)
}
function pinchInfo(){
  const [a,b]=fingers.values();
  return {mid:Pt.mix(a,b),length:Math.max(1,Pt.dist(a,b))}
}
function rollback(){
  if(gesture?.before)state=JSON.parse(gesture.before);
  guideBox=gesture=null;$('pointer').style.display='none';schedule()
}
function selectFromCanvas(p){
  const arr=isFaceTool(tool())?analysis.faces:tool()==='自动美体'?analysis.bodies:null;
  if(!arr||arr.length<2)return;
  const q=sourcePoint(p);
  let best=Infinity,bestId=-1;
  for(const [i,entry] of arr.entries()){
    const f=entry.points||entry;
    const dist=entry.points?Pt.dist(q,Pt.mix(f[0],f[23]))/Pt.dist(f[11],f[23]):Pt.dist(q,f[1])/Pt.dist(f[234],f[454]);
    if(dist<.78&&dist<best){best=dist;bestId=i}
  }
  if(bestId>=0)setPerson(bestId)
}
stage.onpointerdown=e=>{
  if(!img||busy||loading||comparing||e.button!==0)return;
  const p=stagePoint(e);fingers.set(e.pointerId,p);stage.setPointerCapture(e.pointerId);
  if(fingers.size>=2){
    if(fingers.size===2){
      rollback();pinch={...pinchInfo(),zoom,dx,dy,crop:state.zoom}
    }
    return
  }
  const source=sourcePoint(p);
  const type=(!inside(p)||session?.pan)?'move':session?.retarget?'box':isPainting()?'paint':
    tool()==='手动美体'?'region':tool()==='文字'?'text':cropMode()?'crop':'move';
  gesture={id:e.pointerId,start:p,source,dx,dy,type,before:type==='move'?null:snapshot(),x:state.x,y:state.y};
  if(type==='paint')makeStroke(p);
  if(type==='text'){
    const t=state.texts[session.textIndex];if(t)Object.assign(gesture,{tx:t.x,ty:t.y})
  }
  if(type==='region'){
    if(!state.regions[session.regionIndex])newRegion();
    const region=state.regions[session.regionIndex],b=regionBounds(region);
    gesture.region={...region};
    const side=Math.abs(Math.abs(p.x-b.x)-b.w/2)<21&&Math.abs(p.y-b.y)<23;
    const top=Math.abs(Math.abs(p.y-b.y)-b.h/2)<21&&Math.abs(p.x-b.x)<23;
    if(side||top)gesture.edge=side!==Boolean(state.rot%2)?'w':'h'
  }
};
function moveGesture(e){
  const p=stagePoint(e);
  if(fingers.has(e.pointerId))fingers.set(e.pointerId,p);
  if(pinch&&fingers.size>=2){
    const cur=pinchInfo(),ratio=cur.length/pinch.length;
    if(cropMode()){
      state.zoom=limit(Math.round(((1+pinch.crop*.02)*ratio-1)*50),0,100);
      const input=$('value-zoom');if(input){input.value=state.zoom;input.oninput()}else schedule(true);
    }else{
      zoom=limit(pinch.zoom*ratio,1,8);const k=zoom/pinch.zoom;
      dx=cur.mid.x-stage.clientWidth/2-(pinch.mid.x-stage.clientWidth/2-pinch.dx)*k;
      dy=cur.mid.y-stage.clientHeight/2-(pinch.mid.y-stage.clientHeight/2-pinch.dy)*k;
      layout();schedule(true)
    }
    return
  }
  const g=gesture;
  if(!g||g.id!==e.pointerId){
    if(e.pointerType==='mouse'&&isPainting()&&inside(p))cursor(p);else $('pointer').style.display='none';
    return
  }
  if(g.type==='move'){
    dx=g.dx+p.x-g.start.x;dy=g.dy+p.y-g.start.y;layout();return
  }
  if(g.type==='box'){
    const d=Math.max(Math.abs(p.x-g.start.x),Math.abs(p.y-g.start.y));
    guideBox={x:g.start.x-(p.x<g.start.x?d:0),y:g.start.y-(p.y<g.start.y?d:0),w:d,h:d};
    drawOverlay();return
  }
  const q=sourcePoint(p);
  if(g.type==='paint'){
    cursor(p);g.current=p;
    if(['框选','径向','渐变'].includes(g.mark.mode))g.mark.points[1]=[q.x,q.y];else pushPoint(g.mark,q);
    if(g.selecting){drawOverlay();return}
  }
  else if(g.type==='crop'){
    const {w,h,cw,ch}=crop(img,state);
    if(w>cw)state.x=limit(Math.round(g.x-200*(p.x-g.start.x)*cw/(area.w*(w-cw))),-100,100);
    if(h>ch)state.y=limit(Math.round(g.y-200*(p.y-g.start.y)*ch/(area.h*(h-ch))),-100,100)
  }else if(g.type==='region'){
    const region=state.regions[session.regionIndex];
    if(!region)return;
    if(g.edge==='w')region.areaW=limit(Math.round(Math.abs(q.x-region.x)*200/img.width),5,100);
    else if(g.edge==='h')region.areaH=limit(Math.round(Math.abs(q.y-region.y)*200/img.height),5,100);
    else{region.x=limit(g.region.x+q.x-g.source.x,0,img.width);region.y=limit(g.region.y+q.y-g.source.y,0,img.height)}
  }else if(g.type==='text'){
    const cur=state.texts[session.textIndex];
    if(cur){cur.x=limit(g.tx+q.x-g.source.x,0,img.width);cur.y=limit(g.ty+q.y-g.source.y,0,img.height)}
  }
  schedule(true)
}
stage.onpointermove=moveGesture;
stage.onpointerleave=()=>{$('pointer').style.display='none'};
async function analyzeBox(box){
  if(!box||box.w<32)return tell('请拖出一个包含整张脸的方框');
  const current=session,m=toDisplay().inverse(),p=m.transformPoint(box),q=m.transformPoint({x:box.x+box.w,y:box.y+box.h});
  const width=Math.abs(q.x-p.x),height=Math.abs(q.y-p.y);
  loading=true;progress('正在重新定位…');
  try{
    const found=await PortraitVision.get('face',img,()=>session===current,{x:Math.min(p.x,q.x)-.16*width,y:Math.min(p.y,q.y)-.16*height,w:width*1.32,h:height*1.32});
    if(current!==session)return;
    if(!found?.length){tell('未找到人脸，请把额头和下巴都框进去');return}
    const f=found[0],i=analysis.faces.findIndex(old=>Pt.dist(f[1],old[1])<.4*Pt.dist(f[234],f[454]));
    if(i<0){faceIndex=analysis.faces.push(f)-1}else faceIndex=i;
    session.retarget=false;flashGuide()
  }catch{tell('重新定位失败，请使用手动工具')}
  finally{if(current===session){loading=false;progress('');controlsPanel();schedule()}}
}
function pointerEnd(e){
  if(e.type==='pointerup'&&gesture?.id===e.pointerId&&!pinch&&fingers.has(e.pointerId)){
    const prior=fingers.get(e.pointerId);
    if(Pt.dist(prior,stagePoint(e))>.1)moveGesture(e)
  }
  if(!fingers.delete(e.pointerId))return;
  if(pinch){
    if(fingers.size<2){pinch=null;if(cropMode()){commit();controlsPanel()}schedule()}
    return
  }
  if(!gesture||gesture.id!==e.pointerId)return;
  if(e.type==='pointercancel'){rollback();return}
  const g=gesture;gesture=null;
  $('pointer').style.display='none';
  if(g.type==='move'&&Pt.dist(g.start,stagePoint(e))<5)selectFromCanvas(g.start);
  else if(g.type==='box'){const b=guideBox;guideBox=null;drawOverlay();analyzeBox(b);return}
  else if(g.type!=='move'){
    if(g.mark?.mode==='推拉'&&g.mark.points.length<2){state.warps.pop();tell('按住照片推向想要的方向')}
    if(g.mark?.mode==='框选'&&g.mark.points.length<2)state.selection.pop();
    if(g.local&&['径向','渐变'].includes(g.mark.mode)&&g.mark.points.length<2){LocalColor.current().marks.pop();tell('拖动画出渐变范围')}
    commit();if(g.type==='region'||g.type==='crop')controlsPanel();
    if(g.selecting){updateRemoval();drawOverlay()}else schedule()
  }
}
stage.onpointerup=stage.onpointercancel=stage.onlostpointercapture=pointerEnd;
stage.ondblclick=e=>{
  if(!isPainting()&&tool()!=='手动美体'&&tool()!=='文字'&&!cropMode()&&!session?.retarget){
    const pt=stagePoint(e);if(zoom>1)fit();else enlarge(2,pt.x-stage.clientWidth/2,pt.y-stage.clientHeight/2)
  }
};
