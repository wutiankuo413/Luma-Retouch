'use strict';
const $=id=>document.getElementById(id),one=(s,root=document)=>root.querySelector(s);
const canvas=$('picture'),stage=$('stage'),panel=$('panel'),nav=$('nav'),overlay=$('overlay');
const mobile=!!window.PrismNative,winBridge=window.chrome?.webview;
const delay=ms=>new Promise(r=>setTimeout(r,ms));
let img=null,analysis,state=fresh(),states=[],idx=0,session=null,tab='人像';
let faceIndex=0,bodyIndex=0,side='',filmCategory='全部',fileIntent=null;
let zoom=1,dx=0,dy=0,comparing=false,busy=false,loading=false,previewing=false,renderError=false;
let savedState='',timer,frame=0,refineTimer,photoId=0,focusGuide=false,guideTimer;
const snapshot=()=>JSON.stringify(state);
const dirty=()=>!!img&&snapshot()!==savedState;
const modal=()=>one('dialog[open]');
const tool=()=>session?.tool||'';
const group=()=>session?.group||'';
const emptyAnalysis=()=>({faces:null,bodies:null,mask:null,hair:null,patches:[],backgrounds:[],tasks:{},thumbs:{}});
const activePerson=()=>tool()==='自动美体'?bodyIndex:faceIndex;
const brushTool=()=>['瘦脸瘦身','手动美颜','消除笔','马赛克','局部调节'].includes(tool())||
  (tool()==='抠图'&&['保留','擦除'].includes(group()));
function el(parent,cls='',tag='div',text=''){
  const n=document.createElement(tag);if(cls)n.className=cls;if(text)n.textContent=text;parent.append(n);return n
}
function btn(parent,name,action,cls='',icon='',fallback=''){
  const b=el(parent,cls,'button');b.type='button';b.setAttribute('aria-label',name);b.title=name;
  if(icon)b.innerHTML=glyph(icon,fallback);
  if(!cls.includes('iconOnly'))el(b,'','span',name);
  b.onclick=action;return b
}
function tell(msg,ms=2700){
  clearTimeout(timer);$('toast').textContent=msg;$('toast').hidden=false;
  timer=setTimeout(()=>$('toast').hidden=true,ms)
}
function ask(title,body,yes='确定'){
  const d=$('confirm');one('h2',d).textContent=title;one('p',d).textContent=body;one('.primary',d).textContent=yes;
  d.returnValue='';d.showModal();
  return new Promise(resolve=>d.onclose=()=>resolve(d.returnValue==='yes'))
}
function enter(title,initial='',max=240){
  const d=$('entry'),input=one('textarea',d);one('h2',d).textContent=title;
  input.value=initial;input.maxLength=max;input.placeholder=max>60?'输入文字':'输入配方名';
  d.returnValue='';d.showModal();input.focus();input.select();
  return new Promise(resolve=>d.onclose=()=>resolve(d.returnValue==='yes'?input.value.trim():null))
}
function sheet(title){
  const d=$('sheet');one('h2',d).textContent=title;
  const contents=one('.content',d);contents.replaceChildren();d.showModal();return contents
}
function setBusy(message=''){
  busy=!!message;
  $('editor').inert=busy;$('home').inert=busy;
  if(img)progress(message);else if(message)tell(message,60000);
  if(img)historyState()
}
function progress(message){
  $('processing').hidden=!message;
  one('span',$('processing')).textContent=message
}
function pick(intent=null){
  if(busy||loading||modal())return;
  fileIntent=intent;$('file').click()
}
$('open').onclick=$('start').onclick=()=>pick();
$('quick').onclick=()=>pick('推荐');
$('example').onclick=()=>loadPhoto('lake.png','风景');
for(const b of document.querySelectorAll('[data-sample]')){
  b.onclick=async()=>{
    const id=b.dataset.sample;
    await loadPhoto(id,({'full.png':'自动美体','case.png':'消除笔','side.png':'自动美颜','lake.png':'风景'})[id]);
    if(id==='side.png'&&tool()==='自动美颜'&&analysis.faces?.length)groupChoice('光影')
  }
}
function showFavorites(names){
  $('quickGrid').replaceChildren();
  for(const name of names)btn($('quickGrid'),name,()=>pick(name),'quick',name)
}
showFavorites(shortcuts);
$('file').onchange=e=>{
  const f=e.target.files[0],intent=fileIntent;fileIntent=null;e.target.value='';
  if(!f)return;
  if(intent==='background')loadBackground(f);else loadPhoto(f,intent)
};
document.ondragover=e=>e.preventDefault();
document.ondrop=e=>{e.preventDefault();if(!modal()&&e.dataTransfer.files[0])loadPhoto(e.dataTransfer.files[0])};
document.onpaste=e=>{if(!modal()&&e.clipboardData.files[0])loadPhoto(e.clipboardData.files[0])};
async function decode(source,background=false){
  const local=typeof source==='string';
  if(!local&&!/^image\/(png|jpeg|webp)$/i.test(source.type)&&!(/\.(jpe?g|png|webp)$/i).test(source.name))throw Error('format');
  const url=local?source:URL.createObjectURL(source);
  try{
    const photo=new Image();photo.src=url;await photo.decode();
    const w=photo.naturalWidth,h=photo.naturalHeight;
    const limitPx=background?4000000:mobile?10000000:32000000;
    const ratio=Math.min(1,Math.sqrt(limitPx/(w*h)),(mobile?4096:8192)/Math.max(w,h));
    const original={source,w,h};
    if(ratio>=1)return {photo,reduced:false,original};
    const next=makeCanvas();next.width=Math.max(1,Math.floor(w*ratio));next.height=Math.max(1,Math.floor(h*ratio));
    const ctx=next.getContext('2d');ctx.imageSmoothingQuality='high';ctx.drawImage(photo,0,0,next.width,next.height);
    return {photo:next,reduced:true,original}
  }finally{if(!local)URL.revokeObjectURL(url)}
}
async function loadBackground(file){
  if(!session||tool()!=='抠图'||busy)return;
  setBusy('正在打开背景…');
  try{
    const {photo}=await decode(file,true);
    analysis.backgrounds.push(photo);state.background='photo';state.backgroundId=analysis.backgrounds.length-1;state.cut=true;
    commit();controlsPanel();draw()
  }catch{tell('无法打开这张背景图')}
  finally{setBusy()}
}
async function loadPhoto(source,intent=null){
  if(busy||loading||modal())return;
  if(dirty()){
    const safe=Projects.enabled&&await Projects.flush();
    if(!await ask('打开其他照片？',safe?'编辑已保存到本机草稿。':'当前修改未保存，打开新照片会丢失修改。','继续打开'))return
  }
  setBusy('正在打开照片…');
  let reduced;
  try{
    const result=await decode(source);
    img=result.photo;reduced=result.reduced;photoId++;analysis=emptyAnalysis();analysis.original=result.original;Projects.start(source);
    faceIndex=bodyIndex=0;side='';session=null;state=fresh();states=[snapshot()];idx=0;savedState=states[0];
    disableSplit();
    $('name').textContent=source.name||({'portrait.png':'春日人像','full.png':'海边全身照','side.png':'窗边侧脸','case.png':'旅行箱 · 试用框选','lake.png':'雪山湖畔'})[source]||'照片';
    $('home').hidden=true;$('editor').hidden=false;$('toast').hidden=true;
    filmCategory='全部';comparing=false;zoom=1;dx=dy=0;focusGuide=false;
    $('original').hidden=true;$('panelHint').hidden=true;
    selectTab(intent==='滤镜'?'滤镜':'人像');draw();
    if(reduced)tell('编辑预览为 '+img.width+' × '+img.height+'，导出时可选原片尺寸',4800)
  }catch(e){console.error(e);tell('请打开有效的 JPG、PNG 或 WebP 图片');return}
  finally{setBusy()}
  if(intent==='光比')return LightBalance.open();
  if(intent==='风景'||intent==='推荐')return LumaAuto.start(intent,true);
  if(intent==='滤镜'||!intent)return;
  if(typeof intent==='object')await applyRecipe(intent);
  else await openTool(intent)
}
function historyState(){
  const index=session?session.pos:idx,items=session?session.frames:states;
  $('undo').disabled=busy||loading||!index;$('redo').disabled=busy||loading||index>=items.length-1
}
function record(items,index,encoded){
  if(items[index]!==encoded){
    items.splice(index+1);items.push(encoded);
    let bytes=0;
    for(let i=items.length-1;i>=0;i--){
      bytes+=items[i].length;
      if((bytes>9500000||items.length-i>80)&&i<items.length-2){items.splice(0,i+1);break}
    }
    return items.length-1
  }
  return index
}
function commit(){
  const text=snapshot();
  if(session)session.pos=record(session.frames,session.pos,text);else idx=record(states,idx,text);
  historyState();afterEdit()
}
function syncEditorCursor(){
  if(!session)return;
  if(tool()==='文字'){
    const last=state.texts.length-1;
    if(session.textIndex<0||session.textIndex>last)session.textIndex=last
  }
  if(tool()==='手动美体'&&!session.lockMode){
    const base=session.regionBase;
    if(state.regions.length>base){
      session.regionIndex=state.regions.length-1;
      session.group=state.regions[session.regionIndex].kind
    }else session.regionIndex=base
  }
  if(tool()==='抠图'&&['智能抠图','发丝精抠'].includes(group()))session.group=state.hair?'发丝精抠':'智能抠图'
}
function step(by){
  if(!img||busy||loading||modal())return;
  const list=session?session.frames:states,next=(session?session.pos:idx)+by;
  if(!list[next])return;
  if(session)session.pos=next;else idx=next;
  state=JSON.parse(list[next]);
  syncEditorCursor();controlsPanel();draw();afterEdit()
}
$('undo').onclick=()=>step(-1);$('redo').onclick=()=>step(1);
function getAnalysis(kind){
  const key=({face:'faces',body:'bodies',cut:'mask'})[kind],a=analysis;
  if(a[key]!=null)return Promise.resolve(a[key]);
  if(!a.tasks[kind]){
    const current=img;
    a.tasks[kind]=PortraitVision.get(kind,current,()=>img===current).then(result=>{
      if(current===img)a[key]=result;return result
    }).finally(()=>delete a.tasks[kind])
  }
  return a.tasks[kind]
}
function firstGroup(t){return Object.keys(GROUPS[t])[0]}
async function openTool(name,key=''){
  if(loading||busy||modal()||!img)return;
  if(name==='导入图片'){pick();return}
  if(name==='添加文字')name='文字';
  const shortcut=name;
  if(name==='一键美颜')name='自动美颜';
  if(name==='智能消除')name='消除笔';
  if(['智能抠图','换背景','发丝精抠'].includes(name))name='抠图';
  if(adjNames[name]){key=adjNames[name];name='调节'}
  if(!GROUPS[name])return;
  if(session&&!await finishCurrent())return;
  const groupName=firstGroup(name),before=snapshot();
  const current=session={tool:name,group:groupName,key:key||GROUPS[name][groupName][0]?.[0],before,frames:[before],pos:0,
    size:({'手动美颜':4,'马赛克':8,'消除笔':6,'抠图':9,'瘦脸瘦身':26})[name]||12,
    method:'ai',power:name==='抠图'?100:55,textIndex:state.texts.length-1,regionBase:state.regions.length,regionIndex:state.regions.length};
  side='';focusGuide=false;
  if(name==='手动美体')newRegion();
  if(name==='局部调节')LocalColor.init();
  const kind=isFaceTool(name)?'face':name==='自动美体'?'body':['抠图','背景虚化'].includes(name)?'cut':'';
  if(name==='抠图'&&state.hair)current.group='发丝精抠';
  if(kind){
    loading=true;controlsPanel();
    progress({face:'正在定位面部…',body:'正在定位身体…',cut:'正在提取人像…'}[kind]);
    try{
      const result=await getAnalysis(kind);
      if(session!==current)return;
      if(kind==='face'&&result?.length){
        if(shortcut==='一键美颜'){(state.faces[faceIndex]??={}).beauty=52;commit()}
      }
      if(kind==='cut'){
        if(name==='背景虚化'&&!result){current.failed=true}
        else{
          state.cut=true;
          if(name==='背景虚化')state.background='blur';
          else if(shortcut==='换背景'){current.group='背景';if(state.background==='transparent')state.background='#ffffff'}
          else if(state.background==='blur')state.background='transparent';
          if(!result&&!state.hair&&shortcut!=='发丝精抠'){current.group='擦除';tell('没有识别到人像，可手动擦除背景')}
          commit()
        }
      }
    }catch(e){console.warn(e);current.failed=true}
    finally{if(session===current){loading=false;progress('')}}
  }
  if(session!==current)return;
  controlsPanel();draw();
  if(shortcut==='发丝精抠'){current.failed=false;await matteMode(true)}
  if(usesProtection(name)&&state.protect&&session===current)prepareProtection();
  if(name==='文字'&&current.textIndex<0)await addText();
  if(kind==='face'&&analysis.faces?.length>1)flashGuide()
}
function endTool(ok,repaint=true){
  if(!session||busy)return;
  const old=session;
  if(old.lockMode){
    if(!ok){
      state=JSON.parse(old.lockStart);
      old.frames=old.lockFrames;old.pos=old.lockIndex;
    }
    toggleLockEditor(false);return
  }
  if(ok&&loading)return;
  if(ok&&old.tool==='消除笔'&&state.selection.length){
    if(hasSelection())return removeSelected(true);
    state.selection=[]
  }
  if(old.detail){zoom=old.detail.zoom;dx=old.detail.dx;dy=old.detail.dy}
  $('pointer').style.display='none';
  if(ok&&old.tool==='手动美体'&&!state.regions[old.regionIndex]?.strength)state.regions.splice(old.regionIndex,1);
  if(ok&&old.tool==='局部调节')LocalColor.finish();
  session=null;loading=false;progress('');focusGuide=false;side='';guideBox=null;
  if(!ok){state=JSON.parse(old.before);afterEdit()}else commit();
  if(repaint){controlsPanel();draw()}
}
function newRegion(){
  session.regionIndex=Math.min(session.regionIndex,state.regions.length);
  const c=crop(img,state),pt=viewMatrix(img,state,c.cw,c.ch).inverse().transformPoint({x:c.cw/2,y:c.ch/2});
  state.regions[session.regionIndex]={kind:group(),x:pt.x,y:pt.y,areaW:55,areaH:42,strength:0,turn:state.rot}
}
async function finishCurrent(){
  if(busy||loading)return false;
  if(session?.lockMode)endTool(true);
  if(session)await endTool(true);
  return !session&&!busy
}
function resetAll(){
  if(busy||loading||!img)return;
  if(session?.lockMode)endTool(false,false);
  if(session)endTool(false,false);
  state=fresh();commit();controlsPanel();fit()
}
function selectTab(t){
  if(session){endTool(true,false);if(session)return}
  tab=t;controlsPanel();schedule()
}
$('ok').onclick=()=>endTool(true);$('cancel').onclick=()=>endTool(false);
$('reset').onclick=async()=>{
  if(busy||loading||!img)return;
  if(session?.lockMode){state=JSON.parse(session.lockStart);commit();controlsPanel();draw();return}
  if(session){
    state=JSON.parse(session.before);
    if(tool()==='抠图')session.group=state.hair?'发丝精抠':'智能抠图';
    if(tool()==='手动美体'){session.regionIndex=state.regions.length;newRegion()}
    if(tool()==='文字')session.textIndex=state.texts.length-1;
    commit();controlsPanel();draw();tell('已恢复进入此工具前的效果')
  }else if(await ask('重置全部修改？','恢复到打开时的照片，仍可以撤销。','重置')){
    resetAll()
  }
};
async function leave(){
  if(busy)return;
  if(session){endTool(false);return}
  if(!dirty()&&Projects.enabled)await Projects.flush();
  if(dirty()){
    const safe=Projects.enabled&&await Projects.flush();
    if(!await ask('退出编辑？',safe?'编辑已保存，可从首页的本机草稿继续。':'未保存的修改将丢失。','退出'))return
  }
  Projects.close();
  disableSplit();photoId++;img=analysis=null;canvas.width=1;overlay.width=1;
  GradeGPU.release();
  state=fresh();states=[];idx=0;panel.replaceChildren();
  $('editor').hidden=true;$('home').hidden=false;$('toast').hidden=true
}
$('back').onclick=leave;
window.back=()=>{
  if(busy)return true;
  if(modal()){modal().close('cancel');return true}
  if(!img)return false;
  leave();return true
};
window.hasUnsaved=()=>busy||dirty();
