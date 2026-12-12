'use strict';
const films={
  '原图':{}, '海盐':{sat:-13,temp:-22,shadow:25,light:9,tint:-8},
  '日落':{temp:36,sat:20,contrast:12,tint:13,light:5},
  '胶片':{temp:13,contrast:31,fade:32,sat:-9,high:-20,vignette:30},
  '青橙':{shadow:12,split:48,contrast:22,sat:14},
  '晴空':{light:12,temp:-8,sat:25,contrast:9,high:-18},
  '薄雾':{fade:23,sat:-20,tint:14,light:10,contrast:-8},
  '夜幕':{temp:-26,sat:-18,contrast:18,light:-15,vignette:46},
  '银盐':{sat:-100,contrast:25,fade:12,vignette:22}
};
const adjustKeys=Object.values(adjNames);
const fresh=()=>({
  ...Object.fromEntries(adjustKeys.map(k=>[k,0])),amount:100,film:'原图',
  drLift:0,drRoll:0,drMid:0,
  rot:0,flip:false,ratio:0,x:0,y:0,zoom:0,
  marks:[],warps:[],regions:[],faces:{},bodies:{},protect:true,
  cut:false,hair:false,edge:0,feather:6,blurBG:45,trim:[],background:'transparent',backgroundId:-1,texts:[],
  patches:[],selection:[],fineProtect:false,despill:58,hsl:{},curves:{},local:[]
});
const limit=(n,min,max)=>Math.max(min,Math.min(max,n));
function crop(img,s){
  const w=s.rot%2?img.height:img.width,h=s.rot%2?img.width:img.height;
  const ratio=s.ratio||w/h,mag=1+s.zoom*.02;
  const cw=Math.max(1,Math.round(Math.min(w,h*ratio)/mag));
  const ch=Math.max(1,Math.round(Math.min(h,w/ratio)/mag));
  return {w,h,cw,ch,left:Math.round((w-cw)*(1+s.x/100)/2),top:Math.round((h-ch)*(1+s.y/100)/2)};
}
function makeCanvas(){return document.createElement('canvas')}
// Store brush positions in source coordinates so they survive cropping and rotation.
function viewMatrix(img,s,W,H){
  const {w,h,cw,ch,left,top}=crop(img,s);
  return new DOMMatrix().scale(W/cw,H/ch).translate(w/2-left,h/2-top)
    .scale(s.flip?-1:1,1).rotate(s.rot*90).translate(-img.width/2,-img.height/2);
}

Object.assign(films,{
  '杏桃':{temp:16,light:8,tint:9,shadow:18,sat:-8},
  '白茶':{temp:7,light:16,high:-9,sat:-16,fade:6},
  '奶油':{temp:24,sat:-11,light:10,fade:14,contrast:-6},
  '松木':{temp:-10,tint:-20,shadow:20,contrast:23,sat:-14},
  '冷白':{temp:-17,tint:3,light:12,sat:-12,contrast:11},
  '暖阳':{temp:26,high:-13,shadow:15,contrast:15},
  '黑金':{sat:-45,temp:23,contrast:29,vignette:21,split:19},
  '纪实':{sat:-100,contrast:16,shadow:-18,grain:20}
});
const filmSets={'全部':Object.keys(films),'人像':['原图','杏桃','白茶','奶油','冷白','暖阳','薄雾'],'风景':['原图','海盐','日落','晴空','松木','青橙','夜幕'],'胶片':['原图','胶片','银盐','黑金','纪实']};
function grade(canvas,c,s,band=null,preview=false){
  const p={...s,split:0};
  for(const [key,value] of Object.entries(films[s.film]||{}))p[key]+=value*s.amount/100;
  const advanced=colorPlan(s);
  const standard=adjustKeys.some(k=>p[k])||p.split;
  if(!standard&&!advanced)return;
  const W=canvas.width,H=canvas.height,fullH=band?.height||H,offset=band?.top||0;
  const cpu=standard&&!(preview&&GradeGPU.apply(c,p));
  if(!cpu&&!advanced)return;
  let blur;
  if(p.sharp||p.structure){
    blur=makeCanvas();blur.width=W;blur.height=H;
    const b=blur.getContext('2d',{willReadFrequently:true});
    const radius=Math.max(.7,Math.min(W,fullH)/(p.structure?230:900));
    b.filter='blur('+radius+'px)';b.drawImage(canvas,0,0);
  }
  const gain=2**(p.contrast/110),sat=Math.max(0,1+p.sat*.011),
    bias=128*(1-gain)+p.light*.93,fade=p.fade*.004,scale=1-fade,
    red=p.temp*.52+p.tint*.14,green=-p.tint*.35,blue=-p.temp*.52+p.tint*.14;
  const rows=Math.max(1,Math.floor(400000/W));
  for(let y=0;y<H;y+=rows){
    const count=Math.min(rows,H-y),buf=c.getImageData(0,y,W,count),d=buf.data;
    const soft=blur?.getContext('2d').getImageData(0,y,W,count).data;
    if(cpu)for(let j=0,i=0;j<count;j++){
      const yy=((offset+y+j+.5)/fullH-.5)**2;
      for(let x=0;x<W;x++,i+=4){
        let r=d[i],g=d[i+1],b=d[i+2];
        const l=.2126*r+.7152*g+.0722*b,t=l/255;
        if(soft&&soft[i+3]>245){
          const hint=(p.sharp*.013+p.structure*.01);
          r+=(r-soft[i])*hint;g+=(g-soft[i+1])*hint;b+=(b-soft[i+2])*hint
        }
        const split=p.split*(t-.5);
        const vig=p.vignette?Math.max(.05,1-p.vignette*.022*Math.max(0,yy+((x+.5)/W-.5)**2-.075)):1;
        let noise=0;
        if(p.grain){
          let seed=Math.imul(171137,x)^Math.imul(165317,offset+y+j);
          seed=Math.imul(seed^(seed>>>15),0x45d9f3b);
          noise=p.grain*.55*(((seed^(seed>>>16))&65535)/65535-.5)
        }
        const mid=l*gain+bias+p.high*t*t*.85+p.shadow*(1-t)*(1-t)*.85+noise+p.lux*2.62*t*(1-t);
        const vibrant=1+p.vibrance*.012*(1-(Math.max(r,g,b)-Math.min(r,g,b))/255);
        const factor=sat*gain*Math.max(0,vibrant);
        d[i]=((mid+(r-l)*factor+red+split)*scale+fade*145)*vig;
        d[i+1]=((mid+(g-l)*factor+green-split*.39)*scale+fade*144)*vig;
        d[i+2]=((mid+(b-l)*factor+blue-split*.94)*scale+fade*155)*vig;
      }
    }
    if(advanced)hslPixels(d,advanced);
    c.putImageData(buf,0,y);
  }
  if(blur)blur.width=1
}
function render(canvas,img,s,maxSide=Infinity,white=false,analysis={},band=null){
  const {cw,ch}=crop(img,s);
  const k=Math.min(1,maxSide/Math.max(cw,ch));
  const W=band?.width||Math.max(1,Math.round(cw*k)),H=band?.rows||Math.max(1,Math.round(ch*k));
  if(canvas.width!==W)canvas.width=W;
  if(canvas.height!==H)canvas.height=H;
  const c=canvas.getContext('2d',{willReadFrequently:true});
  const m=band?new DOMMatrix().translate(0,-band.top).multiply(band.matrix):viewMatrix(img,s,W,H);
  c.fullHeight=band?.height||H;
  const cacheable=!band&&Number.isFinite(maxSide)&&analysis.original&&W*H<=2800000;
  let baseKey;
  if(cacheable){
    const base={...s};
    for(const key of [...adjustKeys,'hsl','curves','film','amount','texts','selection','local','terrain','lumaName','drLift','drRoll','drMid'])delete base[key];
    baseKey=JSON.stringify([W,H,!!analysis.mask,!!analysis.hair,base]);
  }
  c.clearRect(0,0,W,H);
  if(cacheable&&analysis.cache?.key===baseKey)c.drawImage(analysis.cache.layer,0,0);
  else{
  c.save();c.setTransform(m);c.imageSmoothingQuality=maxSide<1150?'medium':'high';c.drawImage(band?.source||img,0,0,img.width,img.height);
  if(s.patches.length)drawPatches(c,s,analysis);
  c.restore();
  for(const [index,v] of Object.entries(s.faces)){
    const p=analysis.faces?.[index];
    if(p&&hasValues(v))faceRetouch(c,p,m,v)
  }
  if(s.cut)maskCanvas(c,img,s,analysis,m,band);
  deform(c,img,s,analysis,m);
  if(s.cut||white)backdrop(c,img,s,analysis,m,white,band);
  for(const mark of s.marks)brushPass(c,mark,m);
  if(cacheable){
    const layer=analysis.cache?.layer||makeCanvas();layer.width=W;layer.height=H;
    layer.getContext('2d').drawImage(canvas,0,0);analysis.cache={key:baseKey,layer}
  }
  }
  if(s.drLift||s.drRoll||s.drMid)LightBalance.apply(c,s);
  grade(canvas,c,s,band,Number.isFinite(maxSide));
  if(s.terrain)LumaAuto.regions(c,m,s.terrain,img);
  if(s.local?.length)LocalColor.renderLocal(c,m,s);
  if(s.texts.length)textLayers(c,m,s.texts,img)
}
