'use strict';
// A private bridge between the two bundled editing pipelines. No remote URLs.
if (window.qt && window.QWebChannel) new QWebChannel(qt.webChannelTransport, channel=>{
  const host=channel.objects.studio;
  const call=(fn,...args)=>new Promise(resolve=>host[fn](...args,resolve));
  const fail=e=>{const msg=e?.message||String(e);setBusy();tell(msg,5500);host.feedback('error',msg)};
  let writing=false;
  function currentName(){return ($('name').textContent||'棱光').replace(/\.[^.]+$/,'').slice(0,100)}
  async function send(blob,kind,name){
    if(writing)throw Error('已有文件正在输出');
    writing=true;
    try{
      if(!await call('begin',kind,name,blob.size))return 'cancel';
      const step=384*1024;
      for(let i=0;i<blob.size;i+=step){
        const data=await new Promise((ok,err)=>{
          const f=new FileReader();
          f.onload=()=>ok(f.result.split(',')[1]); f.onerror=err;
          f.readAsDataURL(blob.slice(i,i+step))
        });
        if(!await call('append',data))throw Error('无法写入成片，请检查磁盘空间');
        if(blob.size>step*3)progress('写入文件 '+Math.floor(100*Math.min(blob.size,i+step)/blob.size)+'%');
      }
      if(!await call('finish'))throw Error('保存失败，请更换目标目录');
      return 'ok';
    }catch(err){host.abort();throw err}
    finally{writing=false}
  }
  // Single photo, JSON and zipped batch saves use a native save dialog too.
  window.sendPrismFile=send;
  transfer=async(blob,ext,base)=>send(blob,ext,base);
  host.openPhoto.connect(async(token,name,intent)=>{
    try{
      const response=await fetch('photo/'+token+'.png',{cache:'no-store'});
      if(!response.ok)throw Error('无法接收拾光成片');
      const file=new File([await response.blob()],name,{type:'image/png'});
      await loadPhoto(file,intent||null);
      if(!img||analysis.original.source!==file)throw Error('未能切换照片，请确认棱光中的编辑状态');
      host.feedback('loaded',JSON.stringify({width:analysis.original.w,height:analysis.original.h,faces:analysis.faces?.length||0,tool:tool(),failed:!!session?.failed}));
    }catch(e){fail(e)}
  });
  host.command.connect(async(action)=>{
    try{
      if(action==='leave'){
        if(writing||busy||loading)return host.feedback('wait','请等当前操作完成');
        if(modal()){modal().close('cancel');return}
        if(img&&dirty()){
          const ok=Projects.enabled&&await Projects.flush();
          if(!await ask('返回拾光？',ok?'修改已保存到本机草稿。':'未导出的棱光修改会丢失。要保留成片，请取消后点「完成并回到图库」。','返回'))return;
        }
        host.feedback('leave','');return
      }
      if(action==='home'){
        if(!img||busy||loading||modal())return;
        if(!await finishCurrent())return;
        return leave();
      }
      if(!img||busy||loading||modal())return host.feedback('wait','请先打开照片并完成当前操作');
      if(!await finishCurrent())return;
      if(action==='send'){
        if(renderError)throw Error('当前效果未成功预览，请先撤销异常调整');
        if(state.protect&&analysis.tasks.cut)await analysis.tasks.cut.catch(()=>null);
        if(Projects.enabled&&dirty())await Projects.flush();
        setBusy('正在为拾光生成原尺寸 PNG…');await delay(25);
        const result=await Output.encode(img,state,analysis,{size:'original',ext:'png',quality:1,metadata:false},progress);
        if(await send(result.blob,'return',currentName())==='ok'){
          savedState=snapshot();host.feedback('returned',result.width+' × '+result.height)
        }
        setBusy();return
      }
      if(action==='recipe'){
        const recipe={title:currentName(),face:state.faces[faceIndex]||{},body:state.bodies[bodyIndex]||{},style:{}};
        for(const key of [...adjustKeys,'amount','film'])recipe.style[key]=state[key];
        Object.assign(recipe.style,sanitizeColor(state));
        host.feedback('recipe',JSON.stringify(recipe));return
      }
      if(action==='draft'){host.feedback('wait',await Projects.flush(true)?'棱光草稿已保存':'请先完成当前调整');return}
      if(action.startsWith('tool:'))await openTool(action.substring(5))
    }catch(e){fail(e)}
  });
  host.feedback('ready','0.8');
});
