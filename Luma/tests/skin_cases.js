// QA-only exercise, injected into the test instance of our local Qt view.
async function checkPortrait(historical){
 const results={},photos=['portrait.png','side.png','case.png','full.png',window.incomingExample];
 for(const source of photos){
   const title=typeof source==='string'?source.split('.')[0]:'glasses';
   await loadPhoto(source);
   const faces=await getAnalysis('face');
   if(!faces.length){results[title]={skipped:true};continue}
   const p=faces[0];
   await getAnalysis('cut');
   const width=Pt.dist(p[234],p[454]);
   const center=Pt.mix(p[10],p[152]);
   const side=Math.ceil(Math.min(img.width,img.height,Math.max(width*1.57,Pt.dist(p[10],p[152])*1.14)));
   const x=limit(Math.round(center.x-side*.5),0,img.width-side);
   const y=limit(Math.round(center.y-side*.5),0,img.height-side);
   const size=320,contact=makeCanvas();contact.width=size*3;contact.height=(size+28)*3;
   const chart=contact.getContext('2d');
   const frame=makeCanvas();frame.width=img.width;frame.height=img.height;
   const c=frame.getContext('2d',{willReadFrequently:true});
   const m=new DOMMatrix();
   const keep={beauty:11,even:18,smooth:10};
   const cases=[
     ['原片',{}],['原算法 · 法令纹 100',{...keep,nasolabial:100},true],['新版 · 法令纹 100',{...keep,nasolabial:100}],
     ['原算法 · 叠加',{...keep,white:100,blemish:87,shadowEye:100},true],['新版 · 叠加',{...keep,white:100,blemish:87,shadowEye:100}],
     ['新版 · 黑眼圈 100',{shadowEye:100}],
     ['新版 · 祛痘 100',{blemish:100}],['原算法 · 小脸 52',{small:52,slim:14},true],['新版 · 小脸 52',{small:52,slim:14}]];
   const stats={},result={stats,faces:faces.length,width:Math.round(width),size:side};
   let base;
   function pixels(settings,legacy){
      c.clearRect(0,0,img.width,img.height);c.drawImage(img,0,0);
      const s=fresh();s.faces={0:settings};
      const lib=legacy?historical:{faceRetouch,deform};
      lib.faceRetouch(c,p,m,settings);
      lib.deform(c,img,s,analysis,m);
      return c.getImageData(x,y,side,side).data;
   }
   for(let i=0;i<cases.length;i++){
      const [name,settings,old]=cases[i];
      const out=pixels(settings,old);if(!i)base=out;
      chart.drawImage(frame,x,y,side,side,i%3*size,Math.floor(i/3)*(size+28),size,size);
      chart.fillStyle='#181920';chart.fillRect(i%3*size,Math.floor(i/3)*(size+28)+size,size,28);
      chart.fillStyle='#eeeafc';chart.font='14px Microsoft YaHei';chart.fillText(name,i%3*size+10,Math.floor(i/3)*(size+28)+size+19);
      if(i)stats[name]=measureDiff(base,out);
      await delay(1);
   }
   for(const [key,value] of Object.entries({white:100,shadowEye:100,nasolabial:100,blemish:100,beauty:100,smooth:100,even:100,rosy:100,bright:100,teeth:100})){
     stats[key]=measureDiff(base,pixels({[key]:value}));
   }
   // No visible crease or spots in a uniform field, regardless of the slider.
   c.fillStyle='#cc9b7e';c.fillRect(0,0,img.width,img.height);
   const flat=c.getImageData(x,y,side,side).data;
   faceRetouch(c,p,m,{shadowEye:100,nasolabial:100,blemish:100});
   result.flat=measureDiff(flat,c.getImageData(x,y,side,side).data);
   // Every face-shape mode must produce a finite, bounded, non-folding field.
   const keys=Object.keys(GROUPS['面部重塑']).flatMap(k=>GROUPS['面部重塑'][k].map(a=>a[0]));
   let mindet=1,maxshift=0;const inactive=[];
   for(const k of [...keys,'combo','stress']){
      const f=new Field(c,m),v=k==='combo'?{slim:14,small:52}:k==='stress'?{slim:100,small:100,narrow:100,jaw:100,cheek:100,vface:100,tip:100}:{[k]:100};
      shapeFace(f,p,v);boundField(f);
      const {dx,dy,nx,step}=f;let peak=0;
      for(let j=Math.max(1,f.top);j<=f.bottom;j++)for(let i=j*nx+Math.max(1,f.left);i<=j*nx+f.right;i++){
        const det=(1+(dx[i]-dx[i-1])/step)*(1+(dy[i]-dy[i-nx])/step)-(dx[i]-dx[i-nx])*(dy[i]-dy[i-1])/(step*step);
        if(!Number.isFinite(det))throw Error('nonfinite '+k);
        mindet=Math.min(mindet,det);peak=Math.max(peak,Math.hypot(dx[i],dy[i])/width);
      }
      if(!peak)inactive.push(k);
      maxshift=Math.max(peak,maxshift);
      if(k==='combo')result.comboshift=peak;
   }
   Object.assign(result,{mindet,maxshift,inactive,shapes:keys.length});
   results[title]=result;
   window.checkImages[title]=contact.toDataURL('image/png').split(',')[1];
   frame.width=contact.width=1;
 }
 return results;
 function measureDiff(a,b){
    let total=0,max=0,large=0,n=0;
    for(let j=0;j<a.length;j+=4){
      const dy=(b[j]-a[j])*.25+(b[j+1]-a[j+1])*.6+(b[j+2]-a[j+2])*.15;
      max=Math.max(max,Math.abs(dy));large+=dy>33;n+=Math.abs(dy)>=1;total+=Math.abs(dy)
    }
    return [+(4*total/a.length).toFixed(3),+max.toFixed(1),large,n]
 }
}
