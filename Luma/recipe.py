"""All user-visible settings for one non-destructive edit, independent of the GUI."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field

# A leading minus indicates a bipolar control. The labels are also used in history.
FACE = [
    (
        "皮肤精修",
        "ai:AI光影修肤 blemish:AI祛斑祛痘 smooth:质感磨皮 even:中性灰平整 -texture:纹理保留 keepMarks:保留痣雀斑 refine:分区提质",
    ),
    (
        "瑕疵细调",
        "under:淡黑眼圈 eyeBag:淡化眼袋 shine:祛油光 folds:淡法令纹 browLines:淡抬头纹 red:减轻泛红",
    ),
    ("肤色与立体感", "uniform:均匀肤色 -light:面部补光 -pink:红润 -skinTemp:肤色冷暖 contour:光影立体"),
]
FEATURES = [
    ("眼睛与牙齿", "eyes:眼神光 whites:眼白净化 iris:瞳孔清晰 teeth:牙齿美白"),
    ("轻妆", "-lip:唇色 -lipHue:唇色冷暖 lipGlow:唇部光泽 blush:腮红 brow:眉色 liner:眼线 shadow:眼影"),
    (
        "面部轮廓",
        "-slim:瘦脸 -small:小脸 -narrow:窄脸 -jaw:下颌宽度 -chin:下巴长度 -cheek:颧骨宽度 -forehead:发际线",
    ),
    (
        "五官重塑",
        "-bigger:眼睛大小 -spacing:眼间距 -eyeTilt:眼尾上扬 -nose:鼻翼宽度 -noseLen:鼻子长度 -smile:微笑 -lipSize:嘴唇大小",
    ),
]
BODY = [
    (
        "头发",
        "hairDetail:发丝质感 -hairShine:头发明暗 -hairWarm:发色冷暖 -hairTint:发色色调 hairBlack:黑发增强",
    ),
    ("身体皮肤", "bodySmooth:身体磨皮 neck:统一脸颈肤色 -bodyLight:身体补光 -bodyTemp:身体冷暖"),
    (
        "体态微调",
        "-headSize:头部大小 -shoulder:肩宽 -waist:收腰 -hips:胯宽 -arms:瘦手臂 -legs:瘦腿 -legLength:长腿",
    ),
]
COLOR = [
    ("光影", "-exposure:曝光 -contrast:对比度 -high:高光 -low:阴影 -white:白色色阶 -black:黑色色阶"),
    ("白平衡与色彩", "-warm:色温 -tint:色调 -sat:饱和度 -vibrance:自然饱和度"),
    ("细节", "denoise:降噪 -clarity:清晰度 sharp:锐化 fade:褪色 vignette:暗角 grain:胶片颗粒"),
    ("色调分离", "-shadowsHue:暗部冷暖 -lightsHue:亮部冷暖"),
]
ENVIRONMENT = [
    ("人像布光", "fill:柔和补光 -sideLight:左右布光 -topLight:上下布光 rim:轮廓光"),
    ("背景优化", "backBlur:背景虚化 clean:纯色去褶皱 -bgLight:背景明暗 -bgSat:背景饱和"),
    ("抠图边缘", "-edge:边缘收放 feather:羽化 decontaminate:减轻溢色"),
    (
        "换天空",
        "skyOpacity:不透明度 -skyVertical:垂直位置 -skyHorizontal:水平位置 -skyLight:天空亮度 skyFeather:柔化边缘 skyBlur:天空虚化 skyMatch:环境融合 skyReflection:下方倒影",
    ),
]
EXTRAS = [
    ("色彩匹配", "match:追色强度 matchLum:影调匹配 matchColor:色彩匹配 lut:查找表强度 aiColor:AI自动光色"),
]
BANDS = [
    ("r", "红"),
    ("o", "橙"),
    ("y", "黄"),
    ("g", "绿"),
    ("c", "青"),
    ("b", "蓝"),
    ("p", "紫"),
    ("m", "洋红"),
]
HSL = [(name, f"-h_{band}:色相 -s_{band}:饱和度 -l_{band}:明度") for band, name in BANDS]
REGIONS = {
    "all": "全图",
    "subject": "人物",
    "back": "背景",
    "skin": "皮肤",
    "hair": "头发",
    "clothes": "衣服",
    "sky": "天空",
    "mountains": "山体",
    "water": "水面",
    "greenery": "植被",
    "buildings": "建筑",
    "ground": "地面",
    "terrain_sky": "风景天空",
    "paint": "画笔",
}
LABELS = {}
SIGNED = set()


def parse(groups):
    result = []
    for name, spec in groups:
        keys = []
        for item in spec.split():
            token, label = item.split(":")
            key = token.lstrip("-")
            if token.startswith("-"):
                SIGNED.add(key)
            LABELS[key] = label
            keys.append(key)
        result.append((name, keys))
    return result


SKIN_GROUPS, FEATURE_GROUPS, BODY_GROUPS, COLOR_GROUPS, BG_GROUPS, EXTRA_GROUPS, HSL_GROUPS = map(
    parse, (FACE, FEATURES, BODY, COLOR, ENVIRONMENT, EXTRAS, HSL)
)


def keys(groups):
    return tuple(k for _, g in groups for k in g)


FACE_KEYS = keys(SKIN_GROUPS + FEATURE_GROUPS)
SHAPE_KEYS = keys(FEATURE_GROUPS[2:])
BODY_WARP = keys(BODY_GROUPS[2:])
DR_KEYS = keys(parse([("光比修复", "drLift:提亮暗部 drRoll:压低高光 -drMid:中间调")]))
COLOUR_KEYS = keys(COLOR_GROUPS + HSL_GROUPS)
LOCAL_KEYS = keys(COLOR_GROUPS[:2] + HSL_GROUPS) + ("clarity", "sharp")
DEFAULT = {key: 0 for key in LABELS}
DEFAULT.update(matchLum=85, matchColor=100, lut=100, skyOpacity=88, skyMatch=22)
NAT = dict(
    ai=64,
    blemish=70,
    smooth=32,
    even=42,
    texture=7,
    uniform=28,
    light=14,
    eyes=20,
    under=26,
    lip=9,
    low=7,
    high=-7,
    sharp=8,
    shine=28,
    teeth=19,
    contour=18,
    iris=13,
    red=13,
    bodySmooth=12,
    neck=28,
    bodyLight=7,
    hairDetail=8,
)
STYLES = {
    "自然精修": NAT,
    "清透白瓷": dict(
        NAT,
        smooth=48,
        even=59,
        light=30,
        warm=-10,
        pink=8,
        low=14,
        high=-20,
        sat=-8,
        exposure=8,
        bodyLight=19,
        ai=77,
        neck=47,
    ),
    "暖调奶油": dict(
        NAT, warm=21, tint=6, fade=21, low=20, contrast=-13, high=-30, light=24, sat=-11, exposure=5, blush=10
    ),
    "清冷写真": dict(
        NAT,
        warm=-27,
        tint=-7,
        contrast=14,
        sat=-23,
        light=28,
        high=-18,
        lip=24,
        fade=9,
        shadowsHue=-19,
        lipHue=-18,
    ),
    "日系柔光": dict(
        NAT, warm=7, exposure=13, low=32, contrast=-19, fade=21, sat=-16, high=-32, light=10, h_g=-18, l_g=19
    ),
    "暮色胶片": dict(
        NAT,
        exposure=-10,
        warm=27,
        tint=10,
        contrast=27,
        fade=27,
        vignette=41,
        sat=-11,
        high=-10,
        shadowsHue=-26,
        grain=13,
    ),
    "鲜活元气": dict(
        NAT, vibrance=34, pink=12, contrast=10, lip=21, light=13, eyes=34, low=11, blush=20, lipGlow=18
    ),
    "黑白肖像": dict(NAT, sat=-100, contrast=24, low=-8, sharp=24, vignette=39, texture=16, grain=16),
    "婚礼白纱": dict(
        NAT,
        high=-42,
        exposure=9,
        low=14,
        light=20,
        warm=7,
        tint=4,
        sat=-8,
        s_g=-18,
        teeth=40,
        whites=28,
        blush=9,
        liner=13,
        folds=25,
        eyeBag=18,
    ),
    "电影青橙": dict(
        NAT,
        shadowsHue=-52,
        lightsHue=33,
        sat=-12,
        contrast=25,
        high=-24,
        black=-12,
        vignette=28,
        h_b=-22,
        s_o=13,
        s_y=-24,
        h_g=21,
    ),
    "柔雾粉调": dict(
        NAT,
        warm=-4,
        tint=16,
        lipHue=-24,
        lip=28,
        shadow=18,
        brow=14,
        blush=19,
        high=-24,
        contrast=-11,
        fade=14,
        light=18,
        s_g=-31,
        exposure=7,
    ),
    "户外清新": dict(
        NAT,
        vibrance=25,
        contrast=8,
        low=16,
        high=-26,
        exposure=5,
        l_g=20,
        h_g=13,
        h_y=6,
        s_b=12,
        light=18,
        s_o=-6,
        clarity=9,
    ),
}
MAKEUP = {
    "卸妆": {},
    "自然裸妆": dict(lip=19, lipGlow=20, blush=17, brow=15, liner=13, shadow=9),
    "蜜桃气色": dict(lip=42, lipHue=37, blush=36, brow=16, liner=19, shadow=23, lipGlow=34),
    "冷调玫瑰": dict(lip=55, lipHue=-41, blush=21, brow=28, liner=30, shadow=33, lipGlow=18),
    "复古红唇": dict(lip=72, lipHue=7, brow=36, liner=43, shadow=22, blush=14),
}
# Pixel dimensions at 300 dpi for common portrait print sizes.
RATIOS = {
    "原始": None,
    "自由": None,
    "1:1": (1, 1),
    "4:5": (4, 5),
    "3:4": (3, 4),
    "2:3": (2, 3),
    "16:9": (16, 9),
    "9:16": (9, 16),
    "3:2": (3, 2),
    "4:3": (4, 3),
    "一寸": (295, 413),
    "二寸": (413, 579),
    "小二寸": (413, 531),
    "方形证件": (600, 600),
}
ID_SIZES = {k: v for k, v in RATIOS.items() if v and v[0] > 100}
BACKGROUNDS = {
    "原背景": "",
    "白底": "#ffffff",
    "蓝底": "#438edb",
    "红底": "#d82932",
    "浅灰": "#e6e7ea",
    "灰蓝": "#a1b6cc",
    "渐变蓝": "#72b8ee",
    "自定颜色": "#718095",
    "自选图片": "",
    "透明抠图": "",
}


def frame_defaults():
    return dict(ratio="原始", angle=0.0, quarter=0, flip=False, x=0.5, y=0.5, scale=1.0, box=None)


def backdrop_defaults():
    return dict(
        kind="原背景",
        color="#ffffff",
        file="",
        scale=1.0,
        x=0.5,
        y=0.5,
        sky="保留原天空",
        skyFile="",
        skyFlip=False,
    )


BACKGROUND_STYLES = {
    "原色": {},
    "通透绿意": dict(warm=-4, contrast=7, low=14, vibrance=11, s_y=-16, h_g=13, s_g=16, l_g=17, high=-12),
    "奶油柔焦": dict(exposure=9, contrast=-26, low=17, high=-22, warm=16, sat=-20, fade=17, clarity=-23),
    "青橙电影": dict(shadowsHue=-54, lightsHue=31, h_g=21, h_b=-17, s_y=-22, sat=-12, black=-10, contrast=17),
    "暮光暖调": dict(warm=34, tint=10, s_b=-12, h_y=-15, high=-18, contrast=12, shadowsHue=-15, lightsHue=28),
    "清冷蓝灰": dict(warm=-33, sat=-38, shadowsHue=-24, high=-18, fade=10, vibrance=5),
    "纯净棚拍": dict(exposure=11, contrast=-16, low=20, high=-24, sat=-26, clarity=-32),
    "人物留彩": dict(sat=-100, contrast=14, exposure=-6),
}
FILL_ENGINES = ("自动判断", "大范围修复", "局部精修", "纹理延展")
MATTE_MODES = ("快速", "精细", "复杂遮挡")


def background_defaults():
    return dict(
        style="原色",
        strength=85,
        depth=0,
        flare=24,
        transition=52,
        focus=None,
        brightness=0,
        contrast=0,
        temperature=0,
        tint=0,
        saturation=0,
        highlights=0,
        shadows=0,
        clarity=0,
        dehaze=0,
        falloff=0,
        grade=0,
        tone="#829bbd",
        matte="精细",
        occlusion=True,
        refineWidth=48,
        protect=True,
        isolate="人像",
    )


def repair_defaults():
    return dict(
        active=False,
        method="自动判断",
        padding=36,
        feather=26,
        texture=35,
        variation=0,
        autoPick=False,
        protect=False,
        passes=1,
        shadow=0,
        direction="自动",
    )


def sanitize_params(data, allowed=DEFAULT):
    if not isinstance(data, dict):
        return {}
    return {
        k: max(-100 if k in SIGNED else 0, min(100, int(v)))
        for k, v in data.items()
        if k in allowed and isinstance(v, (int, float)) and -10000 <= v <= 10000
    }


@dataclass
class Recipe:
    params: dict = field(default_factory=lambda: DEFAULT.copy())
    persons: dict = field(default_factory=dict)
    local: dict = field(default_factory=dict)
    reference: object = None
    match_source: str = "all"
    match_target: str = "all"
    curves: dict = field(default_factory=dict)
    lut_file: str = ""
    intensity: int = 100
    backdrop: dict = field(default_factory=backdrop_defaults)
    frame: dict = field(default_factory=frame_defaults)
    strokes: list = field(default_factory=list)
    selection_action: str = "局部调色"
    background: dict = field(default_factory=background_defaults)
    repair: dict = field(default_factory=repair_defaults)
    working: str = "auto"
    delivery: str = "srgb"
    intent: int = 1
    bpc: bool = True
    landscape: dict = field(default_factory=dict)
    gradients: list = field(default_factory=list)
    warp_guard: bool = True
    keep_alpha: bool = True

    def clone(self):
        # A stroke contains immutable coordinate tuples and is replaced as a unit.
        result = Recipe(
            self.params.copy(),
            deepcopy(self.persons),
            deepcopy(self.local),
            self.reference,
            self.match_source,
            self.match_target,
            deepcopy(self.curves),
            self.lut_file,
            self.intensity,
            self.backdrop.copy(),
            self.frame.copy(),
            self.strokes.copy(),
            self.selection_action,
            self.background.copy(),
            self.repair.copy(),
            self.working,
            self.delivery,
            self.intent,
            self.bpc,
            self.landscape.copy(),
            deepcopy(self.gradients),
            self.warp_guard,
            self.keep_alpha,
        )
        return result

    def get(self, k, person=None, region="all"):
        if k in FACE_KEYS and person is not None:
            return self.persons.get(str(person), {}).get(k, self.params[k])
        if region != "all" and k in LOCAL_KEYS:
            return self.local.get(region, {}).get(k, 0)
        return self.params[k]

    def set(self, k, value, person=None, region="all"):
        if k in FACE_KEYS and person is not None:
            self.persons.setdefault(str(person), {})[k] = value
        elif region != "all" and k in LOCAL_KEYS:
            self.local.setdefault(region, {})[k] = value
        else:
            self.params[k] = value
            if k in FACE_KEYS:
                for settings in self.persons.values():
                    settings.pop(k, None)

    def factors(self, person=None):
        values = self.params if person is None else self.params | self.persons.get(str(person), {})
        return {k: v * 0.01 for k, v in values.items()}

    def any(self, group):
        return any(self.params.get(k) for k in group) or any(
            any(v.get(k) for k in group) for v in self.persons.values()
        )

    def preset(self, include_back=False):
        return dict(
            params=self.params.copy(),
            reference=self.reference,
            landscape=self.landscape.copy(),
            match_source=self.match_source,
            match_target=self.match_target,
            background={k: v for k, v in self.background.items() if k not in ("focus", "isolate")},
            local={k: v.copy() for k, v in self.local.items() if k != "paint"},
            curves=deepcopy(self.curves),
            lut_file=self.lut_file,
            intensity=self.intensity,
            **({"backdrop": self.backdrop.copy()} if include_back else {}),
        )

    def apply(self, data):
        """Preset and batch edits keep image-specific framing and brush locations."""
        self.params = DEFAULT | sanitize_params(data.get("params"))
        self.persons.clear()
        self.landscape = data.get("landscape", {}).copy()
        painted = self.local.get("paint")
        self.local = {
            k: sanitize_params(v, LOCAL_KEYS)
            for k, v in data.get("local", {}).items()
            if k in REGIONS and k != "all"
        }
        if painted and "paint" not in self.local:
            self.local["paint"] = painted
        self.reference = data.get("reference")
        self.match_source = data.get("match_source", "all")
        self.match_target = data.get("match_target", "all")
        self.lut_file = str(data.get("lut_file", ""))
        self.curves = deepcopy(data.get("curves", {}))
        self.intensity = max(0, min(125, int(data.get("intensity", 100))))
        if "background" in data:
            self.background.update(data["background"])
        if "backdrop" in data:
            self.backdrop = backdrop_defaults() | data["backdrop"]

    def to_dict(self):
        d = asdict(self)
        d["params"] = {k: v for k, v in d["params"].items() if v != DEFAULT[k]}
        return d

    @classmethod
    def restore(cls, data):
        obj = cls()
        obj.apply(data)
        obj.frame = frame_defaults() | data.get("frame", {})
        obj.persons = {str(i): sanitize_params(v, FACE_KEYS) for i, v in data.get("persons", {}).items()}
        obj.selection_action = data.get("selection_action", "局部调色")
        obj.gradients = deepcopy(data.get("gradients", []))
        obj.warp_guard = bool(data.get("warp_guard", True))
        obj.keep_alpha = bool(data.get("keep_alpha", True))
        obj.strokes = data.get("strokes", []).copy()
        obj.background = background_defaults() | data.get("background", {})
        obj.working = data.get("working", "auto")
        obj.delivery = data.get("delivery", "srgb")
        obj.intent = data.get("intent", 1)
        obj.bpc = data.get("bpc", True)
        obj.repair = repair_defaults() | data.get("repair", {})
        return obj
