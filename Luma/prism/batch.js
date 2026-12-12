'use strict';
const favoriteKey='prism.shortcuts.1';
const favoriteOptions=Array.from(new Set([...shortcuts,...Object.keys(GROUPS),'一键美颜','换背景']));
function rememberTools(){
  try{
    const prefs=JSON.parse(localStorage.getItem(favoriteKey));
    return Array.isArray(prefs)&&prefs.length===8&&new Set(prefs).size===8&&prefs.every(n=>favoriteOptions.includes(n))?prefs:shortcuts.slice()
  }catch{return shortcuts.slice()}
}
showFavorites(rememberTools());
$('favorites').onclick=()=>{
  const root=sheet('常用工具排序');
  el(root,'note','p','按从左到右的顺序设置首页的 8 个快捷工具。选择已有工具时会交换位置。');
  let chosen=rememberTools();
  const rows=el(root,'favRows');
  function paint(){
    rows.replaceChildren();
    chosen.forEach((name,i)=>{
      const row=el(rows,'favRow');
      el(row,'','span',String(i+1));
      const select=el(row,'','select');select.setAttribute('aria-label','快捷工具 '+(i+1));
      for(const n of favoriteOptions)select.add(new Option(n,n));
      select.value=name;
      select.onchange=()=>{
        const j=chosen.indexOf(select.value);
        if(j!==-1)chosen[j]=name;
        chosen[i]=select.value;paint()
      };
      btn(row,'上移',()=>{[chosen[i-1],chosen[i]]=[chosen[i],chosen[i-1]];paint()},'iconOnly rise','back').disabled=i===0;
      btn(row,'下移',()=>{[chosen[i+1],chosen[i]]=[chosen[i],chosen[i+1]];paint()},'iconOnly down','back').disabled=i===7
    })
  }
  paint();const actions=el(root,'row');
  btn(actions,'恢复默认',()=>{chosen=shortcuts.slice();paint()});
  btn(actions,'完成',()=>{
    try{localStorage.setItem(favoriteKey,JSON.stringify(chosen))}catch{tell('存储不可用，排序仅本次有效')}
    showFavorites(chosen);$('sheet').close()
  },'primary')
};
function batchSelect(root,name,choices){
  const label=el(root,'exportSelect','label',name),input=el(label,'','select');
  for(const [k,title] of choices)input.add(new Option(title,k));
  input.setAttribute('aria-label',name);return input
}
function batchSheet(){
  const view=sheet('批量修图');
  let files=[],stop=false,working=false;
  const label=el(view,'note','p','逐张识别并应用配方，结果打包为 ZIP。不会覆盖原图。局部笔迹、裁剪、文字和抠图不跨照片套用。');
  const choose=btn(view,'选择多张照片',()=>$('batchFiles').click(),'primary','batch');
  const count=el(view,'batchCount','p','尚未选择照片');
  $('batchFiles').onchange=e=>{
    files=Array.from(e.target.files||[]);e.target.value='';
    count.textContent=files.length?'已选 '+files.length+' 张 · '+files.slice(0,2).map(f=>f.name).join('、')+(files.length>2?' 等':''):'尚未选择照片';
    submit.disabled=!files.length
  };
  const sources=[
    {title:'自然人像',face:{beauty:40,silk:18,shadowEye:12},body:{},style:{film:'原图',amount:100}},
    {title:'通透日常',face:{},body:{},style:{film:'白茶',amount:46,shadow:9,lux:8}},
    {title:'仅转换尺寸与格式',face:{},body:{},style:{film:'原图',amount:100}},
    ...recipes()
  ];
  if(img)sources.unshift({title:'当前照片的参数',face:state.faces[faceIndex]||{},body:state.bodies[bodyIndex]||{},style:state});
  const recipe=batchSelect(view,'配方',sources.map((v,i)=>[String(i),v.title]));
  const people=batchSelect(view,'应用人像',['最大人物','全部人物','仅调色'].map(k=>[k,k]));
  const size=batchSelect(view,'尺寸',[['original','原片尺寸'],['working','编辑尺寸'],['long2048','长边 2048'],['long1080','长边 1080']]);
  const format=batchSelect(view,'格式',[['jpg','JPG · 94%'],['png','PNG'],['webp','WebP · 94%']]);
  const note=el(view,'note','p','超大原片会使用分区 PNG。每张照片对应处理说明会写入 ZIP。批量版不保留 EXIF。');
  const bar=el(view,'batchProgress','progress');bar.hidden=true;
  const row=el(view,'row');
  const cancel=btn(row,'取消',()=>{if(working){stop=true;cancel.textContent='等待停止…'}else $('sheet').close()});
  const submit=btn(row,'导出 ZIP',start,'primary');submit.disabled=true;
  const dialog=$('sheet');
  async function start(){
    if(!files.length||working)return;
    submit.disabled=true;
    if(img&&Projects.enabled&&dirty())await Projects.flush();
    if(!dialog.open||!view.contains(submit))return;
    const rec=cleanRecipe(sources[+recipe.value]);
    const options={ext:format.value,quality:.94,size:size.value};
    const headers=['棱光批量修图','配方　'+rec.title,'应用范围　'+people.value,''];
    stop=false;working=true;busy=true;
    const close=one('[data-dismiss]',dialog);
    const disable=[choose,recipe,people,size,format,submit,close];
    disable.forEach(b=>b.disabled=true);
    cancel.textContent='停止并放弃';bar.max=files.length;bar.value=0;bar.hidden=false;
    let sink,total=0,failed=0;
    const check=()=>{if(stop)throw Error('已停止计算，未导出 ZIP')};
    const cancelEvent=e=>{if(working)e.preventDefault()};
    dialog.addEventListener('cancel',cancelEvent);
    try{
      sink=streamFile('zip','Prism-批量-'+Date.now());
      const zip=Codecs.zip(sink);
      for(let i=0;i<files.length;i++){
        check();const file=files[i],prefix=(i+1)+' / '+files.length+'　';
        const report=s=>{label.textContent=prefix+s};report('正在读取照片…');
        count.textContent=file.name;await delay(10);
        let output;
        try{
          const result=await processBatchPhoto(file,rec,options,people.value,report,check);
          output=result.output;
          const base=file.name.replace(/\.[^.]+$/,'').replace(/[^\p{L}\p{N}_-]/gu,'_').slice(0,85)||'photo';
          const name=String(i+1).padStart(3,'0')+'-'+base+'.'+output.ext;
          headers.push(name+'　'+output.width+' × '+output.height+'　'+(result.notes.join('，')||'处理完成'));
          output.name=name
        }catch(e){
          check();failed++;headers.push((i+1)+'　'+file.name+'　跳过　'+e.message)
        }
        check();
        if(output){await zip.add(output.name,output.blob);total++}
        bar.value=i+1;note.textContent='已生成 '+total+' 张，跳过 '+failed+' 张';
        await delay(25)
      }
      check();
      if(!total)throw Error('没有可导出的照片，请检查格式或改用较小尺寸');
      await zip.add('处理说明.txt',new Blob(['\ufeff'+headers.join('\r\n')],{type:'text/plain'}));
      check();cancel.disabled=true;label.textContent='请选择 ZIP 保存位置';
      const status=await zip.close();
      if(status!=='ok')throw Error(status==='cancel'?'已取消另存':'保存失败，请检查本机可用空间');
      label.textContent='已保存 ZIP，共 '+total+' 张';count.textContent=failed?'跳过 '+failed+' 张，详见压缩包中的处理说明。':'所有照片均处理成功。';
      files=[]
    }catch(e){
      sink?.abort();label.textContent=e.message||'批量处理失败';
      if(stop)note.textContent='可以重新选择文件或更改配方。'
    }finally{
      working=false;busy=false;bar.hidden=true;cancel.disabled=false;cancel.textContent='完成';
      disable.forEach(b=>b.disabled=false);submit.disabled=!files.length;
      dialog.removeEventListener('cancel',cancelEvent);historyState()
    }
  }
}
async function processBatchPhoto(file,rec,options,mode,report,check){
  const {photo,original}=await decode(file),a=emptyAnalysis(),s=fresh(),notes=[];a.original=original;
  Object.assign(s,rec.style);check();
  if(mode!=='仅调色'){
    function apply(list,key,score,field){
      if(!list.length){notes.push('未识别到'+key);return}
      const largest=list.reduce((id,p,i)=>score(p)>score(list[id])?i:id,0);
      for(let i=0;i<list.length;i++)if(mode==='全部人物'||i===largest)s[field][i]={...rec[field==='faces'?'face':'body']};
      notes.push('已处理 '+Object.keys(s[field]).length+' 个'+key)
    }
    if(hasValues(rec.face)){
      report('正在识别人脸…');
      a.faces=await PortraitVision.get('face',photo);check();
      apply(a.faces,'人脸',p=>Pt.dist(p[234],p[454]),'faces')
    }
    if(hasValues(rec.body)){
      report('正在识别身体…');
      a.bodies=await PortraitVision.get('body',photo);check();
      apply(a.bodies,'身体',b=>Pt.dist(b.points[11],b.points[23]),'bodies')
    }
    if(Object.keys(s.faces).length||Object.keys(s.bodies).length){
      report('正在定位轮廓…');
      try{a.mask=await PortraitVision.get('cut',photo)}catch{notes.push('轮廓不可用')}
    }
  }
  check();report('正在生成照片…');
  const output=await Output.encode(photo,s,a,options,m=>{check();report(m)});
  if(output.ext!==options.ext)notes.push('按原片尺寸导出为 PNG');
  return {output,notes}
}
$('batch').onclick=batchSheet;
