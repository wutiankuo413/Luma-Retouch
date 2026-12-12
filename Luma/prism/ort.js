'use strict';
// Single shared, single-thread WASM runtime. Never resolves a remote URL.
let localORT;
async function getORT(){
  if(!localORT)localORT=new Promise((resolve,reject)=>{
    const root=new URL('vendor/ort/',document.baseURI);
    const loader=document.createElement('script');
    loader.src=new URL('ort.wasm.min.js',root).href;
    loader.onload=()=>{
      const lib=window.ort;
      if(!lib?.env?.wasm){reject(new Error('未能初始化本地计算组件'));return}
      lib.env.wasm.numThreads=1;
      lib.env.wasm.proxy=false;
      lib.env.wasm.wasmPaths={mjs:new URL('runtime.js',root).href,wasm:new URL('runtime.wasm',root).href};
      lib.env.logLevel='error';resolve(lib)
    };
    loader.onerror=()=>reject(Error('本机缺少离线计算组件'));
    document.head.appendChild(loader)
  }).catch(e=>{localORT=null;throw e});
  return localORT
}
