'use strict';
for(const b of document.querySelectorAll('[data-dismiss]'))b.onclick=()=>b.closest('dialog').close('cancel');
for(const d of document.querySelectorAll('dialog')){
  d.addEventListener('click',e=>{
    const rect=d.getBoundingClientRect();
    if(!busy&&e.target===d&&(e.clientY<rect.top||e.clientY>rect.bottom||e.clientX<rect.left||e.clientX>rect.right))d.close('cancel')
  })
}
const recipeKey='prism.recipes.1';
function recipes(){
  try{const saved=JSON.parse(localStorage.getItem(recipeKey)||'[]');return Array.isArray(saved)?saved:[]}catch{return []}
}
function saveRecipes(list){
  try{localStorage.setItem(recipeKey,JSON.stringify(list));return true}
  catch{tell('本机暂时无法保存配方');return false}
}
async function saveRecipe(){
  if(!img)return;
  const title=await enter('保存配方','我的配方 '+(recipes().length+1),25);if(!title)return;
  const recipe={title,face:state.faces[faceIndex]||{},body:state.bodies[bodyIndex]||{},style:{}};
  for(const key of [...adjustKeys,...LightBalance.keys,'amount','film'])recipe.style[key]=state[key];
  Object.assign(recipe.style,sanitizeColor(state));
  if(saveRecipes([recipe,...recipes()]))tell('配方已保存至本机')
}
async function applyRecipe(recipe){
  const rewind=snapshot(),messages=[];
  if(!recipe||busy)return;
  setBusy('正在应用配方…');
  try{
    if(state.protect&&(hasValues(recipe.face)||hasValues(recipe.body)))await prepareProtection();
    if(hasValues(recipe.face)){
      const list=await getAnalysis('face');
      if(list.length)state.faces[faceIndex]={...recipe.face};else messages.push('未识别到人脸')
    }
    if(hasValues(recipe.body)){
      const list=await getAnalysis('body');
      if(list.length)state.bodies[bodyIndex]={...recipe.body};else messages.push('未识别到身体')
    }
    for(const key of [...adjustKeys,...LightBalance.keys,'amount'])state[key]=limit(+recipe.style[key]||0,-100,100);
    state.film=Object.hasOwn(films,recipe.style.film)?recipe.style.film:'原图';
    Object.assign(state,sanitizeColor(recipe.style));
    commit();controlsPanel();draw();
    tell(messages.length?messages.join('，')+'，已跳过对应项目':'已应用「'+recipe.title+'」')
  }catch(e){state=JSON.parse(rewind);tell('应用失败，已恢复修改前的效果')}
  finally{setBusy();historyState()}
}
function recipesSheet(){
  const contents=sheet('我的配方');
  el(contents,'note','p','配方只记录当前人物的美颜、五官、美体、调色和滤镜参数，不保存照片或人脸位置。');
  if(img)btn(contents,'保存当前配方',()=>{$('sheet').close();saveRecipe()},'primary','plus');
  const list=recipes();
  const ops=el(contents,'row backupTools');
  btn(ops,'导入配方',()=>{$('sheet').close();$('recipeFile').click()});
  btn(ops,'备份全部',()=>{$('sheet').close();exportRecipes()}).disabled=!list.length;
  if(!list.length)el(contents,'note','p','编辑照片后，点右上角「•••」即可保存配方。');
  for(const [i,rec] of list.entries()){
    const row=el(contents,'recipeLine');
    btn(row,rec.title,()=>{$('sheet').close();if(img)applyRecipe(rec);else pick(rec)},'recipeTitle','recipe');
    btn(row,'删除',async()=>{
      $('sheet').close();if(await ask('删除配方？','将从本机删除「'+rec.title+'」。','删除')){list.splice(i,1);saveRecipes(list)}
      recipesSheet()
    },'delete')
  }
}
$('recipes').onclick=recipesSheet;
function help(){
  const contents=sheet('修图小贴士');
  for(const [name,text] of [
    ['光比修复','窗口外太亮、室内太暗？点「光比 → 自动平衡」。只想救一边时选「只压高光」或「只提暗部」。红蓝预警只显示在预览中。已完全变成纯白或纯黑的纹理无法恢复。'],
    ['智能推荐','首页选一键智修，会在手机上分析人脸或风景。进入编辑器后可点推荐或风景，点缩略图试效果，按住对比查看原片。'],
    ['电脑精修','电脑打开拾光按 F6 开启连接。本机扫描电脑上的配对码，再点编辑页顶部的电脑图标。只有点确认发送时才传当前画面，配对信息请勿分享。'],
    ['人像','先点「导入图片」。人像工具横向滑动还有更多选项。合照可轻点人脸或圆形缩略图切换人物。'],
    ['面部重塑','选择脸型、眼睛、鼻子、嘴巴或眉毛。左右按画面方向区分。点滑杆上方的数字可归零。'],
    ['瘦脸瘦身','轻推轮廓，或用保护画笔涂过门框、栏杆等直线。双指缩放和移动，单指涂抹。'],
    ['自动美体','用肩部和腰胯可见的照片。自动识别不准确时，可改用「手动美体」拖动范围。'],
    ['保存和撤销','点 ✓ 确认，点 × 取消这一组修改。按住对比看原片。右上角保存图片，退出前请先保存。'],
    ['本机草稿','开启时，保存的是照片、参数和图层副本。草稿在首页管理，导出图片后仍会保留。处理敏感照片时可提前关闭。'],
    ['调色','在调节中选择曲线、HSL 或局部调节。曲线可添加控制点，HSL 分别修改八个色组。局部调节的蒙版只在编辑时显示。'],
    ['批量修图','多选照片逐张套用参数，导出为 ZIP。批量不包含局部笔迹、裁剪、消除和抠图。'],
    ['电脑快捷键','Ctrl+O 导入图片，Ctrl+S 保存，Ctrl+Z 撤销，Ctrl+Y 重做。滚轮缩放，空格对比，Esc 返回。']
  ]){
    if(mobile&&name==='电脑快捷键')continue;
    el(contents,'','h3',name);el(contents,'note','p',text)
  }
}
$('help').onclick=help;
$('more').onclick=()=>{
  if(busy||loading)return;
  const host=sheet('更多');
  const {cw,ch}=crop(img,state);
  el(host,'note','p',$('name').textContent+' · '+cw+' × '+ch+' 像素');
  el(host,'note','p',$('draftStatus').textContent);
  for(const [title,run,icon] of [
    ['预览加速 · '+(GradeGPU.mode==='auto'?'自动':'关闭')+'（'+GradeGPU.status+'）',()=>GradeGPU.toggle(),'调节'],
    ['批量套用',async()=>{if(await finishCurrent())batchSheet()},'batch'],
    ['保存本机草稿',async()=>{if(await Projects.flush(true))tell('草稿已保存至本机')},'save'],
    ['历史记录',historySheet,'undo'],
    ['保存配方',saveRecipe,'recipe'],['我的配方',async()=>{if(await finishCurrent())recipesSheet()},'recipe'],
    ['适应窗口',fit,'构图'],['重置全部',async()=>{
      if(await ask('重置全部修改？','恢复到打开时的照片，仍可以撤销。','重置')){
        resetAll()
      }
    },'reset'],['使用帮助',help,'help']
  ])btn(host,title,()=>{$('sheet').close();run()},'actionRow',icon)
};
$('export').onclick=async()=>{
  if(!img||busy||loading||modal())return;
  if(session&&!await finishCurrent())return;
  Output.open()
};
const quality=one('#quality input');
quality.oninput=()=>one('#quality output').textContent=quality.value+'%';
for(const b of $('formats').children)b.onclick=()=>Output.change(b.textContent.toLowerCase());
function saved(status){
  if(transferResult(status))return;
  setBusy();historyState();
  if(status==='ok'){savedState=snapshot();tell('图片已保存')}
  else tell(status==='cancel'?'已取消保存':'保存失败，请检查可用空间和保存位置')
}
window.saved=saved;
if(winBridge)winBridge.addEventListener('message',e=>saved(e.data));
$('saveNow').onclick=async()=>{
  if(busy)return;
  const options={ext:one('#formats .on').textContent.toLowerCase(),quality:+quality.value/100,size:$('exportSize').value,metadata:$('keepExif').checked};
  $('save').close();setBusy('正在生成照片…');await delay(45);
  try{
    if(state.protect&&analysis.tasks.cut)await analysis.tasks.cut.catch(()=>null);
    if(Projects.enabled&&dirty())await Projects.flush();
    const {blob,ext}=await Output.encode(img,state,analysis,options,progress);
    progress('请选择保存位置');
    saved(await transfer(blob,ext,'拾光-'+Date.now()))
  }catch(err){
    console.error(err);setBusy();
    tell(/^([一-龥])/.test(err.message)?err.message:'生成照片失败，请改用较小尺寸或撤销上一步。',5200)
  }
};
document.onkeydown=e=>{
  if(modal()||busy)return;
  const key=e.key.toLowerCase();
  if(key==='escape'&&img){e.preventDefault();leave();return}
  if(loading)return;
  if(e.ctrlKey&&['o','s','z','y'].includes(key)){
    e.preventDefault();
    if(key==='o')pick();else if(key==='s')$('export').click();else step(key==='y'||e.shiftKey?1:-1)
  }else if(e.code==='Space'&&img){e.preventDefault();compare(true)}
  else if(key==='enter'&&session&&e.target.tagName!=='BUTTON'){e.preventDefault();endTool(true)}
};
document.onkeyup=e=>{if(e.code==='Space')compare(false)};
$('home').inert=false;

