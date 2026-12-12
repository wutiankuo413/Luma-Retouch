'use strict';
const Pt={
  mix:(a,b,t=.5)=>({x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t}),
  dist:(a,b)=>Math.hypot(b.x-a.x,b.y-a.y),
  angle:(a,b)=>Math.atan2(b.y-a.y,b.x-a.x),
  center:(p,...ids)=>ids.reduce((v,k)=>({x:v.x+p[k].x/ids.length,y:v.y+p[k].y/ids.length}),{x:0,y:0}),
  offset:(p,rad,x,y)=>({x:p.x+x*Math.cos(rad)-y*Math.sin(rad),y:p.y+x*Math.sin(rad)+y*Math.cos(rad)})
};
// Inverse displacement field. Only the affected region is resampled. One field
// combines automatic shape, brush strokes and mask locking, avoiding repeated blur.
class Field{
  constructor(ctx,m){
    this.ctx=ctx;this.matrix=m;
    this.width=ctx.canvas.width;this.height=ctx.canvas.height;this.scale=Math.hypot(m.a,m.b);
    this.step=Math.max(2,Math.ceil(Math.max(this.width,ctx.fullHeight||this.height)/720));
    this.nx=Math.ceil(this.width/this.step)+1;this.ny=Math.ceil(this.height/this.step)+1;
    this.dx=new Float32Array(this.nx*this.ny);this.dy=new Float32Array(this.dx.length);
    this.left=this.nx;this.top=this.ny;this.bottom=this.right=-1
  }
  // Radii and local shifts are in original photo pixels, even in rotated crops.
  zone(center,angle,rx,ry,moveX=0,moveY=0,squeezeX=0,squeezeY=0,mode='',power=1){
    if(!mode&&!moveX&&!moveY&&!squeezeX&&!squeezeY)return;
    if(!(rx>0&&ry>0))return;
    const {matrix:m,nx,ny,dx,dy,step,scale}=this;
    const origin=m.transformPoint(center),cos=Math.cos(angle),sin=Math.sin(angle);
    const ux=(m.a*cos+m.c*sin)/scale,uy=(m.b*cos+m.d*sin)/scale;
    const vx=(-m.a*sin+m.c*cos)/scale,vy=(-m.b*sin+m.d*cos)/scale;
    const radX=rx*scale,radY=ry*scale;
    const sx=Math.hypot(ux*radX,vx*radY),sy=Math.hypot(uy*radX,vy*radY);
    const x0=Math.max(0,Math.floor((origin.x-sx)/step)),x1=Math.min(nx-1,Math.ceil((origin.x+sx)/step));
    const y0=Math.max(0,Math.floor((origin.y-sy)/step)),y1=Math.min(ny-1,Math.ceil((origin.y+sy)/step));
    if(x0>x1||y0>y1)return;
    this.left=Math.min(this.left,x0);this.right=Math.max(this.right,x1);
    this.top=Math.min(this.top,y0);this.bottom=Math.max(this.bottom,y1);
    const mx=-moveX*scale,my=-moveY*scale;
    const kx=1/(radX*radX),ky=1/(radY*radY);
    if((mode==='lock'||mode==='unlock')&&!this.lock)this.lock=new Float32Array(dx.length);
    for(let j=y0;j<=y1;j++){
      const y=j*step-origin.y;
      for(let i=x0,id=j*nx+i;i<=x1;i++,id++){
        const x=i*step-origin.x;
        const a=x*ux+y*uy,b=x*vx+y*vy;
        const q=a*a*kx+b*b*ky;
        if(q>=1)continue;
        const w=(1-q)*(1-q)*power;
        if(mode==='lock'){this.lock[id]=Math.max(this.lock[id],Math.min(1,w*4));continue}
        if(mode==='unlock'){this.lock[id]*=1-Math.min(1,w*4);continue}
        if(mode==='restore'){dx[id]*=1-w;dy[id]*=1-w;continue}
        const fx=(mx+a*squeezeX)*w,fy=(my+b*squeezeY)*w;
        dx[id]+=fx*ux+fy*vx;dy[id]+=fx*uy+fy*vy
      }
    }
  }
  get empty(){return this.right<0}
  apply(mask=null,stabilize=false){
    if(this.empty)return;
    const {ctx,width:W,height:H,dx,dy,step,nx,ny}=this;
    let maxX=0,maxY=0;
    for(let i=0;i<dx.length;i++){
      if(this.lock){dx[i]*=1-this.lock[i];dy[i]*=1-this.lock[i]}
      maxX=Math.max(maxX,Math.abs(dx[i]));maxY=Math.max(maxY,Math.abs(dy[i]));
    }
    if(maxX+maxY<.01)return;
    if(stabilize)boundField(this);
    const patches=anchorBackground(this,mask);
    const coverage=this.coverage;
    const left=Math.max(0,this.left*step),top=Math.max(0,this.top*step);
    const right=Math.min(W,this.right*step+1),bottom=Math.min(H,this.bottom*step+1);
    const extra=patches?.size?step*15:2;
    const x0=Math.max(0,left-Math.ceil(maxX)-extra),y0=Math.max(0,top-Math.ceil(maxY)-extra);
    const w=Math.min(W,right+Math.ceil(maxX)+extra)-x0,h=Math.min(H,bottom+Math.ceil(maxY)+extra)-y0;
    if(right<=left||bottom<=top||w<1||h<1)return;
    const data=ctx.getImageData(x0,y0,w,h).data;
    const texture=patches?.size?matchTexture(patches,mask,step,data,x0,y0,w,h):null;
    const stripe=Math.max(1,Math.floor(480000/w));
    for(let start=top;start<bottom;start+=stripe){
      const end=Math.min(bottom,start+stripe);
      const img=ctx.createImageData(right-left,end-start),out=img.data;
      for(let y=start,pos=0;y<end;y++){
        const j=Math.min(ny-2,(y/step)|0),f=y/step-j;
        for(let i=this.left,from=left;from<right;i++,from+=step){
          const id=j*nx+Math.min(i,nx-2);
          let ddx=dx[id]*(1-f)+dx[id+nx]*f,ddy=dy[id]*(1-f)+dy[id+nx]*f;
          const ax=(dx[id+1]*(1-f)+dx[id+nx+1]*f-ddx)/step;
          const ay=(dy[id+1]*(1-f)+dy[id+nx+1]*f-ddy)/step;
          const last=Math.min(right,from+step);
          let opacity=1,fade=0;
          if(coverage){
            opacity=coverage[id]*(1-f)+coverage[id+nx]*f;
            fade=(coverage[id+1]*(1-f)+coverage[id+nx+1]*f-opacity)/step
          }
          for(let x=from;x<last;x++,pos+=4,ddx+=ax,ddy+=ay,opacity+=fade){
            const original=4*((y-y0)*w+x-x0);
            if(opacity<.0001||(!ddx&&!ddy)){
              out[pos]=data[original];out[pos+1]=data[original+1];
              out[pos+2]=data[original+2];out[pos+3]=data[original+3];continue
            }
            const px=Math.max(0,Math.min(w-1,x-x0+ddx)),py=Math.max(0,Math.min(h-1,y-y0+ddy));
            const u=px|0,v=py|0,s=px-u,t=py-v,base=4*(v*w+u),col=u===w-1?0:4,row=v===h-1?0:w*4;
            if(s===0&&t===0&&opacity>=.99999){
              out[pos]=data[base];out[pos+1]=data[base+1];out[pos+2]=data[base+2];out[pos+3]=data[base+3];continue
            }
            const p00=(1-t)*(1-s),p10=(1-t)*s,p01=t*(1-s),p11=t*s;
            const a=p00*data[base+3],b=p10*data[base+col+3],c=p01*data[base+row+3],d=p11*data[base+row+col+3];
            const fixed=data[original+3]*(1-opacity);
            const alpha=(a+b+c+d)*opacity+fixed;out[pos+3]=alpha;
            if(alpha>0)for(let ch=0;ch<3;ch++){
              const k=base+ch;
              out[pos+ch]=((a*data[k]+b*data[k+col]+c*data[k+row]+d*data[k+row+col])*opacity+fixed*data[original+ch])/alpha
            }
          }
        }
      }
      if(texture)blendTexture(texture,step,data,x0,y0,w,left,right,start,end,out);
      ctx.putImageData(img,left,start)
    }
  }
}
// Build one low-strain contour field on the measured jawline. The interior
// is tied to the eyes, nose and mouth; the outer ring is fixed. The separate
// similarity term scales the whole face, keeping glasses and features aligned.
function contourField(field,p,get,fit,W,angle){
  const tiny=get('small'),narrow=get('narrow'),tip=get('tip'),chin=get('chin'),lift=get('lift');
  const supports=[];
  for(const [sign,ids,side] of [
    [-1,[127,234,93,132,58,172,136,150,149,176,148],'L_'],
    [1,[356,454,323,361,288,397,365,379,378,400,377],'R_']
  ]){
    const vis=fit.sideScale[sign>0?1:0].weight;
    const read=k=>get(k,side)*vis;
    const slim=read('slim'),v=read('vface'),jaw=read('jaw'),cheek=read('cheek');
    const temple=read('temple'),jawLift=read('jawLift');
    const window=(t,c,s)=>Math.exp(-.5*((t-c)/s)**2);
    ids.forEach((id,i)=>{
      const t=i/(ids.length-1);
      const cheekBand=window(t,.19,.132),jawBand=window(t,.57,.148);
      const profile=(.031*slim*window(t,.43,.21)+.028*jaw*jawBand+
        .029*v*window(t,.65,.19)+.024*cheek*cheekBand+
        .026*narrow*vis*window(t,.28,.36)-.021*temple*window(t,0,.095)+
        .015*tip*window(t,.78,.12)+.010*lift*window(t,.43,.18));
      const ascent=.029*jawLift*jawBand+.017*lift*window(t,.38,.21)-.032*chin*window(t,1,.14);
      supports.push([id,sign*.052*Math.tanh(profile/.052),ascent,.205,1]);
    });
  }
  supports.push([152,0,-.046*chin,.203,1.4],[10,0,.044*get('forehead'),.33,1.1]);
  if(!tiny&&!supports.some(a=>a[1]||a[2]))return;
  // Keep expression, nose, mouth corners and the eye/glasses line from being squeezed.
  for(const id of [33,133,362,263,168,1,98,327,61,291,13,17,70,300,145,374]){
    supports.push([id,0,0,.19,2.35]);
  }
  const {matrix:m,scale,nx,ny,step,dx,dy}=field;
  const center=m.transformPoint(Pt.mix(p[10],p[152],.512));
  const co=Math.cos(angle),si=Math.sin(angle);
  const ux=(m.a*co+m.c*si)/scale,uy=(m.b*co+m.d*si)/scale;
  const vx=(-m.a*si+m.c*co)/scale,vy=(-m.b*si+m.d*co)/scale;
  const px=W*scale,r=px/step,cy=center.y/step,cx=center.x/step;
  if(r<9)return;
  const reach=r*1.03;
  const x0=Math.max(0,Math.floor(cx-reach)),x1=Math.min(nx-1,Math.ceil(cx+reach));
  const y0=Math.max(0,Math.floor(cy-reach)),y1=Math.min(ny-1,Math.ceil(cy+reach));
  if(x0>=x1||y0>=y1)return;
  field.left=Math.min(field.left,x0);field.right=Math.max(field.right,x1);
  field.top=Math.min(field.top,y0);field.bottom=Math.max(field.bottom,y1);
  const stride=x1-x0+1,n=stride*(y1-y0+1);
  const ax=new Float32Array(n),ay=new Float32Array(n),sum=new Float32Array(n);
  for(const [id,move,raise,radius,power] of supports){
    const pt=m.transformPoint(p[id]),a=pt.x/step,b=pt.y/step,k=r*radius;
    const ka=1/(k*k),left=Math.max(x0,Math.floor(a-k)),right=Math.min(x1,Math.ceil(a+k));
    const offset=move*(1-.52*fit.yaw*fit.yaw);
    for(let y=Math.max(y0,Math.floor(b-k));y<=Math.min(y1,Math.ceil(b+k));y++){
      const row=(y-y0)*stride-x0;
      for(let x=left;x<=right;x++){
        const u=1-((x-a)**2+(y-b)**2)*ka;
        if(u<=0)continue;
        const weight=u*u*u*power,j=row+x;
        ax[j]+=weight*offset;ay[j]+=weight*raise;sum[j]+=weight;
      }
    }
  }
  const shrink=tiny*.056/(1-.056*tiny);
  const ratio=limit(Pt.dist(p[10],p[152])/(2*W),.48,.74);
  for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
    const u=(x-cx)/r,v=(y-cy)/r,id=y*nx+x,j=(y-y0)*stride+x-x0;
    const t=Math.hypot((u*ux+v*uy)/.5,(u*vx+v*vy)/ratio);
    const fall=easeEdge((1.435-t)/.49);
    const k=fall/(sum[j]+.25);
    const sx=(u*shrink*fall+(ax[j]*ux+ay[j]*vx)*k);
    const sy=(v*shrink*fall+(ax[j]*uy+ay[j]*vy)*k);
    const mag=Math.hypot(sx,sy);
    if(mag<.00001)continue;
    const bound=px/(1+(mag/.078)**4)**.25;
    dx[id]+=sx*bound;dy[id]+=sy*bound;
  }
}
function shapeFace(field,p,values){
  const fit=FaceSurface.fit(p),yaw=Math.abs(fit.yaw),pose=p[0]?.pose;
  const span=Pt.dist(p[234],p[454]);
  const W=limit(Math.hypot(span,(p[454].z||0)-(p[234].z||0)),span,span*1.25);
  const roll=Pt.angle(p[33],p[263]),a=pose?roll+.54*Math.asin(Math.sin(Math.atan2(-pose[1],pose[0])-roll)):roll;
  const expression=values.freeExpression?0:1;
  const get=(key,side='')=>{
    const v=limit((values[side+key]??values[key]??0)/100,-1,1);
    return v*(.74+.26*Math.abs(v))
  };
  const at=(idx,x,y)=>Pt.offset(typeof idx==='number'?p[idx]:idx,a,x*W,y*W);
  const project=1-.45*yaw*yaw,vertical=1-.3*fit.pitch*fit.pitch;
  const z=(id,w,h,x=0,y=0,sx=0,sy=0)=>field.zone(typeof id==='number'?p[id]:id,a,w*W*project,h*W*vertical,
      x*W*project*.76,y*W*vertical*.76,.31*Math.tanh(sx/.38),.31*Math.tanh(sy/.38));
  const mid=(i,j)=>Pt.mix(p[i],p[j]);
  const lift=get('lift');
  const mouth=mid(13,14);
  contourField(field,p,get,fit,W,roll);
  z(at(10,0,-.19),.74,.46,0,-.075*get('crown'));
  // Balance facial thirds without uniformly scaling the entire head.
  z(10,.72,.58,0,-.057*get('upperThird'));
  z(168,.62,.36,0,.018*get('upperThird')-.023*get('middleThird'));
  z(2,.60,.45,0,.037*get('middleThird')-.019*get('lowerThird')-.011*get('philtrum'));
  z(mouth,.50,.32,0,.024*get('philtrum')+.025*get('middleThird')+.010*get('lowerThird'));
  z(152,.62,.44,0,.060*get('lowerThird'));
  z(4,.247,.31,0,.05*get('noseY'),get('nose')*.27,get('nose')*.093);
  z(6,.145,.246,0,0,get('bridge')*.36);
  z(168,.126,.135,0,0,get('noseRoot')*.37);
  z(1,.122,.105,-fit.yaw*.017*get('noseTip'),0,get('noseTip')*.32,get('noseTip')*.29);
  const lipSafety=1-expression*limit(.43*fit.jaw+.18*fit.smile,0,.55);
  z(mouth,.345,.228,0,.046*get('lipY'),-.222*get('mouth')-.202*get('lipW'),-.217*get('mouth')*lipSafety);
  z(mid(0,13),.232,.077,0,-.013*get('upper')*lipSafety,0,-.27*get('upper')*lipSafety);
  z(mid(14,17),.225,.084,0,.013*get('lower')*lipSafety,0,-.27*get('lower')*lipSafety);
  for(const right of [false,true]){
    const side=fit.sideScale[Number(right)],sign=right?1:-1;
    const eyeSafety=1-expression*limit(side.blink*.80+side.squint*.18,0,.85);
    const read=key=>get(key,right?'R_':'L_')*side.weight;
    const [jaw,apple,outer,inner,iris,lid,edge,brow,browOut,wing]=right?
      [397,425,263,362,473,374,291,334,300,327]:
      [172,205,33,133,468,145,61,105,70,98];
    z(apple,.285,.27,sign*.018*read('apple'),-.055*read('apple')-.032*lift);
    z(mid(apple,jaw),.285,.27,sign*.023*read('faceLift'),-.062*read('faceLift')-.026*lift);
    const eye=mid(outer,inner),width=limit(Pt.dist(p[outer],p[inner])/(W*project),.085,.32);
    z(eye,.217,.143,sign*.011*get('fiveEyes'),0,-.195*get('fiveEyes'));
    z(eye,width*1.04,width*.76,sign*.033*read('eyeGap'),-.035*read('eyeY'),
       -.27*read('eyes')-.214*read('eyeW'),(-.26*read('eyes')-.345*read('eyeH'))*eyeSafety);
    z(outer,width*.63,width*.52,sign*(.014*read('tilt')+.026*read('outerX')),-.036*read('tilt')-.044*read('eyeLift')-.016*lift);
    z(inner,width*.45,width*.39,-sign*.024*read('corner'));
    z(lid,width*.67,width*.32,0,.017*read('lowerEye')*eyeSafety);
    z(iris,width*.34,width*.34,0,0,-.295*read('pupil')*eyeSafety,-.295*read('pupil')*eyeSafety);
    z(brow,.22,.094,sign*.035*read('browD'),-.036*read('browY'),-.245*read('browW'),-.425*read('browH'));
    z(browOut,.14,.087,0,-.029*read('browT'));
    z(right?334:105,.087,.076,0,-.018*read('browPeak'));
    z(wing,.10,.115,-sign*.022*read('noseW'));
    z(edge,.13,.137,sign*.008*read('smile'),(-.031*read('smile')-.034*read('mouthLift')-.012*lift)*(1-expression*side.smile*.49))
  }
}
function shapeBody(field,p,v){
  const amount=key=>(v[key]||0)/100;
  const shoulders=Pt.mix(p[11],p[12]),hips=Pt.mix(p[23],p[24]);
  const angle=Pt.angle(shoulders,hips)-Math.PI/2;
  const torso=Pt.dist(shoulders,hips),sw=limit(Pt.dist(p[11],p[12]),torso*.44,torso*1.15);
  if(sw<10||torso<15)return;
  const area=(a,w,h,sx,sy=0,up=0)=>field.zone(a,angle,w*sw,h*torso,0,-up*torso,sx,sy);
  const whole=amount('body'),leg=amount('leg'),arms=amount('arm');
  area(Pt.mix(shoulders,hips,.60),1.15,1.17,.175*whole);
  area(Pt.mix(shoulders,hips,.56),.71,.506,.345*amount('waist'));
  area(hips,.94,.50,-.228*amount('hip')+.077*whole);
  area(Pt.mix(shoulders,hips,.67),.91,.52,0,0,amount('waistline')*.070);
  if(p[0].v>.42)area(Pt.mix(p[0],shoulders,.76),.35,.22,.29*amount('neck'));
  area(shoulders,1.06,.47,-.186*amount('shoulder'));
  if(p[0].v>.38)area(p[0],.69,.60,.16*amount('head'),.16*amount('head'));
  function limb(a,b,width,power){
    if(!power||Math.min(a.v,b.v)<.25)return;
    const length=Pt.dist(a,b);
    if(length<sw*.12)return;
    field.zone(Pt.mix(a,b),Pt.angle(a,b)-Math.PI/2,width*sw,length*.93,0,0,power,0)
  }
  for(const id of [0,1]){
    const upper=p[11+id],elbow=p[13+id],hand=p[15+id],hip=p[23+id],knee=p[25+id],heel=p[27+id];
    area(upper,.35,.35,0,0,amount('square')*.068);
    limb(upper,elbow,.28,.385*arms+.087*whole+.29*amount('upperArm'));limb(elbow,hand,.20,.267*arms+.073*whole+.275*amount('forearm'));
    limb(hip,knee,.40,.298*leg+.11*whole+.255*amount('thigh'));
    if(knee.v>.35)field.zone(knee,Pt.angle(hip,knee)-Math.PI/2,sw*.245,sw*.475,0,0,.235*amount('knee'));
    if(heel.v>.35)field.zone(Pt.mix(knee,heel,.86),Pt.angle(knee,heel)-Math.PI/2,sw*.23,sw*.398,0,0,.30*amount('ankle'));
    limb(knee,heel,.33,.236*leg+.095*whole+.248*amount('calf'));
    if(heel.v<.22||knee.v<.25)continue;
    const length=Pt.dist(hip,heel),axis=Pt.angle(hip,heel)-Math.PI/2,t=amount('longLeg');
    field.zone(Pt.mix(hip,knee,.22),axis,sw*.56,length*.55,0,-length*.032*t);
    field.zone(Pt.mix(knee,heel,.68),axis,sw*.5,length*.60,0,length*.039*t)
  }
}
function manualShape(field,operation,img){
  const {x,y,areaW,areaH,strength,kind}=operation;
  const rx=areaW*img.width/200,ry=areaH*img.height/200;
  const a=(operation.turn||0)*Math.PI/2,k=strength/100;
  const width=operation.turn%2?ry:rx,height=operation.turn%2?rx:ry;
  if(kind==='瘦身')field.zone({x,y},a,width,height,0,0,.5*k,0);
  else field.zone({x,y},a,width,height,0,0,0,-.43*k)
}
function liquify(field,mark){
  const {points,mode,radius:r}=mark,amount=mark.power/100;
  if(!points.length)return;
  if(mode==='推拉'){
    const maxDistance=r*.23;
    for(let i=1;i<points.length;i++){
      const [x,y]=points[i-1],[x2,y2]=points[i];
      const dx=x2-x,dy=y2-y,steps=Math.min(64,Math.max(1,Math.ceil(Math.hypot(dx,dy)/maxDistance)));
      for(let j=0;j<steps;j++){
        const t=(j+.64)/steps;
        field.zone({x:x+t*dx,y:y+t*dy},0,r,r,dx/steps*amount*.78,dy/steps*amount*.78)
      }
    }
  }else{
    let last=null;
    for(const [x,y] of points){
      if(last&&Math.hypot(x-last.x,y-last.y)<r*.15)continue;
      const at=last={x,y};
      const tool={'保护':'lock','解除保护':'unlock','还原':'restore'}[mode];
      if(tool)field.zone(at,0,r,r,0,0,0,0,tool,mode==='还原'?amount:1);
      else{
        const k=amount*(mode==='膨胀'?-.38:.48)*(points.length>2?.52:1);
        field.zone(at,0,r,r,0,0,k,k)
      }
    }
  }
}
// The mask is sampled on the same lattice as the inverse warp. Positive
// distance means background, measured in lattice spacings. Cache two working
// sizes (drag and settled preview), keyed by the actual mask and crop matrix.
const silhouetteCache=new WeakMap();
class Silhouette{
  static project(field,mask,img){
    if(!mask)return null;
    const {nx,ny,step,matrix:m}=field;
    const key=[nx,ny,step,m.a,m.b,m.c,m.d,m.e,m.f,img.width,img.height].join(',');
    let entries=silhouetteCache.get(mask);
    const hit=entries?.find(p=>p.key===key);
    if(hit)return hit;
    const c=makeCanvas();c.width=nx;c.height=ny;
    const ctx=c.getContext('2d',{willReadFrequently:true});
    // A lattice vertex is the center of an output pixel, not its corner.
    ctx.setTransform(m.a/step,m.b/step,m.c/step,m.d/step,(m.e+.5)/step+.5,(m.f+.5)/step+.5);
    ctx.drawImage(mask,0,0,img.width,img.height);
    const alpha=ctx.getImageData(0,0,nx,ny).data;
    c.width=1;
    const map=new Silhouette(nx,ny,alpha);map.key=key;
    if(!entries){entries=[];silhouetteCache.set(mask,entries)}
    entries.unshift(map);entries.length=Math.min(2,entries.length);
    return map
  }
  constructor(w,h,alpha){
    this.w=w;this.h=h;
    const d=this.d=new Float32Array(w*h),sign=new Int8Array(d.length);
    let count=0;
    for(let i=0;i<d.length;i++){
      sign[i]=alpha[4*i+3]>=92?-1:1;
      if(sign[i]<0)count++;
      d[i]=4096;
    }
    this.hasSubject=count>0;this.hasBackground=count<d.length;
    if(!count||!this.hasBackground){d.fill(count?-4096:4096);return}
    // Two chamfer sweeps with implicit half-pixel contour.
    for(let pass=1;pass>=-1;pass-=2){
      const row=pass*w;
      for(let y=pass>0?0:h-1;y>=0&&y<h;y+=pass){
        const prev=y!== (pass>0?0:h-1);
        for(let x=pass>0?0:w-1,i=y*w+x;x>=0&&x<w;x+=pass,i+=pass){
          const side=x!== (pass>0?0:w-1),other=x!== (pass>0?w-1:0);
          let best=d[i];
          if(side)best=Math.min(best,sign[i]!==sign[i-pass] ? .5 : d[i-pass]+1);
          if(prev){
            best=Math.min(best,sign[i]!==sign[i-row] ? .5 : d[i-row]+1);
            if(side)best=Math.min(best,sign[i]!==sign[i-row-pass] ? .707 : d[i-row-pass]+1.414);
            if(other)best=Math.min(best,sign[i]!==sign[i-row+pass] ? .707 : d[i-row+pass]+1.414)
          }
          d[i]=best
        }
      }
    }
    for(let i=0;i<d.length;i++)d[i]*=sign[i]
  }
  at(x,y){
    const {w,h,d}=this;
    x=Math.min(w-1.00001,Math.max(0,x));y=Math.min(h-1.00001,Math.max(0,y));
    const u=x|0,v=y|0,t=x-u,f=y-v,k=v*w+u;
    return (1-f)*(d[k]+t*(d[k+1]-d[k]))+f*(d[k+w]+t*(d[k+w+1]-d[k+w]))
  }
  static unite(maps){
    const valid=maps.filter(m=>m?.hasSubject);
    if(valid.length<2)return valid[0];
    const out=Object.create(Silhouette.prototype);
    out.w=valid[0].w;out.h=valid[0].h;
    out.d=valid[0].d.slice();out.hasSubject=true;
    for(const v of valid.slice(1)){
      for(let k=0;k<out.d.length;k++)out.d[k]=Math.min(out.d[k],v.d[k])
    }
    out.hasBackground=out.d.some(v=>v>0);
    return out
  }
}
function easeEdge(x){
  x=Math.max(0,Math.min(1,x));return x*x*(3-2*x)
}
// Strong, repeated pushes can fold the inverse map back over itself. In
// that case treat the combined field as a velocity and integrate it by
// scaling and squaring. Exact zero pins remain fixed through composition.
function boundField(field){
  const {dx,dy,step,nx,ny,left,top,right,bottom}=field;
  let minDet=1,maxSlope=0;
  for(let j=Math.max(1,top);j<=bottom;j++){
    for(let k=j*nx+Math.max(1,left);k<=j*nx+right;k++){
      const u=(dx[k]-dx[k-1])/step,v=(dy[k]-dy[k-1])/step;
      const a=(dx[k]-dx[k-nx])/step,b=(dy[k]-dy[k-nx])/step;
      minDet=Math.min(minDet,(1+u)*(1+b)-v*a);
      maxSlope=Math.max(maxSlope,Math.abs(u)+Math.abs(a),Math.abs(v)+Math.abs(b))
    }
  }
  if(minDet>=.24)return;
  const strength=easeEdge((.24-minDet)/.19);
  const levels=Math.max(2,Math.min(7,Math.ceil(Math.log2(Math.max(1,maxSlope)*2.5))));
  const scale=(1<<levels)*step;
  let u=new Float32Array(dx.length),v=new Float32Array(dx.length);
  let a=new Float32Array(dx.length),b=new Float32Array(dx.length);
  for(let k=0;k<dx.length;k++){u[k]=dx[k]/scale;v[k]=dy[k]/scale}
  for(let n=0;n<levels;n++){
    for(let j=top;j<=bottom;j++){
      for(let i=left,k=j*nx+i;i<=right;i++,k++){
        if(!u[k]&&!v[k]){a[k]=b[k]=0;continue}
        const x=limit(i+u[k],0,nx-1.00001),y=limit(j+v[k],0,ny-1.00001);
        const col=x|0,row=y|0,l=col+row*nx;
        const f=x-col,g=y-row;
        const ul=(1-f)*(1-g),ur=f*(1-g),ll=(1-f)*g,lr=f*g;
        a[k]=u[k]+u[l]*ul+u[l+1]*ur+u[l+nx]*ll+u[l+nx+1]*lr;
        b[k]=v[k]+v[l]*ul+v[l+1]*ur+v[l+nx]*ll+v[l+nx+1]*lr
      }
    }
    const tmpX=u,tmpY=v;u=a;v=b;a=tmpX;b=tmpY
  }
  for(let i=0;i<dx.length;i++){
    dx[i]+=(u[i]*step-dx[i])*strength;dy[i]+=(v[i]*step-dy[i])*strength
  }
}
// A shrinking outline reveals a strip for which there is no original
// background. Find a nearby donor on the visible side of the silhouette.
// Prefer an axis-aligned extension for straight rails and door frames.
function boundaryDonor(mask,x,y,dx,dy,old,moved,gap){
  const need=gap-old;
  const xFirst=Math.abs(dx)>=Math.abs(dy);
  for(let i=0;i<2;i++){
    const horizontal=i===0?xFirst:!xFirst;
    const reach=Math.abs(horizontal?dx:dy);
    if(reach<need*.82)continue;
    const sx=horizontal?Math.sign(dx):0,sy=horizontal?0:Math.sign(dy);
    let dist=Math.max(.05,need);
    for(let n=0;n<4&&dist<=reach+.3;n++){
      const val=mask.at(x+sx*dist,y+sy*dist);
      if(val>=gap-.12)return [sx*dist,sy*dist];
      dist+=Math.max(.18,gap-val)
    }
  }
  let t=limit(need/(moved-old),0,1),hi=1,lo=0;
  for(let k=0;k<5;k++){
    const val=mask.at(x+dx*t,y+dy*t);
    if(val>=gap-.11)hi=t;else lo=t;
    if(Math.abs(val-gap)<.11)break;
    t=(hi+lo)*.5
  }
  return [dx*hi,dy*hi]
}
function anchorBackground(field,mask){
  if(!mask?.hasSubject||!mask.hasBackground||field.empty)return;
  const {dx,dy,nx,step,left,right,top,bottom}=field;
  const mix=field.coverage=new Float32Array(dx.length),patches=new Map();
  // The narrow moving rim keeps fractional hair and antialiased clothing.
  const rim=Math.max(.20,Math.min(.94,Math.min(nx,field.ny)*.00172));
  const width=.82,gap=rim+.72;
  for(let y=top;y<=bottom;y++){
    for(let x=left,j=y*nx+x;x<=right;x++,j++){
      const u=dx[j]/step,v=dy[j]/step;
      if(!u&&!v){mix[j]=mask.d[j]<rim?1:0;continue}
      const old=mask.d[j],moved=mask.at(x+u,y+v);
      const near=Math.min(old,moved);
      if(near>=rim+width){dx[j]=dy[j]=0;continue}
      mix[j]=near<=rim?1:easeEdge((rim+width-near)/width);
      if(moved<=gap||old>=gap)continue;
      const [ax,ay]=boundaryDonor(mask,x,y,u,v,old,moved,gap);
      const fade=easeEdge((moved-gap)/1.24);
      dx[j]+=(ax*step-dx[j])*fade;dy[j]+=(ay*step-dy[j])*fade;
      const weight=easeEdge(moved-gap)*easeEdge(gap-old);
      if(weight<=.01)continue;
      const horizontal=Math.abs(ax)>Math.abs(ay);
      const sx=horizontal?Math.sign(ax):0,sy=horizontal?0:Math.sign(ay);
      if(!sx&&!sy)continue;
      const key=((y>>3)*nx+(x>>3))*4+(sx?1+sx:2+sy);
      let patch=patches.get(key);
      if(!patch){patch={nodes:[],sx,sy,depth:0};patches.set(key,patch)}
      patch.nodes.push({x,y,weight,ax,ay});
      patch.depth=Math.max(patch.depth,Math.abs(ax)+Math.abs(ay))
    }
  }
  return patches
}
// Look along the direction in which the edge receded. Each block uses one
// translation so horizontal rails and vertical seams stay in phase. Test
// the donor against the visible background along the entire patch boundary.
function matchTexture(patches,mask,step,data,x0,y0,w,h){
  const texture=[];
  for(const {nodes,sx,sy,depth} of patches.values()){
    if(nodes.length<2)continue;
    const anchors=[],seen=new Set(),stride=sx+sy*w;
    for(const n of nodes){
      const line=sx?n.y:n.x;
      if(seen.has(line))continue;
      seen.add(line);
      const x=Math.round((n.x+n.ax)*step)-x0,y=Math.round((n.y+n.ay)*step)-y0;
      for(let i=0;i<step*4;i+=Math.max(1,step>>1)){
        const xx=x+sx*i,yy=y+sy*i;
        if(xx>=0&&xx<w&&yy>=0&&yy<h)anchors.push((yy*w+xx)*4)
      }
    }
    if(anchors.length<4)continue;
    const start=Math.max(3,Math.ceil((depth+.5)*step));
    let best=Infinity,shift=0;
    for(let offset=start;offset<=start+step*11;offset+=Math.max(1,step>>2)){
      let ok=true;
      for(const n of nodes){
        const x=n.x*step+sx*offset,y=n.y*step+sy*offset;
        if(x-x0<step||x-x0>=w-step||y-y0<step||y-y0>=h-step||
           mask.at(x/step,y/step)<1.18){ok=false;break}
      }
      if(!ok)continue;
      const delta=offset*stride*4;
      let sum=0;
      for(const i of anchors){
        const j=i+delta;
        if(j<0||j>=data.length||data[j+3]<245||
           (sx&&Math.abs((i>>2)%w-(j>>2)%w)!==offset)||
           mask.at((((j>>2)%w)+x0)/step,(((j>>2)/w|0)+y0)/step)<1.15){ok=false;break}
        sum+=Math.abs(data[i]-data[j])+Math.abs(data[i+1]-data[j+1])+Math.abs(data[i+2]-data[j+2]);
        if(sum/anchors.length>best){ok=false;break}
      }
      const score=sum/anchors.length+.075*(offset-start)/step;
      if(ok&&score<best){best=score;shift=delta}
      if(best<.015)break
    }
    if(!shift||best>115)continue;
    const confidence=easeEdge((115-best)/77);
    for(const n of nodes)texture.push({x:n.x*step,y:n.y*step,amount:n.weight*confidence,shift})
  }
  return texture
}
function blendTexture(texture,step,data,x0,y0,w,left,right,start,end,out){
  for(const node of texture){
    if(node.y+step<=start||node.y-step>=end)continue;
    const col=Math.max(left,node.x-step+1),stop=Math.min(right,node.x+step);
    for(let y=Math.max(start,node.y-step+1);y<Math.min(end,node.y+step);y++){
      const k=node.amount*(1-Math.abs(y-node.y)/step);
      let dst=((y-start)*(right-left)+col-left)*4;
      let src=((y-y0)*w+col-x0)*4+node.shift;
      for(let x=col;x<stop;x++,src+=4,dst+=4){
        if(data[src+3]!==255||out[dst+3]!==255)continue;
        const a=k*(1-Math.abs(x-node.x)/step);
        for(let i=0;i<3;i++)out[dst+i]+=(data[src+i]-out[dst+i])*a
      }
    }
  }
}
function addIsolatedBody(field,own,others,shape,poses=[]){
  const {dx,dy,left,top,bottom,right,nx}=shape;
  field.left=Math.min(field.left,left);field.top=Math.min(field.top,top);
  field.right=Math.max(field.right,right);field.bottom=Math.max(field.bottom,bottom);
  const ownIndex=others.indexOf(own),centers=poses.map(body=>{
    const p=body.points,c=field.matrix.transformPoint(Pt.center(p,11,12,23,24));
    return {x:c.x/field.step,y:c.y/field.step}
  });
  const self=centers[ownIndex];
  const merged=others.map((other,i)=>{
    if(!self||!other||other===own)return false;
    const p=centers[i];
    return other.at(self.x,self.y)<-2&&own?.at(p.x,p.y)<-2
  });
  for(let y=top;y<=bottom;y++){
    for(let j=y*nx+left;j<=y*nx+right;j++){
      if(!dx[j]&&!dy[j])continue;
      let weight=1;
      for(let i=0;i<others.length;i++){
        const other=others[i];
        if(!other?.hasSubject||other===own)continue;
        const dist=other.d[j];
        if(dist>=2)continue;
        if(merged[i]){
          const q=centers[i],x=j%nx;
          const diff=Math.hypot(q.x-x,q.y-y)-Math.hypot(self.x-x,self.y-y);
          weight=Math.min(weight,easeEdge(diff/Math.max(2,Pt.dist(q,self)*.18)))
        }else weight=Math.min(weight,easeEdge((dist+.5)/2.5))
      }
      field.dx[j]+=dx[j]*weight;field.dy[j]+=dy[j]*weight
    }
  }
}
function addIsolatedFace(field,faces,target,v){
  // Separate nearby heads even if a full portrait matte merges them.
  const other=faces.filter(f=>f!==target);
  if(!other.length){shapeFace(field,target,v);return}
  const f=new Field(field.ctx,field.matrix);shapeFace(f,target,v);
  if(f.empty)return;
  const {left,right,top,bottom,dx,dy,nx,step,matrix:m}=f;
  const centers=other.map(p=>{
    const c=m.transformPoint(Pt.mix(p[10],p[152]));
    return {x:c.x/step,y:c.y/step,r:Math.max(1,Pt.dist(p[234],p[454])*f.scale/step)}
  });
  for(let y=top;y<=bottom;y++)for(let x=left,j=y*nx+x;x<=right;x++,j++){
    if(!dx[j]&&!dy[j])continue;
    for(const c of centers){
      const a=(x-c.x)/c.r,b=(y-c.y)/(c.r*1.25),w=easeEdge((a*a+b*b-.29)/.20);
      dx[j]*=w;dy[j]*=w
    }
  }
  addIsolatedBody(field,null,[],f)
}

function deform(c,img,s,analysis,m){
  if(!s.warps.length&&!s.regions.length&&!Object.keys(s.faces).length&&!Object.keys(s.bodies).length)return;
  const f=new Field(c,m),bodies=analysis.bodies||[],faces=analysis.faces||[];
  const project=mask=>Silhouette.project(f,mask,img);
  let bodyMaps=null;
  for(const [index,value] of Object.entries(s.bodies)){
    const b=bodies[index];
    if(!b||!hasValues(value))continue;
    if(s.protect&&bodies.length>1){
      bodyMaps??=bodies.map(b=>project(b.mask));
      const isolated=new Field(c,m);shapeBody(isolated,b.points,value);
      addIsolatedBody(f,bodyMaps[index],bodyMaps,isolated,bodies)
    }else shapeBody(f,b.points,value)
  }
  for(const [index,value] of Object.entries(s.faces)){
    const face=faces[index];if(!face||!hasValues(value))continue;
    if(s.protect)addIsolatedFace(f,faces,face,value);
    else shapeFace(f,face,value)
  }
  for(const region of s.regions)if(region?.strength)manualShape(f,region,img);
  for(const mark of s.warps)liquify(f,mark);
  if(f.empty)return;
  let mask=null;
  // With cutout enabled, the transparent source is already isolated. Its
  // alpha must travel with the warp, never be mixed with its old silhouette.
  if(s.protect&&!s.cut){
    mask=project(s.fineProtect&&analysis.hair?analysis.hair:analysis.mask);
    if(!mask?.hasSubject)mask=Silhouette.unite(bodyMaps||bodies.map(b=>project(b.mask)))
  }
  f.apply(mask,s.protect&&(s.warps.length>0||Object.keys(s.bodies).length>0||Object.keys(s.faces).length>0))
}
