'use strict';
/* Load small, local models only for an explicit request for smart editing.
   Save the compact semantic grid with the edit so it survives undo and drafts. */
const LumaAuto=(()=>{
 const groups=[[2],[4,9,17,29,66,72],[21,26,60,104,109,113,128],[16,34,68],[1,25,48,61,79,84],[6,11,13,46,52,54,91,94,140]];
 const labels=['天空层次','植被鲜活','水面清透','山体细节','建筑质感','地面提亮'];
 const looks={
  自然通透:[{contrast:4,vibrance:9,structure:10,high:-7},[28,15,21,22,28,13]],
  晴空湖蓝:[{temp:-10,high:-14,shadow:11,contrast:9,vibrance:12,structure:18},[56,18,65,38,24,14]],
  金色日落:[{temp:28,tint:7,high:-9,light:5,vibrance:8},[28,9,10,23,14,24]],
  山野胶片:[{temp:10,fade:24,high:-15,sat:-14,contrast:20,structure:12},[22,28,12,37,18,6]],
  森系清晨:[{temp:-5,tint:-6,shadow:19,light:4,high:-13,vibrance:11},[16,63,22,20,8,28]],
  城市夜景:[{temp:-14,tint:4,contrast:12,shadow:14,high:-35,structure:19},[14,0,20,4,64,14]],
  雪峰清光:[{temp:-7,high:-31,contrast:12,sat:-8,shadow:9,sharp:13},[43,10,17,57,18,10]],
  雾中留白:[{contrast:-18,sat:-18,fade:21,high:-16,light:8},[8,6,5,11,8,14]]
 };
 const portraits={
  智能自然:[{vibrance:5,high:-7},{beauty:29,smooth:12,even:21,blemish:35,texture:15,bright:11,shadowEye:18,sculpt:11}],
  轻柔保真:[{high:-5,sat:-3},{beauty:13,smooth:7,even:9,texture:21,blemish:18,shadowEye:12}],
  精致人像:[{vibrance:6,tint:3,high:-11},{beauty:43,smooth:24,even:27,texture:14,blemish:60,bright:18,teeth:19,shadowEye:23,sculpt:24,lipTone:14}],
  明亮通透:[{light:10,temp:-5,high:-16,shadow:14},{beauty:28,smooth:11,texture:12,even:16,bright:13,white:15,shadowEye:14}]
 };
 const objectLooks={'自然原色':[{contrast:2,vibrance:6}], '清新明亮':[{light:6,shadow:13,temp:-7,high:-8}], '静物鲜活':[{vibrance:26,contrast:7,structure:18}], '温暖柔光':[{temp:14,tint:3,fade:13,light:7}]};
 const faceKeys=new Set(Object.values(portraits).flatMap(a=>Object.keys(a[1])));
 const all={...looks,...portraits,...objectLooks};
 const lut=new Uint8Array(150);
 groups.forEach((items,i)=>items.forEach(n=>lut[n]=i+1));
 let hero=0;
 $('heroNext').onclick=()=>{
    hero=1-hero;
    one('.banner>img').src=hero?'portrait.png':'lake.png';
    one('.banner>img').alt=hero?'人像':'雪山湖畔';
    one('#heroNext img').src=hero?'lake.png':'portrait.png';
    $('heroNext').setAttribute('aria-label',hero?'切换到风景样片':'切换到人像样片');
    one('.banner-text>span').textContent=hero?'人像样片　02 / 02':'风景样片　01 / 02';
    one('.banner h1').textContent=hero?'春日人像':'雪山湖畔';
    $('example').firstChild.textContent=hero?'试试一键人像 ':'试试一键风景 ';
    $('example').onclick=()=>loadPhoto(hero?'portrait.png':'lake.png',hero?'推荐':'风景');
 };
 function meter(photo){
    const c=makeCanvas();c.width=128;c.height=128;
    const b=c.getContext('2d',{willReadFrequently:true});
    b.drawImage(photo,0,0,128,128);
    const d=b.getImageData(0,0,128,128).data;
    let y=0,hi=0,lo=0,p=0,warm=0;
    for(let i=0;i<d.length;i+=4){
      if(d[i+3]<128)continue;
      const L=d[i]*.213+d[i+1]*.715+d[i+2]*.072;
      p++;y+=L;hi+=L>239;lo+=L<32;warm+=d[i]-d[i+2]>38;
    }
    p=Math.max(p,1);y/=p;
    return {light:Math.round(limit((122-y)*.18,-13,14)),high:-Math.round(limit(hi/p*152,0,22)),shadow:Math.round(limit(lo/p*52,0,23)),warm:warm/p,y};
 }
 async function segment(){
    if(analysis.grid)return analysis.grid;
    const ort=await getORT();
    const canvas=makeCanvas();canvas.width=512;canvas.height=512;
    const c=canvas.getContext('2d',{willReadFrequently:true});
    c.drawImage(img,0,0,512,512);
    const pixels=c.getImageData(0,0,512,512).data;
    const len=512*512,arr=new Float32Array(len*3);
    for(let i=0;i<len;i++){
      arr[i]=(pixels[i*4]/255-.485)/.229;
      arr[i+len]=(pixels[i*4+1]/255-.456)/.224;
      arr[i+2*len]=(pixels[i*4+2]/255-.406)/.225;
    }
    canvas.width=1;
    const response=await fetch('scenery.onnx');
    if(!response.ok)throw Error('找不到风景模型');
    const bytes=new Uint8Array(await response.arrayBuffer());
    const task=await ort.InferenceSession.create(bytes,{executionProviders:['wasm'],enableCpuMemArena:false});
    let output,x;
    try{
      x=new ort.Tensor('float32',arr,[1,3,512,512]);
      output=(await task.run({[task.inputNames[0]]:x}))[task.outputNames[0]];
      const data=output.data,m=new Uint8Array(4096),counts=new Uint16Array(7);
      if(data.length!==4096*150)throw Error('模型结果无效');
      for(let i=0;i<4096;i++){
        let best=-Infinity,k=0;
        for(let j=0;j<150;j++){
          const value=data[j*4096+i];
          if(value>best){best=value;k=j}
        }
        m[i]=lut[k];counts[m[i]]++;
      }
      analysis.grid={map:btoa(String.fromCharCode(...m)),counts:[...counts].slice(1)};
      return analysis.grid;
    }finally{output?.dispose?.();x?.dispose?.();await task.release()}
 }
 function targets(tab){
    if(tab==='风景')return Object.keys(looks);
    if(analysis.kind==='景物'){
      const count=analysis.grid?.counts||[];
      const special=analysis.light.y<69?'城市夜景':count[2]>280?'晴空湖蓝':count[1]>680?'森系清晨':count[3]>380?'雪峰清光':'晴空湖蓝';
      return ['自然通透',special,'金色日落','山野胶片'];
    }
    return Object.keys(analysis.kind==='人像'?portraits:objectLooks);
 }
 function best(names){
    const l=analysis.light;
    let key=names[0];
    if(analysis.kind==='人像'&&l.y<89)key='明亮通透';
    if(names.includes('城市夜景')&&l.y<69)key='城市夜景';
    if(names.includes('金色日落')&&l.warm>.38)key='金色日落';
    try{
      const preferred=localStorage.getItem('luma.preference.'+analysis.kind);
      if(names.includes(preferred))key=preferred;
    }catch{}
    return key;
 }
 function applyTo(base,name){
    const s={...base,faces:{...base.faces},lumaName:name,terrain:null,film:'原图',amount:100};
    const [grade,special]=all[name],stat=analysis.light;
    for(const k of adjustKeys)s[k]=limit((['light','shadow','high'].includes(k)?stat[k]:0)+(grade[k]||0),-100,100);
    if(portraits[name]){
       (analysis.faces||[]).forEach((p,i)=>{
         const previous={...s.faces[i]};
         for(const k of faceKeys)delete previous[k];
         s.faces[i]={...previous,...special,white:limit((special.white||0)+Math.max(0,stat.light*.57),0,24)};
       });
    }
    if(looks[name]&&analysis.grid?.map)s.terrain={map:analysis.grid.map,values:[...special]};
    return s;
 }
 function choose(name){
   if(busy||session||!img)return;
   state=applyTo(state,name);commit();controlsPanel();draw();
 }
 async function start(section,apply=false){
    if(!img||busy||session||loading)return;
    const before=snapshot();
    setBusy('读取光线与明暗…');
    try{
      await delay(30);
      analysis.light??=meter(img);
      if(section==='推荐'&&!analysis.kind){
        progress('在手机上定位人脸…');
        try{await getAnalysis('face')}catch{analysis.faceError=true}
        if(analysis.faces?.length)analysis.kind='人像';
      }
      if(section==='风景'||!analysis.kind){
        progress('在手机上识别天空、植被和水面…');
        try{
          await PortraitVision.release();
          const grid=await segment();
          const coverage=grid.counts.slice(0,5).reduce((x,y)=>x+y,0);
          if(!analysis.kind)analysis.kind=coverage>910?'景物':'静物';
        }catch(e){console.warn('local scenery',e);analysis.grid={map:null,counts:[]};analysis.kind??='静物'}
      }
      tab=section;
      if(apply){
        state=applyTo(state,best(targets(section)));
        commit();
      }
      controlsPanel();draw();
      if(analysis.grid&&!analysis.grid.map)tell('风景分区不可用，保留全图调色和手动工具',5000);
      else if(analysis.faceError)tell('面部模型未能加载，已保留基础调色',4600);
      else if(apply)tell('手机已完成 · '+state.lumaName);
    }catch(e){
      state=JSON.parse(before);tab='调节';controlsPanel();draw();
      tell('无法完成智能分析，请试试手动调色',4500);console.error(e);
    }finally{setBusy();historyState()}
 }
 function panelUI(section){
    const ready=section==='风景'?analysis.grid:analysis.kind;
    if(!ready||!analysis.light){
      const box=el(panel,'autoGo');
      btn(box,section==='风景'?'一键风景':'一键智修',()=>start(section,true),'primary','自动美颜');
      btn(box,'只看方案',()=>start(section,false),'pill');
      return;
    }
    const names=targets(section),row=strip(panel,'autoTiles'),winner=best(names);
    for(const name of names){
      const item=btn(row,name,()=>choose(name),state.lumaName===name?'choiceOn':'');
      const pic=makeCanvas();
      const sample=applyTo(fresh(),name);
      render(pic,img,sample,172,false,{faces:analysis.faces});
      item.prepend(pic);
      if(name===winner)el(item,'','sup','推荐');
    }
 }
 function polish(){
    if(!analysis.faces?.length||busy||session)return;
    const prior=snapshot();
    analysis.faces.forEach((p,i)=>{
      const w=Pt.dist(p[234],p[454]);
      const strength=w<87 ? .62 : w<140 ? .82 : 1;
      const old=state.faces[i]||{};
      const local={beauty:37,smooth:16,even:36,texture:14,bright:14,white:13,blemish:74,shadowEye:49,nasolabial:46,sculpt:18,matte:22,silk:16,redness:24,underTone:15};
      const canvas=makeCanvas();canvas.width=canvas.height=64;
      const c=canvas.getContext('2d',{willReadFrequently:true});
      c.drawImage(img,p[1].x-w*.34,p[1].y-w*.35,w*.68,w*.68,0,0,64,64);
      const level=meter(canvas);
      local.white=limit(14+level.light*.78,3,28);
      local.natural=limit(4+level.shadow*.66+level.light*.8,0,30);
      local.matte=limit(18-level.high*.9,14,43);
      state.faces[i]={...old,...Object.fromEntries(Object.entries(local).map(([k,n])=>[k,Math.round(n*strength)]))};
      canvas.width=1;
    });
    if(prior===snapshot())return tell('已应用当前方案，按住对比查看原片');
    commit();controlsPanel();draw();tell('已精修人像 · 保留全局色彩和脸型');
 }
 function context(bar,section){
    if(!analysis.light)return;
    if(section==='风景'&&analysis.grid?.map){
      btn(bar,'分区微调',()=>sliders(),'pill','调节');
      el(bar,'autoNote','span',labels.filter((_,i)=>analysis.grid.counts[i]>15).map(s=>s.slice(0,2)).join(' · ')||'未识别到风景区域');
    }else if(analysis.kind&&section==='推荐'){
      if(analysis.faces?.length)btn(bar,'人像细修',polish,'pill on');
      else el(bar,'autoNote','span',analysis.kind);
      if(state.lumaName&&targets(section).includes(state.lumaName))btn(bar,'记住风格',()=>{
         try{localStorage.setItem('luma.preference.'+analysis.kind,state.lumaName);controlsPanel();tell('已记住「'+state.lumaName+'」')}
         catch{tell('本机偏好未保存')}
      },'pill');
      btn(bar,'清除偏好',()=>{
        try{localStorage.removeItem('luma.preference.'+analysis.kind);controlsPanel();tell('已清除这类照片的偏好')}catch{}
      },'pill');
    }
 }
 function sliders(){
    const host=sheet('风景分区');
    const data=analysis.grid;
    const values=state.terrain?[...state.terrain.values]:[0,0,0,0,0,0];
    const previous=snapshot();
    el(host,'note','p','仅调整识别到的区域。向左减弱或反向调整，向右增强。');
    labels.forEach((title,i)=>{
      if(data.counts[i]<16)return;
      const row=el(host,'terrainRow','label');
      el(row,'','span',title);
      const slider=el(row,'','input');slider.type='range';slider.min=-100;slider.max=100;slider.value=values[i];
      const output=el(row,'','output',String(values[i]));
      slider.oninput=()=>{values[i]=+slider.value;output.value=slider.value;state.terrain={map:data.map,values};schedule()};
    });
    if(!one('input',host))el(host,'note','p','没有检测到足够的区域，可使用调节里的局部调节。');
    btn(host,'确认调整',()=>$('sheet').close('ok'),'pcPrimary');
    $('sheet').addEventListener('close',()=>{
       if($('sheet').returnValue==='ok')commit();else state=JSON.parse(previous);
       draw();controlsPanel();
    },{once:true});
    $('sheet').returnValue='cancel';
 }
 // Paint a two-dimensional adjustment field in source coordinates. Reuse the
 // editor matrix so the masks follow rotations, crops and full-resolution bands.
 function regions(c,m,terrain,photo){
    const values=terrain.values,grid=atob(terrain.map);
    if(!values.some(n=>n)||grid.length!==4096)return;
    const palette=[[0,0,0],[-26,33,10],[15,34,0],[6,31,17],[3,12,-2],[5,9,0],[30,6,-3]];
    const small=makeCanvas();small.width=small.height=64;
    const ctx=small.getContext('2d'),colors=ctx.createImageData(64,64);
    for(let i=0;i<grid.length;i++){
      const k=grid.charCodeAt(i),s=k?(values[k-1]||0)*.01:0;
      for(let j=0;j<3;j++)colors.data[i*4+j]=128+palette[k][j]*s;
      colors.data[4*i+3]=255;
    }
    ctx.putImageData(colors,0,0);
    const W=c.canvas.width,H=c.canvas.height,rows=Math.max(1,Math.floor(260000/W)),tile=makeCanvas();
    tile.width=W;tile.height=Math.min(rows,H);
    const mask=tile.getContext('2d',{willReadFrequently:true});
    for(let y=0;y<H;y+=rows){
      const h=Math.min(rows,H-y);
      mask.resetTransform();mask.fillStyle='#808080';mask.fillRect(0,0,W,h);
      mask.setTransform(new DOMMatrix().translate(0,-y).multiply(m));
      mask.imageSmoothingEnabled=true;mask.drawImage(small,0,0,photo.width,photo.height);
      const tint=mask.getImageData(0,0,W,h).data,block=c.getImageData(0,y,W,h),v=block.data;
      for(let j=0;j<v.length;j+=4){
        const d=tint[j]-128,s=(tint[j+1]-128)*.01,b=tint[j+2]-128;
        if(!(d||s||b))continue;
        const l=v[j]*.213+v[j+1]*.715+v[j+2]*.072;
        const light=d*4*l/255*(1-l/255);
        v[j]+=light+(v[j]-l)*s-b*.6;v[j+1]+=light+(v[j+1]-l)*s+b*.25;v[j+2]+=light+(v[j+2]-l)*s+b;
      }
      c.putImageData(block,0,y);
    }
    tile.width=small.width=1;
 }
 return {panel:panelUI,context,start,regions};
})();
