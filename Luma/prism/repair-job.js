'use strict';
// Some Android WebViews bypass the application's virtual host interceptor
// for nested worker requests. Resolve only these fixed, packaged assets in
// the main document and give the worker short-lived local object URLs.
async function bundledWorker(method,urls){
  function make(parts,type){
    const u=URL.createObjectURL(new Blob(parts,{type}));urls.push(u);return u
  }
  async function resource(path){
    const response=await fetch(path);
    if(!response.ok)throw Error('找不到本地组件 '+path);
    return response.blob()
  }
  const files={};
  if(method!=='patch'){
    files.mjs=make([await resource('vendor/ort/runtime.js')],'application/javascript');
    files.wasm=make([await resource('vendor/ort/runtime.wasm')],'application/wasm');
    files.model=make([await resource('vendor/inpaint/migan.onnx')],'application/octet-stream')
  }
  const bytes=['self.repairFiles='+JSON.stringify(files)+';\n'];
  for(const path of ['vendor/ort/ort.wasm.min.js','inpaint.js','repair-worker.js'])bytes.push(await resource(path),'\n');
  return new Worker(make(bytes,'application/javascript'))
}
async function runRepair(source,mask,report,method){
  const cancel=$('cancelRepair');
  const urls=[];
  let stopped=false;
  const fallback=async()=>{
    cancel.hidden=true;
    return PortraitInpaint.run(source,mask,report,method)
  };
  if(!window.Worker||!window.OffscreenCanvas||!window.createImageBitmap)return fallback();
  let worker,timeout;
  try{
    worker=(mobile||window.qt)?await bundledWorker(method,urls):new Worker('repair-worker.js');
    const job=new Promise((resolve,reject)=>{
      cancel.hidden=false;
      cancel.onclick=()=>{stopped=true;worker.terminate();reject(Error('已停止计算，选区已保留'))};
      worker.onerror=e=>{e.preventDefault();reject(Error('本地后台计算组件无法启动 '+e.message))};
      worker.onmessageerror=()=>reject(Error('无法读取处理结果'));
      worker.onmessage=({data})=>{
        if(data.text){report(data.text);return}
        if(data.failure){reject(Error(data.failure));return}
        try{
          const out=makeCanvas();out.width=data.image.width;out.height=data.image.height;
          out.getContext('2d').drawImage(data.image,0,0);data.image.close();
          out.method=data.method;out.tiles=data.tiles;out.fallback=data.fallback;resolve(out)
        }catch(e){reject(e)}
      };
      timeout=setTimeout(()=>{stopped=true;reject(Error('计算超时，已保留选区。请缩小选区或改用纹理修补。'))},240000);
      Promise.all([createImageBitmap(source),createImageBitmap(mask)]).then(([a,b])=>{
        if(stopped){a.close();b.close();return}
        worker.postMessage({source:a,mask:b,phone:mobile,method},[a,b])
      }).catch(reject)
    });
    const output=await job;
    if(output.fallback&&method!=='patch'){
      worker.terminate();output.width=1;
      return await fallback()
    }
    return output
  }catch(e){
    if(stopped)throw e;
    worker?.terminate();console.warn('Background renderer',e);
    return await fallback()
  }finally{
    clearTimeout(timeout);worker?.terminate();urls.forEach(u=>URL.revokeObjectURL(u));cancel.hidden=true;cancel.onclick=null
  }
}
