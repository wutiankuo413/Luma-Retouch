'use strict';
// Each adjustment has a stable internal key; labels are shared by the menu and undo history.
const GROUPS={
  HSL:Object.fromEntries(['red','orange','yellow','green','cyan','blue','purple','pink'].map(k=>[k,[['h','色相',-100],['s','饱和度',-100],['l','明度',-100]]])),
  '曲线':{all:[],red:[],green:[],blue:[]},
  '局部调节':{'画笔':[],'橡皮擦':[],'径向':[],'渐变':[],'移动':[]},
  '自动美颜':{
    '美颜':[
      ['beauty','一键美颜'],['even','匀肤'],['smooth','磨皮'],['texture','皮肤肌理',-100],['white','美白'],['rosy','红润',-100],['bright','亮眼'],['teeth','美牙'],['blemish','祛痘'],['shadowEye','黑眼圈'],['nasolabial','法令纹']
    ],
    '肤色':[['tone','肤色',-100],['natural','自然提亮'],['matte','去油光'],['blush','腮红'],['lipTone','唇色',-100],['sculpt','立体']],
    '质感':[['silk','细腻磨皮'],['pore','毛孔细节',-100],['redness','淡化泛红'],['underTone','淡化暗沉'],['freckle','淡斑']],
    '光影':[['fillKey','正面补光',-100],['sideKey','侧光方向',-100],['topKey','顶光强度',-100],['relief','骨相明暗',-100]]
  },
  '面部重塑':{
    '脸型':[['slim','瘦脸',-100],['small','小脸',-100],['narrow','窄脸',-100],['vface','V脸',-100],['jaw','下颌角',-100],['cheek','颧骨',-100],['temple','太阳穴',-100],['chin','下巴',-100],['tip','尖下巴',-100],['forehead','额头',-100],['crown','颅顶',-100]],
    '眼睛':[['eyes','眼睛大小',-100],['eyeH','眼高',-100],['eyeW','眼宽',-100],['eyeGap','眼距',-100],['eyeY','眼睛位置',-100],['tilt','眼尾',-100],['outerX','外眼角',-100],['corner','开眼角',-100],['pupil','瞳孔',-100],['lowerEye','下眼睑',-100]],
    '鼻子':[['nose','瘦鼻',-100],['noseW','鼻翼',-100],['bridge','鼻梁',-100],['noseRoot','山根',-100],['noseTip','鼻头',-100],['noseY','鼻子位置',-100]],
    '嘴巴':[['mouth','嘴巴大小',-100],['lipW','嘴宽',-100],['upper','上唇',-100],['lower','下唇',-100],['smile','嘴角',-100],['lipY','嘴巴位置',-100]],
    '眉毛':[['browY','眉毛高度',-100],['browW','眉长',-100],['browH','眉粗',-100],['browD','眉距',-100],['browT','眉尾',-100],['browPeak','眉峰',-100]],
    '比例':[['upperThird','上庭',-100],['middleThird','中庭',-100],['lowerThird','下庭',-100],['philtrum','人中',-100],['fiveEyes','五眼',-100]]
  },
  '面部提拉':{'提拉':[['lift','整体提拉'],['eyeLift','眼尾提拉'],['apple','苹果肌'],['faceLift','脸颊提拉'],['jawLift','下颌线'],['mouthLift','嘴角上扬']]},
  '自动美体':{
    '美体':[['body','瘦身',-100],['waist','瘦腰',-100],['longLeg','长腿',-100],['leg','瘦腿',-100],['arm','瘦手臂',-100],['shoulder','肩宽',-100],['square','直角肩',-100],['hip','胯宽',-100],['calf','小腿',-100],['head','小头',-100]],
    '精调':[['waistline','腰线高度',-100],['upperArm','上臂',-100],['forearm','前臂',-100],['thigh','大腿',-100],['knee','膝部',-100],['ankle','脚踝',-100],['neck','颈部',-100]]
  },
  '瘦脸瘦身':{
    '推拉':[['size','大小',2],['power','力度',1]],
    '膨胀':[['size','大小',2],['power','力度',1]],
    '缩小':[['size','大小',2],['power','力度',1]],
    '还原':[['size','大小',2],['power','力度',1]],
    '保护':[['size','大小',2]],'解除保护':[['size','大小',2]]
  },
  '手动美体':{
    '瘦身':[['strength','宽度',-100],['areaW','范围宽度',5],['areaH','范围高度',5]],
    '长腿':[['strength','拉伸',-100],['areaW','范围宽度',5],['areaH','范围高度',5]]
  },
  '手动美颜':{
    '祛痘':[['size','大小',1]],'磨皮':[['size','大小',1],['power','力度',1]],
    '亮眼':[['size','大小',1],['power','力度',1]],'美白':[['size','大小',1],['power','力度',1]],
    '淡化':[['size','大小',1],['power','力度',1]]
  },
  '消除笔':{'涂抹':[['size','大小',1]],'框选':[],'橡皮擦':[['size','大小',1]],'修复':[['size','大小',1]]},
  '马赛克':{'方格':[['size','大小',1]],'模糊':[['size','大小',1]],'涂黑':[['size','大小',1]]},
  '抠图':{'智能抠图':[['feather','羽化'],['edge','边缘缩放',-100]],'发丝精抠':[['feather','羽化'],['edge','边缘缩放',-100],['despill','去杂色']],'保留':[['size','大小',1],['power','力度',1]],'擦除':[['size','大小',1],['power','力度',1]],'背景':[]},
  '背景虚化':{'虚化':[['blurBG','虚化程度'],['feather','羽化']]},
  '构图':{'裁剪':[['zoom','放大'],['x','水平位置',-100],['y','垂直位置',-100]],'旋转':[]},
  '调节':{'调节':[
    ['lux','光感',-100],['light','亮度',-100],['contrast','对比度',-100],['sat','饱和度',-100],['vibrance','自然饱和度',-100],['structure','结构',-100],['sharp','锐化'],['high','高光',-100],['shadow','阴影',-100],['temp','色温',-100],['tint','色调',-100],['fade','褪色'],['vignette','暗角'],['grain','颗粒']
  ]},
  '滤镜':{'全部':[['amount','滤镜强度']]},
  '美妆':{'妆容':[['lipTone','唇色',-100],['blush','腮红'],['sculpt','立体'],['bright','亮眼'],['browColor','眉色',-100],['liner','眼线']]},
  '文字':{'文字':[['fontSize','大小',1],['opacity','不透明度'],['angle','旋转',-100]]}
};
const isFaceTool=t=>['自动美颜','面部重塑','面部提拉','美妆'].includes(t);
const SIDED=new Set(['slim','vface','jaw','cheek','temple','eyes','eyeH','eyeW','eyeGap','eyeY','tilt','outerX','corner','pupil','lowerEye','noseW','smile','browY','browW','browH','browD','browT','browPeak','eyeLift','apple','faceLift','jawLift','mouthLift']);
const GROUP_DEFAULTS={size:16,power:55,areaW:55,areaH:42,strength:0,fontSize:9,opacity:100,angle:0,soft:50};
const menu={
  推荐:[],光比:[],风景:[],
  '人像':['自动美颜','面部重塑','瘦脸瘦身','自动美体','面部提拉','手动美颜','美妆','手动美体','抠图','消除笔'],
  '调节':['构图','曲线','HSL','局部调节',...GROUPS.调节.调节.map(item=>item[1])],
  '滤镜':[],
  '编辑':['消除笔','抠图','马赛克','构图','背景虚化','文字','导入图片'],
  '特效':['背景虚化','马赛克','颗粒','暗角','褪色','抠图'],
  '文字':['添加文字'],
  '背景':['智能抠图','换背景','背景虚化']
};
const shortcuts=['自动美颜','面部重塑','瘦脸瘦身','自动美体','智能消除','发丝精抠','面部提拉','构图'];
const swatches=['transparent','#ffffff','#17181a','#84a7ed','#e74444','#f4c2d0','#e4efcd','#edd8bc','#e6ddfa','#b1d8dc'];
const controls=list=>Object.values(list).flat();
const adjNames=Object.fromEntries(GROUPS.调节.调节.map(([k,v])=>[v,k]));
const hasValues=obj=>!!obj&&Object.values(obj).some(x=>typeof x==='number'&&x!==0);
