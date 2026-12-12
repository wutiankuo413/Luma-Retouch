'use strict';
// Geometry-derived masks localize skin retouching. Separate eye, lip and
// brow regions keep a global smoothing adjustment away from these features.
const contour=[10,338,297,332,284,251,389,356,454,323,361,288,397,365,379,378,400,377,152,148,176,149,150,136,172,58,132,93,234,127,162,21,54,103,67,109];
const facePaths=[
  ['#f00',contour],
  ['#0f0',[33,246,161,160,159,158,157,173,133,155,154,153,145,144,163,7]],
  ['#0f0',[263,466,388,387,386,385,384,398,362,382,381,380,374,373,390,249]],
  ['#00f',[61,185,40,39,37,0,267,269,270,409,291,375,321,405,314,17,84,181,91,146]],
  ['#0ff',[78,191,80,81,82,13,312,311,310,415,308,324,318,402,317,14,87,178,88,95]],
  ['#ff0',[70,63,105,66,107,55,65,52,53,46]],
  ['#ff0',[300,293,334,296,336,285,295,282,283,276]]
];
// Skin hue is measured on this face, independently of its exposure. The
// histogram avoids treating a few glasses rims or bright spots as skin tone.
function skinStats(rgb,zones){
  const hist=[new Uint32Array(513),new Uint32Array(513),new Uint32Array(513)];
  let n=0;
  for(let j=0;j<rgb.length;j+=12){
    if(zones[j]<245||zones[j+3]<240||rgb[j+3]<245)continue;
    const r=rgb[j],g=rgb[j+1],b=rgb[j+2],y=.25*r+.60*g+.15*b;
    if(y<22||y>245)continue;
    hist[0][256+r-g]++;hist[1][256+g-b]++;hist[2][Math.round(y)]++;n++;
  }
  function median(h){let sum=0;for(let i=0;i<h.length;i++){sum+=h[i];if(2*sum>=n)return i}return 0}
  return n<16?[12,10,140]:[median(hist[0])-256,median(hist[1])-256,median(hist[2])];
}
function skinLuma(data,i){return .25*data[i]+.60*data[i+1]+.15*data[i+2]}
function faceRetouch(c,landmarks,m,v){
  const base=(v.beauty||0)/100;
  const val=(k,b=0)=>limit((v[k]||0)/100+base*b,-1,1);
  const smooth=val('smooth',.42),even=val('even',.28),texture=val('texture',.06);
  const bright=val('bright',.28),white=val('white',.26),rosy=val('rosy',.09),teeth=val('teeth',.2);
  const blemish=val('blemish',.42),under=val('shadowEye',.26),fold=val('nasolabial',.16);
  const gloss=val('matte',.15),warm=val('tone'),light=val('natural',.12);
  const lip=val('lipTone',.15),blush=val('blush',.13),sculpt=val('sculpt',.14),brows=val('browColor'),liner=val('liner');
  const silk=val('silk',.22),pore=val('pore'),redness=val('redness',.11),dim=val('underTone'),freckle=val('freckle');
  const light3d=!!(v.fillKey||v.sideKey||v.topKey||v.relief);
  if(![smooth,even,texture,bright,white,rosy,teeth,blemish,under,fold,gloss,warm,light,lip,blush,sculpt,brows,liner,silk,pore,redness,dim,freckle,light3d].some(Boolean))return;
  const points=landmarks.map(q=>m.transformPoint(q));
  const edge=contour.map(i=>points[i]),fw=Pt.dist(points[234],points[454]);
  const bounds=(k,fn)=>fn(...edge.map(pt=>pt[k]));
  const x0=Math.max(0,Math.floor(bounds('x',Math.min)-fw*.07)),y0=Math.max(0,Math.floor(bounds('y',Math.min)-fw*.07));
  const W=Math.min(c.canvas.width,Math.ceil(bounds('x',Math.max)+fw*.07))-x0;
  const H=Math.min(c.canvas.height,Math.ceil(bounds('y',Math.max)+fw*.07))-y0;
  if(W<3||H<3||fw<8)return;
  const fit=Math.min(1,980/Math.max(W,H)),w=Math.ceil(W*fit),h=Math.ceil(H*fit);
  const tmp=makeCanvas();tmp.width=w;tmp.height=h;
  const t=tmp.getContext('2d',{willReadFrequently:true});
  const mask=(radius)=>{
    const layer=makeCanvas();layer.width=w;layer.height=h;
    const l=layer.getContext('2d',{willReadFrequently:true});
    l.filter='blur('+Math.max(.55,radius)+'px)';l.drawImage(tmp,0,0);
    const pixels=l.getImageData(0,0,w,h).data;layer.width=1;return pixels
  };
  const p=points.map(a=>({x:(a.x-x0)*w/W,y:(a.y-y0)*h/H}));
  const size=fw*fit;
  for(const [color,ids] of facePaths){
    t.beginPath();for(const i of ids)t.lineTo(p[i].x,p[i].y);
    t.closePath();t.fillStyle=color;t.fill()
  }
  const zones=mask(size*.0065);
  // Fade inward from the facial outline. The smaller feature masks remain
  // sharp at eyebrows, eyes and lips even on a large close-up.
  const feather=mask(Math.max(1.6,size*.043));
  t.clearRect(0,0,w,h);
  const angle=Pt.angle(p[33],p[263]),eyeLine=Pt.mix(p[33],p[263]);
  // Radial masks have to be evaluated against opaque black. Canvas reads
  // straight RGB, so using the red channel of a fading red spot on transparent
  // pixels would give a solid disk instead of a smoothly varying weight.
  t.fillStyle='#000';t.fillRect(0,0,w,h);
  const spot=(channel,center,width,height,tilt=0)=>{
    t.save();t.translate(center.x,center.y);t.rotate(angle+tilt);t.scale(size*width,size*height);
    const grad=t.createRadialGradient(0,0,0,0,0,1);
    for(const [at,a] of [[0,1],[.22,.93],[.48,.58],[.76,.16],[1,0]])grad.addColorStop(at,'rgba('+channel+','+a+')');
    t.fillStyle=grad;t.globalCompositeOperation='lighter';t.fillRect(-1,-1,2,2);t.restore();
  };
  for(const [lower,wing,corner,side,sign,inner,outer] of [[145,98,61,234,-1,133,33],[374,327,291,454,1,362,263]]){
    const eyeWidth=limit(Pt.dist(p[inner],p[outer])/size,.087,.25);
    spot('255,0,0',Pt.offset(p[lower],angle,sign*.004*size,.055*size),eyeWidth*.78,.077,-sign*.12);
    // The fold runs outside the nose and curves around the corner of the
    // mouth. Use overlapping softly tapered samples, not a fixed oval.
    const a=Pt.offset(p[wing],angle,sign*.021*size,.002*size);
    const b=Pt.offset(Pt.mix(p[wing],p[corner],.42),angle,sign*.076*size,-.016*size);
    const end=Pt.offset(p[corner],angle,sign*.042*size,.046*size);
    t.save();t.strokeStyle='#00ff00';t.lineCap='round';t.lineWidth=Math.max(1,size*.056);
    t.globalCompositeOperation='lighter';t.beginPath();t.moveTo(a.x,a.y);
    t.quadraticCurveTo(b.x,b.y,end.x,end.y);t.stroke();t.restore();
    spot('0,0,255',Pt.mix(p[side],p[1],.42),.216,.135);
  }
  const extras=mask(Math.max(.7,size*.019));
  // Feather the exclusion around the eyes, brows, lips and nostrils.
  t.clearRect(0,0,w,h);t.fillStyle='#fff';
  for(const ids of [...facePaths.slice(1).map(q=>q[1]),[98,2,327,294,4,64]]){
    t.beginPath();for(const i of ids)t.lineTo(p[i].x,p[i].y);t.closePath();t.fill();
    t.lineWidth=Math.max(1,size*.016);t.strokeStyle='#fff';t.stroke();
  }
  const guard=mask(Math.max(.75,size*.011));
  t.clearRect(0,0,w,h);
  t.drawImage(c.canvas,x0,y0,W,H,0,0,w,h);
  const source=t.getImageData(0,0,w,h).data;
  const [skinRG,skinGB,skinY]=skinStats(source,zones);
  const shading=light3d?FaceSurface.lighting(p,landmarks,m,w,h,v):null;
  const blur=mask(Math.max(.9,size*.012));
  const wide=mask(Math.max(1.6,size*.038));
  const fine=mask(Math.max(.65,size*.0038));
  const cos=Math.cos(angle),sin=Math.sin(angle);
  const shift=(x,y,along,down)=>{
    const sx=limit(Math.round(x+size*(along*cos-down*sin)),0,w-1);
    const sy=limit(Math.round(y+size*(along*sin+down*cos)),0,h-1);
    return (sy*w+sx)*4;
  };
  const curve=x=>{x=limit(x,0,1);return x*x*(3-2*x)};
  const rows=Math.max(1,Math.floor(350000/W));
  for(let top=0;top<H;top+=rows){
    const end=Math.min(top+rows,H),a=c.getImageData(x0,y0+top,W,end-top),d=a.data;
    for(let y=top,id=0;y<end;y++){
      const yy=Math.min(h-1,Math.floor((y+.5)*h/H));
      for(let x=0;x<W;x++,id+=4){
        const xx=Math.min(w-1,Math.floor((x+.5)*w/W)),j=4*(yy*w+xx);
        if(!zones[j+3]||!d[id+3])continue;
        const boundary=limit((feather[j+3]-121)/130,0,1);
        const alpha=zones[j+3]/255*boundary*boundary*(3-2*boundary);
        const red=zones[j]/255,green=zones[j+1]/255,blue=zones[j+2]/255;
        const skin=red*(1-green)*(1-blue),eye=green*(1-red)*(1-blue),lips=blue*(1-green),tooth=green*blue,brow=red*green;
        const r=d[id],g=d[id+1],b=d[id+2],l=.25*r+.6*g+.15*b;
        let R=r,G=g,B=b;
        if(skin>0){
          const yFine=skinLuma(fine,j),near=skinLuma(blur,j),broad=skinLuma(wide,j);
          const hf=l-yFine,detail=near-yFine,dr=blur[j]-r,dg=blur[j+1]-g,db=blur[j+2]-b;
          const toneGap=((r-g-skinRG)**2+(g-b-skinGB)**2);
          const tone=Math.exp(-toneGap/1750);
          const shadeGate=curve((l-Math.min(36,skinY*.18))/Math.max(20,skinY*.25));
          const q=skin*shadeGate*(1-guard[j+3]/255);
          const edge=1/(1+hf*hf/125+detail*detail/540);
          const safe=q*tone*edge;
          const eyeArea=extras[j]/255,lineArea=extras[j+1]/255,cheek=extras[j+2]/255;
          // Fine and medium detail are adjusted separately; keep high-frequency pores.
          const smoothDelta=(detail*.68-hf*.10)*smooth+detail*silk*.65+hf*(texture*.44+pore*.53);
          const evenDelta=(broad-near)*even*.69/(1+(broad-near)**2/345);
          const shine=gloss*limit(near-broad,0,23)*curve((l-127)/80);
          let lift=safe*(smoothDelta+evenDelta-shine);
          // Compare the centre to local skin on both sides. A continuous
          // shadow or a uniformly coloured cheek gets no crease correction.
          if(fold&&lineArea>.004){
            const sideA=skinLuma(blur,shift(xx,yy,-.043,0)),sideB=skinLuma(blur,shift(xx,yy,.043,0));
            const flank=.5*(sideA+sideB)-.21*Math.abs(sideA-sideB);
            const valley=limit(.76*(flank-near)+.38*detail-.9,0,23);
            lift+=safe*lineArea*fold*valley*1.08;
          }
          if(under&&eyeArea>.004){
            const lower=skinLuma(blur,shift(xx,yy,0,.079));
            const deficit=limit(.52*lower+.48*broad-near-1.25,0,42);
            const shade=eyeArea*under*safe;
            lift+=shade*(.76*deficit+.23*limit(detail,0,13));
            const neutral=shade*curve(deficit/15)*.31;
            R+=neutral*(skinRG-r+g);B+=neutral*(g-b-skinGB);
          }
          // Treat compact red and dark spots, reject linear edges such as glasses or lashes.
          if((blemish||freckle)&&q>.03&&eyeArea<.46&&lineArea<.6){
            const red=(r-g)-(blur[j]-blur[j+1]);
            const spot=curve((detail+.85*red-2)/10);
            if(spot>0){
              const ax=skinLuma(fine,shift(xx,yy,-.018,0)),bx=skinLuma(fine,shift(xx,yy,.018,0));
              const ay=skinLuma(fine,shift(xx,yy,0,-.018)),by=skinLuma(fine,shift(xx,yy,0,.018));
              const compact=curve((Math.min((ax+bx)*.5,(ay+by)*.5)-yFine-.7)/6);
              const protect=curve((55-Math.abs(detail))/26)*curve((36-Math.abs(hf))/18);
              const redSpot=curve((red+1)/9);
              const mix=spot*q*protect*compact*limit(blemish*(.50+.62*redSpot)+freckle*.8,0,.98);
              // Use the immediate surrounding ring to estimate clean skin.
              // Retain pore-scale residuals and avoid importing hair or lip colour.
              const ring=limit(((ax+bx+ay+by)*.25-near)*.69,-4,7);
              const residual=.17*hf+ring;
              R+=mix*limit(dr+residual-redSpot*.16*red,-30,37);
              G+=mix*limit(dg+residual+redSpot*.08*red,-30,37);
              B+=mix*limit(db+residual,-30,37);
            }
          }
          const redFix=redness*safe*limit((r-g)-skinRG,0,32);
          R-=.52*redFix;G+=.29*redFix;B+=.12*redFix;
          const horizontal=Math.abs((xx-eyeLine.x)*cos+(yy-eyeLine.y)*sin)/size;
          const shade=sculpt*(12*Math.exp(-horizontal*horizontal/.010)-15*limit((horizontal-.27)/.21,0,1));
          const key=shading?shading[j>>2]:0;
          // Shared headroom for overlapping controls. Keep hue and facial modelling.
          const head=curve((253-l)/91),midtones=4*(l/255)*(1-l/255);
          const whites=white*safe*head*midtones;
          lift+=safe*head*(light*32+dim*limit((broad-near+3)*.75,0,24)+shade+key)+whites*23;
          const pink=(rosy*.77+cheek*blush*1.28)*safe;
          R+=lift+pink*22+warm*21*safe-.055*whites*(r-l);
          G+=lift-pink*9-.055*whites*(g-l);
          B+=lift-pink*3-warm*23*safe-.055*whites*(b-l);
          const add=.25*(R-r)+.6*(G-g)+.15*(B-b);
          if(add>16){
            const ceiling=16+17*Math.tanh((add-16)/17);
            const factor=ceiling/add;
            R=r+(R-r)*factor;G=g+(G-g)*factor;B=b+(B-b)*factor;
          }
        }
        const iris=eye*bright*Math.min(1,(255-l)/128)*(12+l*.135);
        const whiten=tooth*limit((l-65)/80,0,1)*teeth;
        const stain=lips*lip*limit((l-12)/54,0,1);
        const shade=brow*brows*33+eye*liner*limit((105-l)/60,0,1)*32;
        R+=iris+whiten*20+stain*25-shade;
        G+=iris+whiten*25-stain*26-shade;
        B+=iris*1.12+whiten*38-stain*12-shade;
        d[id]=r+(R-r)*alpha;d[id+1]=g+(G-g)*alpha;d[id+2]=b+(B-b)*alpha
      }
    }
    c.putImageData(a,x0,y0+top)
  }
  tmp.width=1
}
