'use strict';
let transferCallback=null;
function transferResult(status){
  if(!transferCallback)return false;
  const callback=transferCallback;transferCallback=null;callback(status);return true
}
function streamFile(ext,base){
  const host=mobile||winBridge;
  const send=msg=>mobile?window.PrismNative.send(msg):winBridge.postMessage(msg);
  const local=[];
  let total=0,finished=false,promise;
  if(host){
    if(transferCallback)throw Error('请等待上次保存结束');
    promise=new Promise(resolve=>transferCallback=resolve);
    try{send('begin:'+ext)}catch(err){transferResult('error');throw err}
  }
  async function append(blob){
    if(finished)throw Error('文件已关闭');
    if(!(blob instanceof Blob))blob=new Blob([blob]);
    total+=blob.size;
    if(total>=2047*1024*1024)throw Error('文件超过 2 GB，请减少照片或降低尺寸');
    if(!host){local.push(blob);return}
    for(let i=0;i<blob.size;i+=393216){
      const encoded=await new Promise((resolve,reject)=>{
        const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;
        reader.readAsDataURL(blob.slice(i,i+393216))
      });
      if(!transferCallback)throw Error('无法写入临时文件，请检查剩余空间');
      send('data:'+encoded)
    }
  }
  function abort(){
    if(finished)return;
    finished=true;local.length=0;
    if(host){try{send('abort')}finally{transferResult('error')}}
  }
  async function finish(){
    if(!total||finished)throw Error('没有可保存的内容');
    finished=true;
    if(!host){
      if(window.qt&&window.sendPrismFile)return window.sendPrismFile(new Blob(local),ext,base);
      const a=document.createElement('a');a.download=base+'.'+ext;
      a.href=URL.createObjectURL(new Blob(local));a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);return 'ok'
    }
    if(transferCallback)try{send('finish')}catch{transferResult('error')}
    return promise
  }
  return {append,finish,abort}
}
async function transfer(blob,ext,base){
  const file=streamFile(ext,base);
  try{await file.append(blob);return await file.finish()}catch(e){file.abort();throw e}
}

async function exportRecipes(){
  setBusy('正在备份配方…');
  try{
    const json=JSON.stringify({application:'Prism',version:1,recipes:recipes()});
    const result=await transfer(new Blob([json],{type:'application/json'}),'json','Prism-配方');
    tell(result==='ok'?'配方已备份':result==='cancel'?'已取消备份':'备份失败')
  }finally{setBusy()}
}
function cleanRecipe(rec){
  if(!rec||typeof rec.title!=='string'||!rec.title.trim()||!rec.style)throw Error('无效配方');
  const parameters=(data,allowed)=>{
    const out={};
    for(const [key,,min=0] of allowed){
      const keys=SIDED.has(key)?[key,'L_'+key,'R_'+key]:[key];
      for(const k of keys)if(Number.isFinite(data?.[k]))out[k]=limit(data[k],min,100)
    }
    return out
  };
  const style=parameters(rec.style,[...controls(GROUPS.调节),['amount']]);
  Object.assign(style,sanitizeColor(rec.style));
  style.amount??=100;style.film=Object.hasOwn(films,rec.style.film)?rec.style.film:'原图';
  const face=parameters(rec.face,[['freeExpression'],...Object.keys(GROUPS).filter(isFaceTool).flatMap(k=>controls(GROUPS[k]))]);
  const body=parameters(rec.body,controls(GROUPS.自动美体));
  return {title:rec.title.trim().slice(0,25),style,face,body}
}
$('recipeFile').onchange=async e=>{
  const file=e.target.files[0];e.target.value='';if(!file)return;
  try{
    if(file.size>8*1024*1024)throw Error('配方文件过大');
    const data=JSON.parse(await file.text());
    if(data.application!=='Prism'||data.version!==1||!Array.isArray(data.recipes)||data.recipes.length>5000)throw Error('配方格式无效');
    const list=recipes(),seen=new Set(list.map(r=>JSON.stringify(cleanRecipe(r)))),add=[];
    for(const rec of data.recipes){
      const entry=cleanRecipe(rec),key=JSON.stringify(entry);
      if(!seen.has(key)){add.push(entry);seen.add(key)}
    }
    if(!add.length)return tell('没有新配方');
    if(await ask('导入 '+add.length+' 个配方？','同名但设置不同的配方会分别保留。','导入')&&saveRecipes([...add,...list]))tell('已导入 '+add.length+' 个配方')
  }catch{tell('无法导入，请使用棱光备份的 JSON 配方文件')}
};

