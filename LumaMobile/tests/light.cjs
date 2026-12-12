// In-memory checks of the actual mobile exposure engine and band overlap.
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const ctx={Uint8ClampedArray,Float32Array,Float64Array,Math,limit:(x,l,h)=>Math.min(h,Math.max(l,x)),$:()=>({})};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../web/light.js"),"utf8")+"\nglobalThis.dr=LightBalance",ctx);
for(const [m,mode] of [[-43,"bright"],[52,"dark"]]){
    const s=ctx.dr.settings({lo:59,hi:55,mid:m},mode);
    assert.equal(s.drMid,0)
}
const w=1540,h=1016,dr=ctx.dr;
const raw=new Uint8ClampedArray(w*h*4);
for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const j=(y*w+x)*4,l=(x*.65+y*.35)%256;
  raw[j]=l;raw[j+1]=l*.99;raw[j+2]=l*1.01;raw[j+3]=255;
}
const image=(data,height)=>({
  canvas:{width:w,height},fullHeight:h,
  getImageData(x,y,width,rows){return {data:data.slice(4*y*w,4*(y+rows)*w)}},
  putImageData(pic,x,y,u,v,width,rows){data.set(pic.data.subarray(0,4*rows*w),4*y*w)}
});
const opts={drLift:73,drRoll:64,drMid:-4},full=raw.slice(),byBand=raw.slice();
dr.apply(image(full,h),opts);
const margin=dr.radius(w,h)+3;
for(let y=0;y<h;y+=201){
 const from=Math.max(0,y-margin),to=Math.min(h,y+201+margin);
 const data=raw.slice(from*4*w,to*4*w);
 dr.apply(image(data,to-from),opts);
 byBand.set(data.subarray((y-from)*4*w,(Math.min(h,y+201)-from)*4*w),y*4*w);
}
let dif=0,changed=0;
for(let i=0;i<raw.length;i++){
 dif=Math.max(dif,Math.abs(byBand[i]-full[i]));
 changed+=Number(raw[i]!==full[i]);
 if(i%4===3)assert.equal(full[i],255);
}
console.log('Recovered channels',changed,'max stripe difference',dif);
assert(changed>500000&&dif<=1);
const steps=new Uint8ClampedArray(w*h*4);
for(let i=0;i<w*h;i++){steps.fill(i%w%256,4*i,4*i+3);steps[4*i+3]=255}
const white=steps.slice(),black=steps.slice();
dr.apply(image(white,h),{drRoll:80});
dr.apply(image(black,h),{drLift:80});
for(let i=0;i<256;i++){
 assert(white[4*i]<=i&&black[4*i]>=i);
 if(i<=127)assert.equal(white[4*i],i);else assert.equal(black[4*i],i)
}
assert.equal(black[0],0);assert.equal(white[4*255],255);
console.log('One-sided recovery and clipping endpoints OK');
