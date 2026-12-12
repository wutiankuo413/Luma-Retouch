'use strict';
// Each draft has an atomic manifest. A single transaction updates the manifest
// and the raster assets it references, so interrupted writes keep the last save.
const Projects=(()=>{
  let database,enabled=false,current=null,timer=0,queue=Promise.resolve(),rev=0,notified=false;
  try{enabled=localStorage.getItem('prism.autosave')==='on'}catch{}
  function open(){
    if(!database)database=new Promise((ok,fail)=>{
      const request=indexedDB.open('PrismLocalProjects',1);
      request.onupgradeneeded=()=>{
        const db=request.result;
        db.createObjectStore('drafts',{keyPath:'id'});
        db.createObjectStore('assets')
      };
      request.onsuccess=()=>{request.result.onversionchange=()=>{request.result.close();database=null};ok(request.result)};
      request.onerror=()=>fail(request.error)
    }).catch(e=>{database=null;throw e});
    return database
  }
  function request(r){return new Promise((ok,fail)=>{r.onsuccess=()=>ok(r.result);r.onerror=()=>fail(r.error)})}
  function done(tx){
    return new Promise((ok,fail)=>{tx.oncomplete=()=>ok(true);tx.onabort=()=>fail(tx.error||Error('保存中断'))})
  }
  const key=(id,name)=>[id,name];
  const range=id=>IDBKeyRange.bound([id,''],[id,'\uffff']);
  function start(source,id,keys=[]){
    clearTimeout(timer);rev++;
    current={id:id||crypto.randomUUID(),source,keys:new Set(keys),last:null};notified=false;
    status(enabled?'自动草稿已开启':'自动草稿已关闭')
  }
  function status(text){$('draftStatus').textContent=text}
  function close(){clearTimeout(timer);current=null;rev++;refresh()}
  function encode(input){
    if(input instanceof Blob)return input.arrayBuffer().then(data=>new Blob([data],{type:input.type}));
    let c=input;
    if(!(input instanceof HTMLCanvasElement)){
      c=makeCanvas();c.width=input.width;c.height=input.height;c.getContext('2d').drawImage(input,0,0)
    }
    return new Promise((ok,fail)=>c.toBlob(b=>{
      if(c!==input)c.width=1;
      b?ok(b):fail(Error('无法读取图片'))
    },'image/png'))
  }
  function collect(s,a,doc){
    const parts=new Map();
    if(typeof doc.source!=='string')parts.set('photo',doc.source);
    if(((s.cut&&s.hair)||s.fineProtect)&&a.hair)parts.set('hair',a.hair);
    if(a.mask&&(s.cut||s.protect&&(Object.keys(s.faces).length||Object.keys(s.bodies).length||s.warps.length||s.regions.length)))parts.set('mask',a.mask);
    if(s.cut&&s.background==='photo')parts.set('background'+s.backgroundId,a.backgrounds[s.backgroundId]);
    const positions={};
    for(const id of s.patches){
      const {image,x,y,w,h}=a.patches[id];parts.set('patch'+id,image);positions[id]={x,y,w,h}
    }
    const bodies=Object.keys(s.bodies).length?a.bodies:null;
    for(const [i,b] of (bodies||[]).entries())if(b.mask)parts.set('body'+i,b.mask);
    return {parts,positions,bodies:bodies?.map(b=>b.points)||null,faces:Object.keys(s.faces).length?a.faces:null}
  }
  async function write(doc,data,record,inputs){
    const db=await open();
    const updates=new Map();
    for(const [name,value] of inputs)if(!doc.keys.has(name))updates.set(name,await encode(value));
    const tx=db.transaction(['drafts','assets'],'readwrite'),finish=done(tx);
    const store=tx.objectStore('assets');
    for(const k of doc.keys)if(!inputs.has(k))store.delete(key(doc.id,k));
    for(const [k,val] of updates)store.put(val,key(doc.id,k));
    tx.objectStore('drafts').put(record);
    await finish;doc.last=data;doc.keys=new Set(inputs.keys())
  }
  function flush(force=false){
    clearTimeout(timer);
    const doc=current;
    if(!img||!doc||(!force&&!enabled))return Promise.resolve(false);
    const json=snapshot();
    if(doc.pending===json)return queue;
    if(!doc.pending&&json===doc.last){status('草稿已保存');return Promise.resolve(true)}
    if(!force&&!dirty()&&!doc.keys.size&&doc.last==null&&!doc.pending){
      status('自动草稿已开启');return Promise.resolve(false)
    }
    const stateCopy=JSON.parse(json);
    let assets;
    try{assets=collect(stateCopy,analysis,doc)}catch(e){console.error(e);return Promise.resolve(false)}
    const {parts,positions,faces,bodies}=assets;
    const record={id:doc.id,time:Date.now(),title:$('name').textContent,fields:json,
      example:typeof doc.source==='string'?doc.source:null,positions,faces,bodies,keys:[...parts.keys()],
      width:img.width,height:img.height,faceIndex,bodyIndex};
    const ticket=++rev;doc.pending=json;
    status('正在保存草稿…');
    const work=async()=>{
      try{
        await write(doc,json,record,parts);
        if(doc===current&&ticket===rev)status('草稿已保存');
        return true
      }catch(err){
        console.warn('Draft write',err);
        if(doc===current){
          status('草稿未能保存');
          if(!notified){tell('无法写入本机草稿，请先导出照片。',5200);notified=true}
        }
        return false
      }finally{if(ticket===rev)doc.pending=null}
    };
    queue=queue.then(work,work);return queue
  }
  function changed(){
    if(!img||!enabled||!current)return;
    clearTimeout(timer);
    if(!current.pending&&current.last===snapshot()){status('草稿已保存');return}
    status('草稿有修改');
    timer=setTimeout(()=>flush(),500)
  }
  async function list(){
    const db=await open();
    return (await request(db.transaction('drafts').objectStore('drafts').getAll())).sort((a,b)=>b.time-a.time)
  }
  async function refresh(){
    $('autoDraft').checked=enabled;
    try{
      await queue;
      const count=await request((await open()).transaction('drafts').objectStore('drafts').count());
      $('draftList').textContent='本机草稿'+(count?' · '+count:'')
    }catch{$('draftList').textContent='草稿不可用'}
  }
  async function drop(id){
    await queue;const db=await open(),tx=db.transaction(['drafts','assets'],'readwrite');
    const finish=done(tx);
    tx.objectStore('assets').delete(range(id));tx.objectStore('drafts').delete(id);
    await finish;await refresh()
  }
  async function raster(blob){
    const u=URL.createObjectURL(blob);
    try{const photo=new Image();photo.src=u;await photo.decode();return photo}finally{URL.revokeObjectURL(u)}
  }
  async function restore(rec){
    if(img||busy)return;
    setBusy('正在恢复草稿…');
    try{
      const db=await open(),table=db.transaction('assets').objectStore('assets');
      const parts=new Map(await Promise.all(rec.keys.map(async n=>[n,await request(table.get(key(rec.id,n)))])));
      const s={...fresh(),...JSON.parse(rec.fields)},a=emptyAnalysis();
      const source=rec.example||parts.get('photo');
      const decoded=await decode(source);
      if(decoded.photo.width!==rec.width||decoded.photo.height!==rec.height)throw Error('照片尺寸不符');
      a.faces=rec.faces;a.bodies=rec.bodies?.map(points=>({points,mask:null}))||null;
      for(const [k,b] of parts){
        if(k==='photo')continue;
        const im=await raster(b);
        if(k==='mask'||k==='hair')a[k]=im;
        if(k.startsWith('body'))a.bodies[+k.slice(4)].mask=im;
        if(k.startsWith('patch')){const id=+k.slice(5);a.patches[id]={...rec.positions[id],image:im}}
        if(k.startsWith('background'))a.backgrounds[+k.slice(10)]=im
      }
      img=decoded.photo;analysis=a;analysis.original=decoded.original;state=s;photoId++;session=null;side='';
      faceIndex=a.faces?.[rec.faceIndex]?rec.faceIndex:0;bodyIndex=a.bodies?.[rec.bodyIndex]?rec.bodyIndex:0;
      savedState=JSON.stringify(fresh());states=[savedState];idx=record(states,0,snapshot());
      zoom=1;dx=dy=0;comparing=false;focusGuide=false;disableSplit();
      $('name').textContent=rec.title;$('home').hidden=true;$('editor').hidden=false;
      $('original').hidden=true;$('toast').hidden=true;
      start(source,rec.id,rec.keys);current.last=snapshot();
      selectTab('人像');draw();setBusy();
      if(state.selection.length)await openTool('消除笔');
      else if(!analysis.mask&&s.protect&&(s.regions.length||s.warps.length||Object.keys(s.faces).length))prepareProtection();
      status('草稿已恢复');tell('已恢复「'+rec.title+'」')
    }catch(e){console.error('Draft restore',e);tell('草稿未能恢复，已保留本机副本。')}
    finally{setBusy()}
  }
  async function manage(){
    const box=sheet('本机草稿');
    el(box,'note','p','自动草稿保存在这台设备，包含原图、编辑参数和必要的图像区域。不会上传。可逐份删除，关闭自动保存不会清除已有草稿。');
    try{
      const records=await list();
      if(!records.length)el(box,'note','p',enabled?'还没有草稿。编辑后稍等片刻，即可在这里继续。':'自动保存已关闭。编辑时可从更多菜单手动保存草稿。');
      for(const rec of records){
        const row=el(box,'draftRow');
        const b=btn(row,rec.title,()=>{$('sheet').close();restore(rec)},'draftOpen');
        el(b,'','small',new Date(rec.time).toLocaleString('zh-CN',{hour12:false})+' · '+rec.width+' × '+rec.height);
        btn(row,'删除',async()=>{
          $('sheet').close();
          if(await ask('删除这份草稿？','将删除本机的草稿副本，原始文件不受影响。','删除')){
            try{await drop(rec.id)}catch{tell('未能删除草稿')}
          }
          manage()
        },'delete')
      }
    }catch{el(box,'note','p','浏览器存储当前不可用，请检查剩余空间。')}
  }
  $('draftList').onclick=manage;
  $('autoDraft').onchange=e=>{
    enabled=e.target.checked;
    try{localStorage.setItem('prism.autosave',enabled?'on':'off')}catch{}
    tell(enabled?'已开启本机自动草稿':'自动草稿已关闭，已有草稿仍保留')
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&img&&!gesture)flush()});
  return {start,close,changed,flush,manage,refresh,list,restore,get enabled(){return enabled}}
})();
function afterEdit(){
  Projects.changed();
  // References not reachable from active or redo frames can be released.
  if(!analysis||!analysis.patches.length&&!analysis.backgrounds.length)return;
  const patches=new Set(),backgrounds=new Set();
  const roots=[...states,...(session?.frames||[]),...(session?.lockFrames||[]),session?.before,snapshot()];
  for(const data of roots){
    if(!data)continue;
    const entry=JSON.parse(data);
    if(entry.background==='photo')backgrounds.add(entry.backgroundId);
    for(const k of entry.patches)patches.add(k)
  }
  analysis.patches.forEach((p,i)=>{if(p&&!patches.has(i))analysis.patches[i]=null});
  analysis.backgrounds.forEach((b,i)=>{if(b&&!backgrounds.has(i))analysis.backgrounds[i]=null})
}
function historyLabel(encoded,prior){
  if(!prior)return '原图';
  const a=JSON.parse(prior),b=JSON.parse(encoded);
  const different=k=>JSON.stringify(a[k])!==JSON.stringify(b[k]);
  if(different('hsl'))return 'HSL 分色';
  if(different('curves'))return '色彩曲线';
  if(different('local'))return '局部调节';
  if(encoded===JSON.stringify(fresh()))return '恢复原图';
  const labels={patches:'智能消除',selection:'消除选区',marks:'局部画笔',warps:'局部塑形 / 保护',regions:'手动美体',bodies:'自动美体',faces:'人像精修',texts:'文字',cut:'抠图',trim:'抠图修边',hair:'发丝精抠',background:'换背景',backgroundId:'换背景',blurBG:'背景虚化',protect:'背景保护'};
  for(const [key,title] of Object.entries(labels))if(different(key))return title;
  if(['ratio','rot','flip','x','y','zoom'].some(different))return '构图';
  if(different('film')||different('amount'))return '滤镜 · '+b.film;
  const names=GROUPS.调节.调节.filter(([k])=>different(k));
  return names.length===1?names[0][1]+' '+b[names[0][0]]:'参数调整'
}
function historySheet(){
  const root=sheet(session?'本次工具历史':'编辑历史'),list=session?session.frames:states,pos=session?session.pos:idx;
  el(root,'note','p','点任一步骤返回当时的画面。继续编辑时会替换该步之后的记录。');
  for(let i=list.length-1;i>=0;i--){
    const label=i===0&&session?'进入工具时':historyLabel(list[i],list[i-1]);
    const b=btn(root,(i+1)+'　'+label,()=>{$('sheet').close();step(i-pos)},'historyLine'+(i===pos?' on':''));
    if(i===pos)el(b,'','small','当前')
  }
}
Projects.refresh();
