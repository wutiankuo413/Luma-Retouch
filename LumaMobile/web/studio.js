'use strict';
// Keep large raster results outside the JSON undo entries.
function usesProtection(t){return ['面部重塑','面部提拉','自动美体','手动美体','瘦脸瘦身'].includes(t)}
async function prepareProtection(){
  const current=analysis;
  if(!img||!current||current.mask||current.triedMask)return;
  current.triedMask=true;
  try{await getAnalysis('cut');if(current===analysis&&state.protect&&!busy)schedule()}
  catch{if(current===analysis)tell('无法获取人物轮廓，可使用手动保护画笔')}
}
async function matteMode(hair){
  if(!session||tool()!=='抠图'||loading||busy)return;
  const previous=session;
  if(hair&&!analysis.hair){
    setBusy('正在精细分离人物…');
    try{
      await PortraitVision.release();
      analysis.hair=await PortraitMatting.get(img,analysis.mask,progress)
    }catch(e){
      tell(e.message||'发丝模型遇到问题，已保留当前抠图',4400);
      if(!analysis.mask){session.group='擦除';controlsPanel()}
      return
    }finally{setBusy();historyState()}
  }
  if(!hair&&!analysis.mask){tell('快速模式无法定位人物，试试发丝精抠或手动擦除');return}
  if(previous!==session)return;
  if(state.hair!==hair)state.feather=hair?0:6;
  state.hair=hair;state.cut=true;
  session.group=hair?'发丝精抠':'智能抠图';session.key='feather';session.pan=false;
  commit();controlsPanel(true);draw()
}
// A separable running maximum/minimum on alpha dilates or contracts the edge.
function adjustBoundary(ctx,value){
  const W=ctx.canvas.width,H=ctx.canvas.height;
  const radius=Math.max(1,Math.round(Math.min(W,H)*Math.abs(value)*.000195));
  const frame=ctx.getImageData(0,0,W,H),d=frame.data,n=W*H;
  const tmp=new Uint8Array(n),q=new Int32Array(Math.max(W,H));
  const dilate=value>0;
  function line(src,out,start,inc,len,srcRGBA){
    let left=0,right=0,index=0;
    for(let i=0;i<len;i++){
      while(left<right&&q[left]<i-radius)left++;
      for(;index<Math.min(len,i+radius+1);index++){
        const k=start+index*inc,v=src[srcRGBA?4*k+3:k];
        while(left<right){
          const prev=start+q[right-1]*inc,p=src[srcRGBA?4*prev+3:prev];
          if(dilate?p>v:p<v)break;
          right--
        }
        q[right++]=index
      }
      const k=start+q[left]*inc,id=start+i*inc;
      out[srcRGBA?id:4*id+3]=src[srcRGBA?4*k+3:k]
    }
  }
  for(let y=0;y<H;y++)line(d,tmp,y*W,1,W,true);
  for(let x=0;x<W;x++)line(tmp,d,x,W,H,false);
  ctx.putImageData(frame,0,0)
}
function drawPatches(ctx,s,a){
  for(const id of s.patches){
    const rec=a.patches?.[id];
    if(rec)ctx.drawImage(rec.image,rec.x,rec.y,rec.w,rec.h)
  }
}
function selectMark(ctx,mark,m){
  const {pts,r}=projectMark(mark,m);
  ctx.globalCompositeOperation=mark.mode==='橡皮擦'?'destination-out':'source-over';
  ctx.fillStyle=ctx.strokeStyle='white';
  if(mark.mode==='框选'){
    if(pts.length>1)ctx.fillRect(pts[0].x,pts[0].y,pts[1].x-pts[0].x,pts[1].y-pts[0].y)
  }else pathBrush(ctx,pts,r)
}
const selectionLayer=makeCanvas();
function selectionPreview(ctx,m,W,H){
  const l=selectionLayer;
  if(l.width!==W||l.height!==H){l.width=W;l.height=H}
  const t=l.getContext('2d');t.clearRect(0,0,W,H);
  for(const mark of state.selection)selectMark(t,mark,m);
  t.globalCompositeOperation='source-in';t.fillStyle='rgba(255,64,85,.55)';t.fillRect(0,0,W,H);
  ctx.drawImage(l,0,0)
}
function removalPanel(){
  const t=group();
  const modes=strip(panel,'groups removalModes');
  for(const [method,title] of [['ai','AI 消除'],['hd','高清分区'],['patch','纹理修补']]){
    tabButton(modes,title,method===session.method,()=>{session.method=method;controlsPanel()})
  }
  if(t!=='框选')miniSliders(panel,GROUPS.消除笔[t]);
  const tools=strip(panel,'choices toolRow');
  for(const mode of Object.keys(GROUPS.消除笔))item(tools,mode,()=>groupChoice(mode),mode===t);
  const actions=el(panel,'removeActions');
  btn(actions,'清空选区',()=>{state.selection=[];commit();updateRemoval();drawOverlay()},'clearSelection');
  const apply=btn(actions,'立即消除',()=>removeSelected(false),'primary');apply.id='runRemove';
}
function hasSelection(){
  if(!state.selection.some(m=>m.mode!=='橡皮擦'))return false;
  if(!state.selection.some(m=>m.mode==='橡皮擦'))return true;
  const l=makeCanvas(),k=Math.min(1,1536/Math.max(img.width,img.height));
  l.width=Math.ceil(img.width*k);l.height=Math.ceil(img.height*k);
  const t=l.getContext('2d',{willReadFrequently:true}),m=new DOMMatrix().scale(k);
  for(const mark of state.selection)selectMark(t,mark,m);
  const pixels=t.getImageData(0,0,l.width,l.height).data;l.width=1;
  // Ignore the antialiased fringe of a fully erased stroke.
  for(let i=3;i<pixels.length;i+=4)if(pixels[i]>100)return true;
  return false
}
function updateRemoval(){
  if(tool()!=='消除笔'||loading)return;
  const edit=state.selection.length>0;
  const apply=$('runRemove');if(!apply)return;
  apply.disabled=!hasSelection();
  one('.clearSelection',panel).disabled=!edit;
  const hint=$('panelHint');
  hint.textContent=group()==='修复'?'点按或轻涂小瑕疵，松手后自动修复':group()==='框选'?'框住目标和阴影，留少量边距':group()==='橡皮擦'?'擦掉选多的部分':'涂满要消除的物体和阴影';
  hint.hidden=edit||state.patches.length>0
}
function repairBounds(){
  let left=img.width,right=0,top=img.height,bottom=0;
  for(const mark of state.selection){
    if(mark.mode==='橡皮擦')continue;
    const r=mark.mode==='框选'?0:mark.radius;
    for(const [x,y] of mark.points){
      left=Math.min(left,x-r);top=Math.min(top,y-r);right=Math.max(right,x+r);bottom=Math.max(bottom,y+r)
    }
  }
  const x=Math.max(0,Math.floor(left)-2),y=Math.max(0,Math.floor(top)-2);
  const w=Math.min(img.width,Math.ceil(right)+2)-x,h=Math.min(img.height,Math.ceil(bottom)+2)-y;
  if(w<4||h<4)throw Error('请先用涂抹或框选标出物体');
  return {x,y,w,h}
}
async function removeSelected(done=false){
  if(!session||busy||!state.selection.length)return;
  const source=makeCanvas(),mask=makeCanvas(),result=makeCanvas();
  let applied=false,output;
  setBusy('正在读取选区…');
  try{
    const {x,y,w,h}=repairBounds();
    const pad=Math.max(140,Math.round(Math.max(w,h)*.82));
    const ox=Math.max(0,x-pad),oy=Math.max(0,y-pad),W=Math.min(img.width,x+w+pad)-ox,H=Math.min(img.height,y+h+pad)-oy;
    const k=Math.min(1,(mobile?1760:2750)/Math.max(W,H));
    source.width=mask.width=Math.ceil(k*W);source.height=mask.height=Math.ceil(k*H);
    const matrix=new DOMMatrix().scale(k).translate(-ox,-oy);
    const c=source.getContext('2d');c.setTransform(matrix);c.drawImage(img,0,0);drawPatches(c,state,analysis);c.resetTransform();
    const t=mask.getContext('2d',{willReadFrequently:true});
    for(const mark of state.selection)selectMark(t,mark,matrix);
    const alpha=t.getImageData(0,0,mask.width,mask.height).data;
    let count=0;
    for(let i=3;i<alpha.length;i+=4)if(alpha[i]>100)count++;
    if(count<5){
      if(done){state.selection=[];applied=true;return}
      throw Error('选区为空，先涂抹或框选一处')
    }
    if(count>alpha.length*.197)throw Error('选区过大，请留一些周边纹理或分几次消除');
    await PortraitVision.release();
    output=await runRepair(source,mask,progress,session.method);
    const sx=(x-ox)*k,sy=(y-oy)*k;
    result.width=Math.ceil(w*k);result.height=Math.ceil(h*k);
    const rc=result.getContext('2d');
    rc.drawImage(output,sx,sy,w*k,h*k,0,0,result.width,result.height);
    // Only selected pixels are layered over the original on future renders.
    rc.globalCompositeOperation='destination-in';
    rc.drawImage(mask,sx,sy,w*k,h*k,0,0,result.width,result.height);
    const id=analysis.patches.push({x,y,w,h,image:result})-1;
    state.patches.push(id);state.selection=[];commit();applied=true;
    tell(output.fallback?'本机模型未能运行，已改用纹理修补':output.method==='ai'?'AI 消除已完成':output.method==='hd'?'高清分区已完成':'纹理修补已完成')
  }catch(e){tell(e.message||'消除失败，请缩小选区后重试',4200)}
  finally{
    if(output)output.width=1;source.width=mask.width=1;
    if(!applied)result.width=1;
    setBusy();if(done&&applied)endTool(true);else{controlsPanel();draw()}
  }
}
let splitPosition=.5,splitEnabled=false,splitKey='';
function disableSplit(){
  splitEnabled=false;splitKey='';$('before').hidden=$('splitter').hidden=true;
  $('before').width=1;$('split').classList.remove('on')
}
function layoutSplit(){
  if(!splitEnabled||!img)return;
  const bar=$('splitter'),before=$('before');
  before.hidden=bar.hidden=comparing;
  const W=stage.clientWidth,cut=W*splitPosition;
  const key=[photoId,state.rot,state.flip,state.zoom,state.x,state.y,state.ratio,zoom].join('/');
  if(key!==splitKey){
    render(before,img,{...fresh(),rot:state.rot,flip:state.flip,ratio:state.ratio,x:state.x,y:state.y,zoom:state.zoom},Math.min(2500,canvas.width+canvas.height));splitKey=key
  }
  Object.assign(before.style,{left:area.x+'px',top:area.y+'px',width:area.w+'px',height:area.h+'px',clipPath:'inset(0 '+Math.max(0,area.w-cut+area.x)+'px 0 0)'});
  bar.style.left=cut+'px'
}
$('split').onclick=()=>{
  if(splitEnabled)disableSplit();
  else{splitEnabled=true;splitPosition=.5;$('split').classList.add('on');layoutSplit();tell('左边是原图，拖动白线对比',1900)}
};
const bar=$('splitter');
for(const name of ['pointerdown','pointermove','pointerup','pointercancel','lostpointercapture'])bar.addEventListener(name,e=>{
  e.stopPropagation();
  if(name==='pointerdown')bar.setPointerCapture(e.pointerId);
  if(name==='pointermove'&&bar.hasPointerCapture(e.pointerId)){
    splitPosition=limit(stagePoint(e).x/stage.clientWidth,.04,.96);layoutSplit()
  }
});
bar.ondblclick=e=>{e.stopPropagation();splitPosition=.5;layoutSplit()};
function studioLayout(wide){
  $('editor').classList.toggle('studio',wide);
  $('layoutToggle').querySelector('span').textContent=wide?'底部布局':'侧栏布局';
  if(img){layout();controlsPanel()}
}
$('layoutToggle').onclick=()=>{
  const wide=!$('editor').classList.contains('studio');
  studioLayout(wide);
  try{localStorage.setItem('prism.layout',wide?'side':'bottom')}catch{}
};
let preferred=true;try{preferred=localStorage.getItem('prism.layout')!=='bottom'}catch{}
studioLayout(preferred&&!mobile);
const desktopQuery=matchMedia('(min-width:940px) and (min-height:551px)');
desktopQuery.addEventListener('change',()=>{if(img)controlsPanel()});
function useInspector(){return desktopQuery.matches&&$('editor').classList.contains('studio')}
function inspector(host,list,base){
  const container=el(host,'deskControls');
  for(const [key,title,min=0] of list){
    const line=el(container,'deskLine'),label=el(line,'','label'),input=el(line,'','input'),val=el(line,'','output');
    label.innerHTML=detailGlyph(key)||glyph(title,base);
    el(label,'','span',title);label.dataset.item=title;
    input.id='value-'+key;input.type='range';input.min=min;input.max=100;input.value=fieldValue(key);
    input.setAttribute('aria-label',title);label.htmlFor=input.id;
    val.title='还原 '+title;
    function paint(){
      const k=+input.value,f=(k-min)*100/(100-min),z=min<0?50:0,l=Math.min(z,f),r=Math.max(z,f);
      input.style.setProperty('--gradient','linear-gradient(to right,var(--line) '+l+'%,var(--accent) '+l+'% '+r+'%,var(--line) '+r+'%)');
      val.textContent=k;line.classList.toggle('marked',isChanged(key));
      if(isChanged(key))val.setAttribute('aria-current','true');else val.removeAttribute('aria-current')
    }
    function choose(){
      if(!session)return;
      session.key=key;
      if(!SIDED.has(key)&&side){
        side='';
        for(const control of container.querySelectorAll('input')){
          control.value=fieldValue(control.id.substring(6));control.repaint()
        }
      }
      showContext()
    }
    input.repaint=paint;
    label.onclick=()=>{choose();input.focus({preventScroll:true})};
    input.onpointerdown=input.onfocus=choose;
    input.oninput=()=>{if(session.key!==key)choose();writeValue(key,+input.value);paint()};
    input.onchange=()=>{commit();schedule()};
    val.onclick=()=>{choose();input.value=0;input.oninput();input.onchange()};
    paint()
  }
  el(container,'methodHint','p','点击数值还原单项。按住对比查看原图。')
}
function toggleLockEditor(on){
  const s=session;
  if(!s)return;
  if(on){
    s.lockStart=snapshot();s.lockFrames=s.frames;s.lockIndex=s.pos;
    s.frames=[s.lockStart];s.pos=0;s.lockMode='保护';s.lockSize=s.size;s.size=14;
    s.pan=false;s.retarget=false
  }else{
    s.frames=s.lockFrames;s.pos=s.lockIndex;s.lockMode='';s.size=s.lockSize;
    s.lockFrames=null;commit()
  }
  controlsPanel();schedule()
}
function lockPanel(){
  miniSliders(panel,[['size','大小',1]]);
  const row=strip(panel,'choices toolRow');
  for(const name of ['保护','解除保护'])item(row,name,()=>{session.lockMode=name;controlsPanel()},session.lockMode===name);
  item(row,'清空保护',()=>{state.warps=state.warps.filter(mark=>!['保护','解除保护'].includes(mark.mode));commit();schedule()},false,false,'reset')
}
