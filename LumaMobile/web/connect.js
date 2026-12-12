'use strict';
// Network capabilities are limited to a pinned, paired companion in the native layer.
(()=>{
 const api=window.LumaComputer;
 const types={auto:'自动推荐',portrait:'精致人像',natural:'轻柔保真',blur:'人像景深',cut:'透明抠图',
    lake:'晴空湖蓝',warm:'金色日落',night:'城市夜景',mist:'山野胶片',detail:'AI 放大两倍'};
 let status,choice='auto',sending=false,packing=false;
 const address=()=>api?.device()||'';
 const say=text=>{
    if(status?.isConnected&&$('sheet').open)status.textContent=text;
    else if(img&&busy)progress(text);
    else tell(text,5400);
 };
 function update(){
    const ip=address();
    $('pcLabel').textContent=ip?'电脑精修':'连接电脑';
    $('pcText').textContent=ip?'已保存配对  ·  '+ip:'在家或外出，选用电脑显卡修图';
 }
 function connect(){
   if(busy||loading||!api){if(!api)tell('请在拾光安卓应用中配对');return}
   const ip=address(),host=sheet(ip?'已配对的电脑':'连接电脑');
   status=el(host,'pcStatus','p',ip?'已保存  ·  '+ip:'在电脑拾光按 F6，选择网络并开启连接。');
   if(ip){
     if(!img)el(host,'note','p','导入照片后点上方的电脑图标，选择精修方案。配对信息只对本次电脑会话有效。');
     if(img){
       el(host,'note','p','当前画面的 JPEG 会发给这台电脑。若想从原片开始，先使用「导入原片」。');
       const choices=el(host,'pcActions');
       const repaint=()=>{
          choices.replaceChildren();
          for(const [key,title] of Object.entries(types))
            btn(choices,title,()=>{choice=key;repaint()},choice===key?'selected':'');
       };
       repaint();
       btn(host,'下一步 · '+ip,()=>{$('sheet').close();submit()},'pcPrimary');
     }
     const bar=el(host,'pcActions');
     btn(bar,'重新扫码',()=>api.scan(false));
     btn(bar,'忘记这台电脑',()=>{api.forget();$('sheet').close();update();connect()});
   }else{
     el(host,'note','p','同一 Wi-Fi 可直接连接。异地请先将电脑和手机接入同一个 Tailscale 私网。电脑需保持开机和拾光运行。');
     const row=el(host,'pcActions');
     btn(row,'拍照识别配对码',()=>api.scan(false),'selected');
     btn(row,'从相册识别',()=>api.scan(true));
     el(host,'note','p','也可以粘贴电脑复制的配对信息。请只使用自己电脑上的配对码，切勿分享。');
     const input=el(host,'pcValue','input');
     input.placeholder='粘贴配对信息';input.autocomplete='off';input.type='password';input.maxLength=164;
     btn(host,'验证并配对',()=>{
       const text=input.value.trim();input.value='';
       if(text)api.pair(text);else say('请先拍摄二维码，或粘贴配对信息')
     },'pcPrimary');
   }
 }
 $('pairHome').onclick=connect;
 $('pcEdit').onclick=async()=>{
   if(img&&!busy&&!loading&&!modal()&&await finishCurrent())connect();
 };
 function receive(type,length,warn){
   const arrays=[];let received=0;
   try{
     while(received<length){
        const chunk=api.read();if(!chunk)throw Error('返回文件不完整');
        const decoded=atob(chunk),bytes=new Uint8Array(decoded.length);
        for(let i=0;i<decoded.length;i++)bytes[i]=decoded.charCodeAt(i);
        arrays.push(bytes);received+=bytes.byteLength;
     }
     if(received!==length)throw Error('文件长度不符');
   }finally{api.discard()}
   const result=new Blob(arrays,{type}),url=URL.createObjectURL(result);
   const ext=type==='image/png'?'png':'jpg';
   const host=sheet('电脑成片 · '+types[choice]);
   const pic=el(host,'resultImg','img');
   pic.alt='电脑处理后的照片';pic.src=url;
   const note=el(host,'pcStatus','p',warn?'部分模型已降级，请放大检查结果。':'原来的手机编辑记录保持不变。');
   pic.onload=()=>note.textContent=pic.naturalWidth+' × '+pic.naturalHeight+'  ·  '+note.textContent;
   const bar=el(host,'pcActions');
   let saving=false;
   btn(bar,'继续编辑副本',async()=>{
      if(saving)return;
      $('sheet').close();
      await loadPhoto(new File([result],'电脑精修.'+ext,{type}));
   });
   btn(bar,'保存到手机',async()=>{
      if(saving)return;
      saving=true;
      try{
        const saved=await transfer(result,ext,'拾光-成片');
        note.textContent=saved==='ok'?'已保存到手机':saved==='cancel'?'已取消，可以重新选择位置':'保存失败，请检查剩余空间';
      }catch{note.textContent='保存失败，请检查剩余空间'}finally{saving=false}
   },'selected');
   $('sheet').addEventListener('close',()=>URL.revokeObjectURL(url),{once:true});
 }
 async function submit(){
    if(!img||busy||sending||packing||!address())return;
    const full=Output.plan(img,state,analysis);
    let size=full.tiled||!full.available?'working':'original';
    let spec=Output.plan(img,state,analysis,size);
    if(choice==='detail'&&spec.width*spec.height>8000000){
       size='long2048';spec=Output.plan(img,state,analysis,size);
    }
    const text=types[choice]+'  ·  '+spec.width+' × '+spec.height+' 像素'+(size!=='original'?'（已缩小）':'')+
       '。仅发送此画面的 JPEG，不含拍摄信息，透明区域会变成白底。电脑处理后将成片传回，手机原图不变。';
    if(!await ask('发给 '+address()+' ？',text,'确认发送'))return;
    packing=true;
    setBusy('准备当前画面…');
    try{
       await delay(35);
       if(state.protect&&analysis.tasks.cut)await analysis.tasks.cut.catch(()=>null);
       const {blob,ext}=await Output.encode(img,state,analysis,{size,ext:'jpg',quality:.97,metadata:false},progress);
       if(ext!=='jpg'||blob.size>24*1024*1024||!api.begin(choice,blob.size))throw Error('无法发送，请检查配对、照片大小或可用空间');
       for(let i=0;i<blob.size;i+=196608){
          const data=await new Promise((ok,fail)=>{
             const f=new FileReader();
             f.onload=()=>ok(f.result.split(',')[1]);f.onerror=fail;f.readAsDataURL(blob.slice(i,i+196608))
          });
          if(!api.append(data))throw Error('照片准备失败，请重试');
       }
       progress('已确认发送 · 正在连接电脑…');
       sending=true;
       if(!api.submit())throw Error('会话不可用，请重新配对');
    }catch(error){
       sending=false;api.discard();setBusy();tell(error.message||'无法发送，请重试',5000);
    }finally{packing=false}
 }
 window.lumaEvent=(kind,data)=>{
    if(kind==='paired'){
       update();if($('sheet').open)$('sheet').close();
       if(img)connect();else tell('已配对 · 导入照片后点电脑图标',4600);
    }else if(kind==='progress')say(data);
    else if(kind==='error'){
       if(sending){setBusy();sending=false}
       say(data);
    }else if(kind==='ready'&&sending){
       sending=false;setBusy();
       const [mime,n,flag]=data.split('|');
       try{receive(mime,Number(n),flag==='1')}catch{tell('接收失败，手机上的编辑还在。请重试。',5000)}
    }
 };
 update();
})();
