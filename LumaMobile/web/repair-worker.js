'use strict';
// No network or camera input. Only the selected area plus its margin enters this worker.
if(!self.repairFiles)importScripts('vendor/ort/ort.wasm.min.js','inpaint.js');
async function getORT(){
  ort.env.wasm.numThreads=1;ort.env.wasm.proxy=false;ort.env.logLevel='error';
  const base=self.repairFiles?null:new URL('vendor/ort/',self.location.href);
  ort.env.wasm.wasmPaths=self.repairFiles?{mjs:repairFiles.mjs,wasm:repairFiles.wasm}:{mjs:new URL('runtime.js',base).href,wasm:new URL('runtime.wasm',base).href};
  return ort
}
function raster(bitmap){
  const c=new OffscreenCanvas(bitmap.width,bitmap.height);
  c.getContext('2d',{willReadFrequently:true}).drawImage(bitmap,0,0);bitmap.close();return c
}
self.onmessage=async({data})=>{
  try{
    self.PrismNative=data.phone;
    const result=await PortraitInpaint.run(raster(data.source),raster(data.mask),text=>postMessage({text}),data.method);
    const image=result.transferToImageBitmap();
    postMessage({image,method:result.method,tiles:result.tiles,fallback:result.fallback},[image])
  }catch(e){postMessage({failure:String(e.message||e)})}
};
