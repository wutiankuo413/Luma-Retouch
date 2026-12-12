'use strict';
// Binary writers used for scanline PNG, ZIP storage, and an allow-listed EXIF IFD.
const Codecs=(()=>{
  const table=new Uint32Array(256);
  for(let i=0;i<256;i++){
    let crc=i;
    for(let n=0;n<8;n++)crc=crc&1?0xedb88320^(crc>>>1):crc>>>1;
    table[i]=crc
  }
  function update(crc,data){
    for(let i=0;i<data.length;i++)crc=table[(crc^data[i])&255]^(crc>>>8);
    return crc
  }
  const encoder=new TextEncoder();
  function pngBlock(name,data=new Uint8Array(0)){
    const out=new Uint8Array(data.length+12),v=new DataView(out.buffer);
    v.setUint32(0,data.length);out.set(encoder.encode(name),4);out.set(data,8);
    v.setUint32(data.length+8,update(-1,out.subarray(4,data.length+8))^-1);return out
  }
  async function png(width,height,paint){
    if(!window.CompressionStream)throw Error('请更新系统 WebView 后再导出大尺寸 PNG');
    const header=new Uint8Array(13),v=new DataView(header.buffer);
    v.setUint32(0,width);v.setUint32(4,height);header.set([8,6],8);
    const chunks=[Uint8Array.of(137,80,78,71,13,10,26,10),pngBlock('IHDR',header),pngBlock('sRGB',Uint8Array.of(0))];
    const stream=new CompressionStream('deflate'),sink=stream.writable.getWriter();
    const reader=stream.readable.getReader();
    const collect=(async()=>{
      for(;;){
        const {done,value}=await reader.read();if(done)break;
        chunks.push(pngBlock('IDAT',value));
        if(chunks.length>180)chunks.splice(0,chunks.length,new Blob(chunks))
      }
    })();
    let y=0;const stride=4*width;
    async function rows(frame){
      const {width:w,height:h,data}=frame;
      if(w!==width||y+h>height)throw Error('分片尺寸不一致');
      // PNG Sub filter. Each row starts with an independent left predictor.
      const output=new Uint8Array(h*(stride+1));
      for(let j=0,i=0,o=0;j<h;j++){
        output[o++]=1;
        for(let x=0;x<4;x++)output[o++]=data[i++];
        for(let x=4;x<stride;x++,i++)output[o++]=data[i]-data[i-4]
      }
      await sink.write(output);y+=h
    }
    try{
      await paint(rows);if(y!==height)throw Error('图片未完整渲染');
      await sink.close();await collect
    }catch(error){
      await sink.abort().catch(()=>{});await collect.catch(()=>{});throw error
    }
    chunks.push(pngBlock('IEND'));return new Blob(chunks,{type:'image/png'})
  }
  function zip(target){
    const entries=[];
    let offset=0;
    async function add(name,blob){
      if(!(blob instanceof Blob))blob=new Blob([blob]);
      const bytes=encoder.encode(name),now=new Date();
      const time=now.getHours()*2048+now.getMinutes()*32+(now.getSeconds()>>1);
      const date=Math.max(0,now.getFullYear()-1980)*512+(now.getMonth()+1)*32+now.getDate();
      let crc=-1;
      for(let i=0;i<blob.size;i+=1048576)crc=update(crc,new Uint8Array(await blob.slice(i,i+1048576).arrayBuffer()));
      function info(central){
        const length=central?46:30,a=new Uint8Array(length+bytes.length),v=new DataView(a.buffer);
        const u=(off,n)=>v.setUint16(off,n,true),l=(off,n)=>v.setUint32(off,n,true);
        l(0,central?0x02014b50:0x04034b50);
        const d=central?2:0;
        if(central){u(4,20);l(42,offset)}
        u(d+4,20);u(d+6,0x800);u(d+10,time);u(d+12,date);l(d+14,crc^-1);
        l(d+18,blob.size);l(d+22,blob.size);u(d+26,bytes.length);a.set(bytes,length);return a
      }
      const local=info(false);entries.push(info(true));
      await target.append(new Blob([local,blob]));offset+=local.length+blob.size
    }
    async function close(){
      const cd=new Blob(entries),end=new Uint8Array(22),v=new DataView(end.buffer);
      v.setUint32(0,0x06054b50,true);v.setUint16(8,entries.length,true);v.setUint16(10,entries.length,true);
      v.setUint32(12,cd.size,true);v.setUint32(16,offset,true);
      await target.append(new Blob([cd,end]));return target.finish()
    }
    return {add,close}
  }
  // Read only primary camera tags. Rebuild from scratch, discarding GPS, comments,
  // orientation, device serial, maker-specific blocks and old embedded thumbnails.
  async function camera(file){
    if(!(file instanceof Blob))return [];
    try{
      const bytes=new Uint8Array(await file.slice(0,524288).arrayBuffer()),v=new DataView(bytes.buffer);
      if(v.getUint16(0)!==0xffd8)return [];
      for(let p=2;p+10<bytes.length;){
        if(bytes[p]!==255||bytes[p+1]===0xda)break;
        const length=v.getUint16(p+2),end=p+length+2;
        if(length<2||end>bytes.length)break;
        if(bytes[p+1]!==0xe1||v.getUint32(p+4)!==0x45786966){p=end;continue}
        const start=p+10,le=v.getUint16(start)===0x4949;
        const u=o=>v.getUint16(start+o,le),l=o=>v.getUint32(start+o,le);
        if(u(2)!==42)return [];
        const tags=[];
        function scan(offset,sub){
          const count=u(offset);
          if(count>1024||start+offset+count*12+2>end)return;
          for(let i=0;i<count;i++){
            const pos=offset+2+i*12,id=u(pos),type=u(pos+2),len=l(pos+4);
            if(!sub&&id===0x8769&&type===4&&len===1){scan(l(pos+8),true);continue}
            const allowed=sub?{33434:5,33437:5,34855:3,36867:2,36868:2,37386:5,41989:3}:{271:2,272:2,306:2};
            if(allowed[id]!==type||!len||len>100||type!==2&&len!==1)continue;
            const size=len*({2:1,3:2,5:8})[type],at=size<=4?pos+8:l(pos+8);
            if(start+at+size>end||tags.some(t=>t.id===id))continue;
            const data=bytes.slice(start+at,start+at+size);
            if(type===2){
              const nul=data.indexOf(0);if(nul>=0)data.fill(0,nul);
              data[data.length-1]=0
            }else if(!le){
              if(type===3)data.reverse();
              else{data.subarray(0,4).reverse();data.subarray(4).reverse()}
            }
            tags.push({id,type,len,data,sub})
          }
        }
        scan(l(4),false);return tags
      }
    }catch{}
    return []
  }
  function attach(blob,tags){
    if(!tags.length)return blob;
    const primary=tags.filter(t=>!t.sub),sub=tags.filter(t=>t.sub);
    if(sub.length)primary.push({id:0x8769,type:4,len:1});
    const subPos=8+6+12*primary.length;
    let p=subPos+(sub.length?6+12*sub.length:0);
    const frame=new Uint8Array(32768);frame.set([255,225,0,0,69,120,105,102,0,0,73,73,42,0,8,0,0,0]);
    const v=new DataView(frame.buffer,10);
    function write(offset,fields){
      fields.sort((a,b)=>a.id-b.id);
      v.setUint16(offset,fields.length,true);
      for(let i=0;i<fields.length;i++){
        const {id,type,len,data}=fields[i],t=offset+2+i*12;
        v.setUint16(t,id,true);v.setUint16(t+2,type,true);v.setUint32(t+4,len,true);
        if(id===0x8769)v.setUint32(t+8,subPos,true);
        else if(data.length<=4)frame.set(data,t+18);
        else{
          v.setUint32(t+8,p,true);frame.set(data,10+p);p+=data.length;p+=p%2
        }
      }
    }
    write(8,primary);if(sub.length)write(subPos,sub);
    new DataView(frame.buffer).setUint16(2,p+8);
    return new Blob([blob.slice(0,2),frame.subarray(0,p+10),blob.slice(2)],{type:'image/jpeg'})
  }
  return {png,zip,camera,attach}
})();
