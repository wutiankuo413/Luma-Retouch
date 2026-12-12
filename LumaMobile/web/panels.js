'use strict';
function reveal(b,center=false){
  const p=b?.parentElement;if(!p||p.scrollWidth<=p.clientWidth)return;
  const a=p.getBoundingClientRect(),r=b.getBoundingClientRect();
  if(center)p.scrollLeft+=(r.left+r.width/2)-(a.left+a.width/2);
  else if(r.right>a.right-4)p.scrollLeft+=r.right-a.right+8;
  else if(r.left<a.left+4)p.scrollLeft+=r.left-a.left-8
}
function wheelScroll(e){
  if(Math.abs(e.deltaY)>Math.abs(e.deltaX)&&this.scrollWidth>this.clientWidth){e.preventDefault();this.scrollLeft+=e.deltaY}
}
function strip(parent,name=''){const row=el(parent,'strip '+name);row.onwheel=wheelScroll;return row}
function changed(name){
  if(name==='HSL')return Object.values(state.hsl).some(hasValues);
  if(name==='曲线')return Object.keys(state.curves).length;
  if(name==='局部调节')return state.local.length;
  if(adjNames[name])return !!state[adjNames[name]];
  if(isFaceTool(name)){
    const keys=controls(GROUPS[name]).map(([k])=>k);
    return Object.values(state.faces).some(v=>keys.some(k=>v[k]||v['L_'+k]||v['R_'+k]))
  }
  if(name==='瘦脸瘦身')return !!state.warps.length;
  if(name==='手动美体')return !!state.regions.length;
  if(name==='自动美体')return Object.values(state.bodies).some(hasValues);
  if(name==='构图')return !!(state.ratio||state.zoom||state.rot||state.flip);
  if(name==='抠图')return state.cut;
  if(name==='消除笔')return !!state.patches.length||state.marks.some(s=>s.tool===name);
  if(name==='背景虚化')return state.cut&&state.background==='blur';
  if(name==='文字')return !!state.texts.length;
  return state.marks.some(s=>s.tool===name)
}
function item(row,title,run,selected=false,edited=false,iconName=title,fallback=''){
  const b=btn(row,title,run,'item'+(selected?' on':'')+(edited?' edited':''),iconName,fallback);
  b.dataset.item=title;b.setAttribute('aria-pressed',String(!!selected));return b
}
function tabButton(row,text,active,action){
  const b=btn(row,text,action,'labelTab'+(active?' on':''));
  b.setAttribute('aria-pressed',String(!!active));return b
}
function setPerson(n){
  if(tool()==='自动美体')bodyIndex=n;else faceIndex=n;
  if(session.detail)focusFace();
  controlsPanel();flashGuide()
}
function retarget(){
  session.retarget=!session.retarget;
  controlsPanel();drawOverlay()
}
function showContext(){
  const bar=$('context');bar.replaceChildren();bar.onwheel=wheelScroll;
  if(loading)return;
  const t=tool(),face=isFaceTool(t),body=t==='自动美体';
  if(t==='局部调节'){LocalColor.options(bar);return}
  if(session?.lockMode){
    btn(bar,'完成保护',()=>toggleLockEditor(false),'pill on','check');
    btn(bar,'精细轮廓',detailProtection,'pill'+(state.fineProtect&&state.protect?' on':''),'发丝精抠');
    return
  }
  const people=face?analysis.faces:body?analysis.bodies:null;
  if(people?.length>1){
    const row=el(bar,'personRow');
    for(let i=0;i<people.length;i++){
      const b=btn(row,'人物 '+(i+1),()=>setPerson(i),'person iconOnly'+(i===activePerson()?' on':''));
      const pic=el(b,'','canvas');pic.width=pic.height=68;
      const p=face?people[i]:people[i].points;
      const k=face?Pt.dist(p[234],p[454])*1.6:Pt.dist(p[11],p[12])*1.06;
      const {x,y}=p[face?1:0];
      pic.getContext('2d').drawImage(img,x-k/2,y-k/2,k,k,0,0,68,68)
    }
  }
  if(face&&people?.length&&!session.retarget){
    if(SIDED.has(session.key)){
      const toggle=el(bar,'switch');
      const f=people[faceIndex],m=viewMatrix(img,state,1,1);
      const flipped=m.transformPoint(f[468]).x>m.transformPoint(f[473]).x;
      for(const [k,label] of [[flipped?'R_':'L_','左'],['','双侧'],[flipped?'L_':'R_','右']]){
        btn(toggle,label,()=>{side=k;controlsPanel();flashGuide()},side===k?'on':'')
      }
    }
    btn(bar,session.detail?'看全图':'局部放大',toggleDetail,'pill'+(session.detail?' on':''),session.detail?'minus':'plus');
    if(!SIDED.has(session.key))btn(bar,'框选人脸',retarget,'pill')
  }
  if(face&&session.retarget)btn(bar,'退出框选',retarget,'pill');
  if(usesProtection(t)){
    btn(bar,'背景保护',()=>{state.protect=!state.protect;commit();showContext();if(state.protect)prepareProtection();schedule()},'pill'+(state.protect?' on':''),'保护');
    if(t!=='瘦脸瘦身')btn(bar,'编辑保护',()=>toggleLockEditor(true),'pill editLock','手动美颜')
    if(t==='瘦脸瘦身')btn(bar,'精细轮廓',detailProtection,'pill'+(state.fineProtect&&state.protect?' on':''),'发丝精抠')
  }
  if(brushTool())btn(bar,'移动',()=>{session.pan=!session.pan;showContext();drawOverlay()},'pill'+(session.pan?' on':''),'推拉');
  if(t==='抠图')btn(bar,'检视底色',()=>{
    session.checkColor=((session.checkColor||0)+1)%4;
    applyMattePreview();showContext()
  },'pill'+(session.checkColor?' on':''),'对比度');
  if(t==='构图')el(bar,'stat','span',crop(img,state).cw+' × '+crop(img,state).ch);
  if(!session&&tab==='光比')LightBalance.context(bar);
  if(!session&&(tab==='风景'||tab==='推荐'))LumaAuto.context(bar,tab);
  if(!session&&tab==='人像')btn(bar,'配方',recipesSheet,'pill','recipe');
  if(t==='手动美体')btn(bar,'新建区域',()=>{if(state.regions[session.regionIndex]?.strength){session.regionIndex=state.regions.length;newRegion();controlsPanel();schedule()}else tell('请先调整当前区域')},'pill','plus')
}
function fieldValue(key){
  if(tool()==='HSL')return state.hsl[group()]?.[key]||0;
  if(tool()==='局部调节')return key==='size'?session.size:LocalColor.current()[key];
  if(session?.lockMode&&key==='size')return session.size;
  if(isFaceTool(tool())){
    const data=state.faces[faceIndex];
    if(side&&SIDED.has(key))return data?.[side+key]??data?.[key]??0;
    return data?.[key]||0
  }
  if(tool()==='自动美体')return state.bodies[bodyIndex]?.[key]||0;
  if(tool()==='手动美体')return state.regions[session.regionIndex]?.[key]??GROUP_DEFAULTS[key];
  if(tool()==='文字')return state.texts[session.textIndex]?.[key]??GROUP_DEFAULTS[key];
  if(key==='size'||key==='power')return session[key];
  return state[key]||0
}
function writeValue(key,value){
  if(tool()==='HSL'){
    const v=state.hsl[group()]??={};v[key]=value;
    if(!hasValues(v))delete state.hsl[group()];
    schedule(true);return
  }
  if(tool()==='局部调节'){LocalColor.change(key,value);return}
  if(session?.lockMode&&key==='size'){session.size=value;flashBrush();return}
  if(isFaceTool(tool())){
    const v=state.faces[faceIndex]??={};
    if(side&&SIDED.has(key)){
      if(value===(v[key]||0))delete v[side+key];else v[side+key]=value
    }else{
      if(value)v[key]=value;else delete v[key];
      delete v['L_'+key];delete v['R_'+key]
    }
    if(!Object.keys(v).length)delete state.faces[faceIndex]
  }else if(tool()==='自动美体'){
    const v=state.bodies[bodyIndex]??={};
    if(value)v[key]=value;else delete v[key];
    if(!Object.keys(v).length)delete state.bodies[bodyIndex]
  }else if(tool()==='手动美体'){
    if(!state.regions[session.regionIndex])newRegion();
    state.regions[session.regionIndex][key]=value;state.regions[session.regionIndex].kind=group()
  }else if(tool()==='文字'){
    if(state.texts[session.textIndex])state.texts[session.textIndex][key]=value
  }else if(['size','power'].includes(key)){
    session[key]=value;flashBrush();return
  }else{
    if(['抠图','背景虚化'].includes(tool())){state.cut=true;if(tool()==='背景虚化')state.background='blur'}
    state[key]=value
  }
  schedule(true)
}
function slider(host,spec){
  if(!spec)return;
  const [key,title,min=0]=spec;
  const row=el(host,'slider'),track=el(row,'range');
  const input=el(track,'','input'),val=el(track,'val','output');
  input.type='range';input.min=min;input.max=100;input.value=fieldValue(key);
  input.setAttribute('aria-label',title);input.id='value-'+key;val.htmlFor=input.id;
  const center=el(track,'centerTick');center.hidden=min>=0;
  function update(){
    const k=+input.value,frac=(k-min)/(100-min)*100,neutral=min<0?50:0;
    const l=Math.min(frac,neutral),r=Math.max(frac,neutral);
    input.style.setProperty('--gradient','linear-gradient(to right,var(--line) '+l+'%,var(--accent) '+l+'% '+r+'%,var(--line) '+r+'%)');
    val.style.left='calc('+frac+'% + '+(9-.18*frac)+'px)';
    val.textContent=key==='zoom'?(100+2*k)+'%':key==='angle'?Math.round(1.8*k)+'°':k;
    input.setAttribute('aria-valuetext',String(val.textContent));
    for(const b of panel.querySelectorAll('[data-key]'))if(b.dataset.key===key)b.classList.toggle('edited',isChanged(key))
  }
  input.oninput=()=>{writeValue(key,+input.value);update()};
  input.onchange=()=>{
    if(!['size','power'].includes(key))commit();
    if(key==='zoom')controlsPanel();
    if(!['size','power'].includes(key))schedule()
  };
  val.onclick=()=>{input.value=GROUP_DEFAULTS[key]??fresh()[key]??0;input.oninput();input.onchange()};
  input.ondblclick=val.onclick;
  update();return input
}
function isChanged(key){
  if(['size','power'].includes(key))return false;
  const defaultValue=GROUP_DEFAULTS[key]??fresh()[key]??0;
  if(isFaceTool(tool())){
    const data=state.faces[faceIndex];
    if(data&&SIDED.has(key)&&(data['L_'+key]||data['R_'+key]))return true
  }
  return fieldValue(key)!==defaultValue
}
function chooseKey(key){
  session.key=key;if(!SIDED.has(key))side='';
  controlsPanel(true)
}
function groupChoice(name){
  if(name===group()&&!(tool()==='抠图'&&!state.cut))return;
  if(tool()==='抠图'&&['发丝精抠','智能抠图'].includes(name)){matteMode(name==='发丝精抠');return}
  if(tool()==='手动美体'){
    const item=state.regions[session.regionIndex];
    if(item?.strength){session.regionIndex=state.regions.length;session.group=name;newRegion()}
    else if(item)item.kind=name
  }
  session.group=name;session.key=GROUPS[tool()][name][0]?.[0];session.pan=false;side='';
  if(session.detail)focusFace();
  controlsPanel(true);schedule()
}
function drawKeys(host,list,base){
  const row=strip(host,'choices keyRow');
  for(const [key,title] of list){
    const selected=session.key===key;
    const b=item(row,title,()=>chooseKey(key),selected,isChanged(key),title,base);
    b.dataset.key=key;
    const art=detailGlyph(key);
    if(art)one('svg',b).outerHTML=art;
  }
}
function filmsPanel(){
  const groups=strip(panel,'groups');
  for(const key of Object.keys(filmSets))tabButton(groups,key,key===filmCategory,()=>{filmCategory=key;controlsPanel(true)});
  const tiles=strip(panel,'films');
  for(const film of filmSets[filmCategory]){
    const b=btn(tiles,film,()=>{if(state.film!==film){state.film=film;if(film!=='原图'&&state.amount===0)state.amount=100;commit();controlsPanel(true);schedule()}},'tile'+(film===state.film?' on':''));
    let thumb=analysis.thumbs[film];
    if(!thumb){
      thumb=analysis.thumbs[film]=makeCanvas();render(thumb,img,{...fresh(),film,ratio:1},146)
    }
    b.prepend(thumb)
  }
  if(state.film!=='原图')slider(panel,['amount','滤镜强度'])
}
function cropPanel(){
  if(group()==='裁剪'){
    const ratios=strip(panel,'groups');
    for(const [label,r] of [['原比例',0],['1:1',1],['3:4',.75],['4:3',4/3],['9:16',9/16],['16:9',16/9],['2:3',2/3],['3:2',1.5]]){
      tabButton(ratios,label,state.ratio===r,()=>{
        state.ratio=r;state.zoom=state.x=state.y=0;session.key='zoom';commit();controlsPanel();fit()
      })
    }
    const {w,h,cw,ch}=crop(img,state);
    const list=GROUPS.构图.裁剪.filter(([k])=>k==='zoom'||k==='x'&&w>cw||k==='y'&&h>ch);
    if(!list.some(a=>a[0]===session.key))session.key='zoom';
    slider(panel,list.find(a=>a[0]===session.key));
    const keys=strip(panel,'groups');
    for(const [key,text] of list)tabButton(keys,text,key===session.key,()=>chooseKey(key));
    tabButton(keys,'旋转 / 翻转',false,()=>groupChoice('旋转'))
  }else{
    const row=strip(panel,'choices');
    const update=()=>{state.x=state.y=0;commit();controlsPanel();fit()};
    item(row,'左转',()=>{state.rot=(state.rot+3)%4;update()},false,false,'undo');
    item(row,'右转',()=>{state.rot=(state.rot+1)%4;update()},false,false,'redo');
    item(row,'水平翻转',()=>{state.flip=!state.flip;update()},state.flip,false,'compare');
    item(row,'返回裁剪',()=>groupChoice('裁剪'),false,false,'构图')
  }
}
function miniSliders(host,list){
  if(!list.length)return;
  const spec=list.find(k=>k[0]===session.key)||list[0];
  const bar=el(host,'mini');
  for(const entry of list)tabButton(bar,entry[1],spec===entry,()=>chooseKey(entry[0]));
  slider(bar,spec)
}
function palette(host,kind,value,callback){
  const row=strip(host,'colors');
  if(kind==='background')btn(row,'选照片',()=>pick('background'),'pill','plus');
  const colors=kind==='text'?swatches.slice(1):swatches;
  for(const color of colors){
    const b=btn(row,color==='transparent'?'透明背景':color,()=>callback(color),'iconOnly color'+(value===color?' on':''));
    if(color!=='transparent')b.style.backgroundColor=color;else b.classList.add('checker')
  }
}
function textPanel(){
  const layer=state.texts[session.textIndex];
  const bar=strip(panel,'groups');
  tabButton(bar,'添加文字',false,()=>addText());
  if(!layer)return;
  tabButton(bar,'编辑',false,()=>addText(true));
  tabButton(bar,'加粗',layer.bold,()=>{layer.bold=!layer.bold;commit();controlsPanel();schedule()});
  tabButton(bar,'删除',false,()=>{state.texts.splice(session.textIndex,1);session.textIndex=state.texts.length-1;commit();controlsPanel();schedule()});
  if(state.texts.length>1)tabButton(bar,'切换图层',false,()=>{session.textIndex=(session.textIndex+1)%state.texts.length;controlsPanel();schedule()});
  miniSliders(panel,GROUPS.文字.文字);
  palette(panel,'text',layer.color,color=>{layer.color=color;commit();controlsPanel();schedule()})
}
async function addText(edit=false){
  const current=session,layer=state.texts[current.textIndex];
  const text=await enter(edit?'编辑文字':'添加文字',edit?layer.text:'');
  if(!session||session!==current)return;
  if(!text){if(!state.texts.length)endTool(false);return}
  if(edit)layer.text=text;
  else{
    const c=crop(img,state),p=viewMatrix(img,state,c.cw,c.ch).inverse().transformPoint({x:c.cw/2,y:c.ch/2});
    state.texts.push({text,x:p.x,y:p.y,fontSize:9,opacity:100,angle:0,color:'#ffffff',bold:false});
    session.textIndex=state.texts.length-1
  }
  commit();controlsPanel();draw()
}
function toolPanel(){
  const t=tool(),g=group(),list=GROUPS[t][g];
  if(session.lockMode){lockPanel();return}
  if(loading)el(panel,'empty'); 
  if(loading)return;
  if(session.failed||(isFaceTool(t)&&!analysis.faces?.length)||(t==='自动美体'&&!analysis.bodies?.length)||session.retarget){
    const face=isFaceTool(t);
    const action=el(panel,'empty');
    const title=session.retarget?'在照片上拖出方框，框住整张脸':session.failed?'无法自动定位，请换张照片或手动调整':face?'没有找到清晰的正脸':'请使用能看到肩部和腰胯的照片';
    el(action,'','p',title);
    const row=el(action,'row');
    if(face&&!session.retarget&&!session.failed)btn(row,'框选人脸',retarget,'pill');
    if(t==='背景虚化')btn(row,'手动抠图',()=>{endTool(false);openTool('抠图')},'pill');
    else if(!session.retarget)btn(row,face?'手动瘦脸':'手动美体',()=>{endTool(false);openTool(face?'瘦脸瘦身':'手动美体')},'pill');
    return
  }
  if(t==='构图'){cropPanel();return}
  if(t==='HSL'){pickColorPanel();return}
  if(t==='曲线'){curvePanel();return}
  if(t==='局部调节'){LocalColor.tools();return}
  if(t==='消除笔'){removalPanel();return}
  if(t==='文字'){textPanel();return}
  const keys=Object.keys(GROUPS[t]);
  if(isFaceTool(t)||t==='自动美体'||t==='调节'){
    if(t==='面部重塑'||t==='面部提拉'){
      const settings=el(panel,'expressionRow');
      const points=analysis.faces[faceIndex],oblique=Math.abs(FaceSurface.fit(points).yaw)>.32;
      el(settings,'','span',points[0].pose?(oblique?'3D 侧脸适配':'3D 面部定位'):'平面定位');
      const on=!fieldValue('freeExpression');
      const toggle=btn(settings,'表情保护',()=>{
        writeValue('freeExpression',on?1:0);commit();controlsPanel()
      },'pill'+(on?' on':''),'保护');
      toggle.setAttribute('aria-pressed',String(on))
    }
    if(keys.length>1){
      const tabs=strip(panel,'groups');
      for(const k of keys)tabButton(tabs,k,k===g,()=>groupChoice(k))
    }
    const current=list.find(([k])=>k===session.key)||list[0];
    const base=t==='自动美体'?'自动美体':g==='提拉'?'面部提拉':g;
    if(useInspector())inspector(panel,list,base);
    else{slider(panel,current);drawKeys(panel,list,base)}
    if(t==='自动美体'&&g==='精调'){
      const points=analysis.bodies[bodyIndex].points;
      const tips={waistline:'肩部和腰胯',upperArm:'上臂',forearm:'前臂',thigh:'大腿',knee:'膝部',ankle:'脚踝',neck:'颈部'};
      const ids={waistline:[23,24],upperArm:[13,14],forearm:[15,16],thigh:[25,26],knee:[25,26],ankle:[27,28],neck:[0]};
      const missing=k=>(ids[k]||[]).every(i=>points[i].v<.35||points[i].x<0||points[i].x>img.width||points[i].y<0||points[i].y>img.height);
      for(const [k] of list)if(missing(k)){
        const input=$('value-'+k);if(input)input.disabled=true;
        const keyButton=one('[data-key="'+k+'"]',panel);if(keyButton)keyButton.classList.add('unseen')
      }
      if(missing(session.key))el(panel,'bodyWarning','p','未定位到'+tips[session.key]+'，可改用手动美体')
    }
    return
  }
  if(t==='抠图'&&g==='背景'){
    palette(panel,'background',state.background,color=>{
      state.cut=true;state.background=color;commit();controlsPanel();schedule()
    })
  }else miniSliders(panel,list);
  if(t==='抠图'&&['保留','擦除'].includes(g)){
    const actions=strip(panel,'groups maskActions');
    tabButton(actions,'反选',state.invertMask,()=>{state.cut=true;state.invertMask=!state.invertMask;commit();controlsPanel();schedule()});
    tabButton(actions,'清空笔迹',false,()=>{state.trim=[];commit();controlsPanel();schedule()})
  }
  if(keys.length>1){
    const row=strip(panel,'choices toolRow');
    for(const k of keys)item(row,k,()=>groupChoice(k),k===g&&(t!=='抠图'||state.cut),false,k,k==='背景'?'导入图片':'脸型')
  }
}
function controlsPanel(follow=false){
  if(!img)return;
  applyMattePreview();
  const previous=panel.dataset.name||'',current=session?tool()+'-'+group():tab;
  const positions=new Map([...panel.querySelectorAll('.strip')].map(x=>[x.className,x.scrollLeft]));
  const panelTop=panel.scrollTop,navLeft=nav.scrollLeft;nav.replaceChildren();panel.replaceChildren();
  panel.dataset.name=current;
  $('deskCaption').textContent=session?tool():tab;
  nav.hidden=!!session;$('finish').hidden=!session;$('toolTitle').textContent=tool();
  $('ok').disabled=loading||session?.retarget||false;
  $('reset').disabled=loading;$('export').disabled=loading;
  $('open').disabled=loading;$('more').disabled=loading;
  $('drawer').classList.toggle('sub',!!session);$('editor').classList.toggle('sub',!!session);
  $('editor').classList.toggle('autoMode',!session&&(tab==='推荐'||tab==='风景'||tab==='光比'));
  if(session)toolPanel();
  else{
    for(const name of Object.keys(menu)){
      const b=tabButton(nav,name,name===tab,()=>selectTab(name));b.dataset.tab=name;
    }
    nav.onwheel=wheelScroll;nav.scrollLeft=navLeft;reveal(one('.on',nav));
    if(tab==='光比')LightBalance.controls(panel);
    else if(tab==='风景'||tab==='推荐')LumaAuto.panel(tab);
    else if(tab==='滤镜')filmsPanel();
    else{
      const row=strip(panel,'choices rootChoices');
      for(const name of menu[tab])item(row,name,()=>openTool(name),false,changed(name))
    }
  }
  for(const row of panel.querySelectorAll('.strip')){
    if(current===previous)row.scrollLeft=positions.get(row.className)||0;
    const choice=one('.on',row);
    if(choice)reveal(choice,follow&&row.classList.contains('keyRow'))
  }
  showContext();historyState();
  const hint=$('panelHint');
  const hints={'手动美体':'拖动虚线框定位，拖动圆点调整大小','文字':'拖动文字可调整位置','瘦脸瘦身':group()==='推拉'?'沿想调整的方向轻推':group()==='保护'?'涂抹不希望变形的区域':'','构图':group()==='裁剪'?'拖动取景，双指缩放':''};
  hint.textContent=loading?'':hints[tool()]||'';
  hint.hidden=!hint.textContent;
  if(tool()==='消除笔')updateRemoval();
  if(session?.lockMode){
    $('toolTitle').textContent=$('deskCaption').textContent='编辑保护区域';
    hint.hidden=false;hint.textContent='涂抹需要固定的区域，绿色部分保持原位'
  }
  stage.classList.toggle('brushing',!!(session&&brushTool()&&!session.pan));
  panel.scrollTop=previous===current?panelTop:0;
  layout()
}

