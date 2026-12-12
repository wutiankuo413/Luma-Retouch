'use strict';
const Output=(()=>{
  const sizes=[['original','原片尺寸'],['working','编辑尺寸'],['long2048','长边 2048'],['long1080','长边 1080']];
  const pngLimit=mobile?64000000:120000000;
  const directLimit=mobile?14000000:34000000;
  function plan(photo,s,a,choice='original'){
    const original=a.original,raw=original?{width:original.w,height:original.h}:photo;
    const canvas=choice==='original'?raw:photo;
    const {cw,ch}=crop(canvas,s);
    const max=choice.startsWith('long')?parseInt(choice.slice(4)):Infinity;
    const ratio=Math.min(1,max/Math.max(cw,ch));
    const width=Math.max(1,Math.round(cw*ratio)),height=Math.max(1,Math.round(ch*ratio));
    const tiled=width*height>directLimit||width>8192||height>8192;
    const available=width*height<=pngLimit&&Math.max(width,height)<=16000&&(!tiled||!!window.CompressionStream);
    const native=canvas.width!==photo.width||canvas.height!==photo.height;
    return {width,height,tiled,available,native,choice,canvas}
  }
  async function prepare(photo,s,a,plan){
    const {width,height,canvas,native}=plan;
    let source=photo;
    if(native){
      const f=a.original.source;
      const path=typeof f==='string'?f:URL.createObjectURL(f);
      try{source=new Image();source.src=path;await source.decode()}
      finally{if(typeof f!=='string')URL.revokeObjectURL(path)}
      if(source.naturalWidth!==canvas.width||source.naturalHeight!==canvas.height)throw Error('无法重新读取原始尺寸，请重新选择原片')
    }
    const matrix=viewMatrix(canvas,s,width,height).scale(canvas.width/photo.width,canvas.height/photo.height);
    return {width,height,source,matrix,top:0,rows:height}
  }
  function margin(s,info,photo){
    const short=Math.min(info.width,info.height);
    let extra=8;
    if(s.drLift||s.drRoll||s.drMid)extra=Math.max(extra,LightBalance.radius(info.width,info.height)+3);
    if(s.sharp||s.structure)extra=Math.max(extra,short/42);
    if(s.cut&&s.background==='blur')extra=Math.max(extra,short*s.blurBG*.00016);
    if(s.cut&&s.feather)extra=Math.max(extra,short*.065);
    const scale=Math.hypot(info.matrix.a,info.matrix.b);
    for(const mark of s.marks)extra=Math.max(extra,Math.min(short*.22,mark.radius*scale*1.8));
    if(s.regions.length||s.warps.length||Object.keys(s.faces).length||Object.keys(s.bodies).length)
      extra=Math.max(extra,Math.min(870,short*.14));
    if(s.local?.length)extra=Math.max(extra,Math.min(320,short*.05));
    return Math.ceil(extra)
  }
  // All strips use the same full-image scale, crop and sampling lattice.
  // Render an overlapping border and write only each strip's inner rows.
  async function encode(photo,s,a,options,report=()=>{}){
    const spec=plan(photo,s,a,options.size);
    if(!spec.available)throw Error('超过本机处理范围，请改用编辑尺寸');
    const ext=spec.tiled?'png':options.ext;
    const mime='image/'+(ext==='jpg'?'jpeg':ext);
    const info=await prepare(photo,s,a,spec);
    const {width,height}=info,canvas=makeCanvas();
    let blob;
    try{
      if(spec.tiled||options.forceStrips){
        const lattice=Math.max(2,Math.ceil(Math.max(width,height)/720))*8;
        const halo=Math.ceil(margin(s,info,photo)/lattice)*lattice;
        const budget=mobile?2400000:5800000;
        const rows=Math.max(lattice,Math.floor(budget/width/lattice)*lattice);
        blob=await Codecs.png(width,height,async push=>{
          for(let y=0;y<height;y+=rows){
            report('分区导出 '+Math.floor(y/height*100)+'%');
            const len=Math.min(rows,height-y),top=Math.max(0,y-halo);
            const band={...info,top,rows:Math.min(height,y+len+halo)-top};
            render(canvas,photo,s,Infinity,false,a,band);
            const c=canvas.getContext('2d');
            for(let j=0;j<len;j+=96)await push(c.getImageData(0,y+j-top,width,Math.min(96,len-j)));
            await delay(0)
          }
        })
      }else{
        render(canvas,photo,s,Infinity,ext==='jpg',a,info);
        blob=await new Promise(resolve=>canvas.toBlob(resolve,mime,options.quality));
        if(!blob||blob.type!==mime||!blob.size)throw Error('编码失败，请改用 PNG 或降低尺寸')
      }
      if(ext==='jpg'&&options.metadata)blob=Codecs.attach(blob,await Codecs.camera(a.original?.source));
      return {blob,ext,width,height}
    }finally{canvas.width=1;info.source=null}
  }
  function change(ext){
    for(const b of $('formats').children)b.classList.toggle('on',b.textContent.toLowerCase()===ext);
    $('quality').hidden=ext==='png';$('exifRow').hidden=ext!=='jpg'||!analysis.original?.source?.type?.includes('jpeg')
  }
  function refresh(){
    const spec=plan(img,state,analysis,$('exportSize').value);
    $('dimensions').textContent=spec.width+' × '+spec.height+' 像素';
    for(const b of $('formats').children)b.disabled=spec.tiled&&b.textContent!=='PNG';
    if(spec.tiled)change('png');
    const notes=[];
    if(spec.tiled)notes.push('大图采用分区无损 PNG 导出，处理时间较长。');
    if(state.cut&&state.background==='transparent')notes.push('透明底建议选 PNG。');
    if(spec.choice!=='original'&&spec.width!==plan(img,state,analysis).width)notes.push('当前尺寸已缩小。');
    $('sizeInfo').textContent=notes.join('');$('sizeInfo').hidden=!notes.length
  }
  function open(){
    const selector=$('exportSize');selector.replaceChildren();
    const limited=plan(img,state,analysis).native;
    for(const [key,label] of sizes){
      if(key==='working'&&!limited)continue;
      const spec=plan(img,state,analysis,key);
      const opt=new Option(label+(spec.available?'':'（超出上限）'),key);opt.disabled=!spec.available;selector.add(opt)
    }
    selector.value=Array.from(selector.options).find(o=>!o.disabled).value;
    selector.onchange=refresh;
    $('keepExif').checked=false;
    change(state.cut&&state.background==='transparent'?'png':'jpg');refresh();$('save').showModal()
  }
  return {open,plan,encode,change}
})();
