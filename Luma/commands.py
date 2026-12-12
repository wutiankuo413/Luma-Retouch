"""Explicit, local Chinese command vocabulary. No interpreter or cloud call."""

import re

from automatic import PROFILES
from scenery import LOOKS, KNOBS
from geometry import auto_id
from recipe import (
    BACKGROUND_STYLES,
    BACKGROUNDS,
    FACE_KEYS,
    FEATURE_GROUPS,
    ID_SIZES,
    LABELS,
    MAKEUP,
    SIGNED,
    STYLES,
    Recipe,
    background_defaults,
)

SAMPLES = [
    "自然修一下",
    "光比修复",
    "挽救过曝",
    "提亮欠曝",
    "一键风景",
    "晴空湖蓝",
    "天空层次 45，水面清透 35",
    "通透去雾 22",
    "磨皮 35，祛痘 70",
    "人脸亮一点，淡化黑眼圈",
    "背景虚化 45",
    "背景奶油柔焦，景深 40",
    "人物留彩",
    "背景冷一点，背景暗一点",
    "复杂遮挡",
    "背景去雾 20",
    "换蓝底，裁一寸",
    "保留雀斑，少磨皮",
    "胶片风格",
    "逆光补光",
    "自然裸妆",
    "眼睛大一点",
    "牙齿白一点",
    "瘦脸 20",
    "背景暗一点",
]
ALIASES = {
    "自动光色": "aiColor",
    "天空亮度": "skyLight",
    "换天空强度": "skyOpacity",
    "去痘": "blemish",
    "祛痘": "blemish",
    "去斑": "blemish",
    "祛斑": "blemish",
    "去雀斑": "blemish",
    "祛瑕": "blemish",
    "去瑕疵": "blemish",
    "磨皮": "smooth",
    "平整": "even",
    "修肤": "ai",
    "黑眼圈": "under",
    "提亮脸": "light",
    "人脸亮": "light",
    "脸亮": "light",
    "脸部补光": "light",
    "脸提亮": "light",
    "补光": "fill",
    "美白": "light",
    "眼神": "eyes",
    "眼睛大": "bigger",
    "大眼": "bigger",
    "眼睛放大": "bigger",
    "牙齿白": "teeth",
    "美白牙齿": "teeth",
    "红润": "pink",
    "腮红": "blush",
    "口红": "lip",
    "油光": "shine",
    "眼袋": "eyeBag",
    "法令纹": "folds",
    "抬头纹": "browLines",
    "均匀肤色": "uniform",
    "通透": "contrast",
    "模糊背景": "backBlur",
    "虚化背景": "backBlur",
    "背景虚化": "backBlur",
    "背景暗": "bgLight",
    "背景亮": "bgLight",
    "背景提亮": "bgLight",
    "头发黑": "hairBlack",
    "肤色暖": "skinTemp",
    "暖色": "warm",
    "暖调": "warm",
    "冷调": "warm",
    "冷色": "warm",
    "暖": "warm",
    "冷": "warm",
    "提亮": "exposure",
    "亮": "exposure",
    "暗": "exposure",
    "清晰": "clarity",
    "锐": "sharp",
    "减噪": "denoise",
    "瘦腰": "waist",
    "腿长": "legLength",
    "头小": "headSize",
    "饱和": "sat",
    "缩鼻翼": "nose",
}
ALIASES.update(
    {
        v: k
        for k, v in LABELS.items()
        if not k.startswith(("h_", "s_", "l_")) and k not in ("match", "lut", "matchLum", "matchColor")
    }
)
WORDS = sorted(ALIASES, key=len, reverse=True)
STYLE_WORDS = {
    **dict(zip(STYLES, STYLES)),
    **dict(zip(PROFILES, PROFILES)),
    "自然修": "智能自然",
    "自动修": "智能自然",
    "自动精修": "智能自然",
    "帮我修": "智能自然",
    "自然点": "轻柔保真",
    "自然一点": "轻柔保真",
    "保真": "轻柔保真",
    "精致点": "精致人像",
    "胶片": "暮色胶片",
    "黑白": "黑白肖像",
    "日系": "日系柔光",
    "奶油": "暖调奶油",
    "电影感": "电影青橙",
}
COLORS = {"白色": "白底", "红色": "红底", "蓝色": "蓝底", "透明": "透明抠图", "灰色": "浅灰"}


def makeup(recipe, name, who):
    for k in FEATURE_GROUPS[1][1]:
        recipe.set(k, MAKEUP[name].get(k, 0), who)


def execute(text, frame, current, who=None):
    r = current.clone()
    actions = []
    skipped = []
    for phrase in re.split(r"[,，。；;、\n]|然后|并且|再把|以及", text.lower()):
        phrase = phrase.strip()
        if not phrase:
            continue
        if phrase in ("重置", "还原", "恢复原图"):
            r = Recipe()
            actions.append("已重置")
            continue
        mode = {
            "光比修复": "自动",
            "修复曝光": "自动",
            "大光比": "自动",
            "一键救曝光": "自动",
            "挽救过曝": "高光",
            "修复过曝": "高光",
            "救高光": "高光",
            "压高光": "高光",
            "修复欠曝": "暗部",
            "提亮欠曝": "暗部",
            "救暗部": "暗部",
            "关闭光比修复": "关闭",
        }.get(phrase)
        if mode:
            from light_recovery import measure

            reading = getattr(frame, "reading", None) or measure(frame.base)
            r.params.update(reading.preset(mode))
            actions.append(phrase)
            continue
        if "背景" not in phrase:
            pick = next((k for k in LOOKS if k in phrase), None)
            if phrase in ("一键风景", "风景增强", "风景调色"):
                pick = frame.auto.best if frame.auto.best in LOOKS else "自然通透"
            if pick:
                from land_panel import landscape_look

                landscape_look(r, frame.auto, pick)
                actions.append(pick)
                continue
            knob = next((k for k, v in KNOBS.items() if v in phrase), None)
            if not knob and "去雾" in phrase:
                knob = "dehaze"
            if knob:
                amount = re.search(r"[+-]?\d{1,3}", phrase)
                number = int(amount.group()) if amount else 30
                if "取消" in phrase or "关闭" in phrase:
                    number = 0
                r.landscape[knob] = max(-100, min(100, number))
                actions.append(KNOBS[knob])
                continue
        if "保留雀斑" in phrase or "保留痣" in phrase:
            r.set("blemish", 0, who)
            actions.append("关闭祛斑祛痘")
            continue
        if phrase in ("背景重置", "重置背景", "清除背景美化"):
            r.background = background_defaults()
            for key in ("backBlur", "clean", "bgLight", "bgSat"):
                r.params[key] = 0
            r.local.pop("back", None)
            actions.append("重置背景")
            continue
        if "背景" in phrase and ("黑白" in phrase or "去色" in phrase):
            r.background.update(
                style="原色" if any(x in phrase for x in ("取消", "关闭", "不要")) else "人物留彩",
                strength=100,
                isolate="人像",
            )
            actions.append(r.background["style"])
            continue
        bg_style = next((n for n in BACKGROUND_STYLES if n in phrase), None)
        if bg_style and (bg_style != "原色" or "背景" in phrase):
            r.background.update(style=bg_style, strength=100 if bg_style == "人物留彩" else 85)
            actions.append(bg_style)
            continue
        if "复杂遮挡" in phrase or "精细抠图" in phrase:
            r.background.update(matte="复杂遮挡")
            actions.append("复杂遮挡")
            continue
        effects = {
            "景深": "depth",
            "虚化光斑": "flare",
            "背景去雾": "dehaze",
            "背景色温": "temperature",
            "背景冷": "temperature",
            "背景暖": "temperature",
            "背景饱和": "saturation",
            "背景暗角": "falloff",
            "背景暗": "brightness",
            "背景亮": "brightness",
            "背景对比": "contrast",
            "暗角背景": "falloff",
        }
        v = next((effects[word] for word in effects if word in phrase), None)
        if v:
            m = re.search(r"([+\-]?)(\d{1,3})", phrase)
            sign = -1 if any(word in phrase for word in ("冷", "暗", "降低", "减少")) else 1
            if v == "falloff" and not any(t in phrase for t in ("降低", "减少")):
                sign = 1
            value = int(m[2]) * sign if m else r.background[v] + (10 if "点" in phrase else 22) * sign
            if m and m[1]:
                value = r.background[v] + int(m[0])
            if "关闭" in phrase or "取消" in phrase:
                value = 0
            value = max(0 if v in ("depth", "flare") else -100, min(value, 100))
            r.background[v] = value
            actions.append(f"背景调节 {value}")
            continue
        look = (
            next((name for name in sorted(STYLE_WORDS, key=len, reverse=True) if name in phrase), None)
            if "背景" not in phrase
            else None
        )
        if look:
            style = STYLE_WORDS[look]
            if style in STYLES:
                r.apply(dict(params=STYLES[style]))
            else:
                fresh = frame.auto.recipe(style)
                r.apply(fresh.preset())
                r.persons = fresh.persons
            actions.append(style)
            continue
        cosmetic = next((k for k in MAKEUP if k in phrase), None)
        if cosmetic:
            if not frame.scene.faces:
                skipped.append(phrase)
                continue
            makeup(r, cosmetic, who)
            actions.append(cosmetic)
            continue
        sky = next((k for k in ("保留原天空", "夏日晴空", "暖调暮霞", "蓝调时刻") if k in phrase), None)
        if sky or phrase in ("换天空", "换蓝天", "蓝天白云", "换成蓝天白云"):
            r.backdrop.update(kind="原背景", sky=sky or "夏日晴空")
            actions.append(r.backdrop["sky"])
            continue
        kind = next((k for k in BACKGROUNDS if k in phrase and k not in ("自定颜色", "自选图片")), None)
        if not kind and ("底" in phrase or "背景" in phrase):
            kind = next((v for k, v in COLORS.items() if k in phrase), None)
        ratio = next((k for k in sorted(ID_SIZES, key=len, reverse=True) if k in phrase), None)
        if kind:
            r.backdrop.update(kind=kind, color=BACKGROUNDS[kind] or "#ffffff")
            actions.append(kind)
        if ratio:
            r.frame = auto_id(r.frame, frame.scene, frame.base.shape, ratio)
            r.frame["ratio"] = ratio
            actions.append(ratio)
        if kind or ratio:
            continue
        word = next((k for k in WORDS if k.lower() in phrase), None)
        if word is None:
            skipped.append(phrase)
            continue
        k = ALIASES[word]
        if k in FACE_KEYS and not frame.scene.faces:
            skipped.append(phrase)
            continue
        region = "back" if "背景" in phrase and k not in ("bgLight", "bgSat", "backBlur", "clean") else "all"
        if region == "back":
            from recipe import LOCAL_KEYS

            if k not in LOCAL_KEYS:
                skipped.append(phrase)
                continue
        old = r.get(k, who, region)
        n = re.search(r"([+\-]?)(\d{1,3})", phrase)
        sign = (
            -1
            if any(
                t in phrase
                for t in (
                    "减弱",
                    "降低",
                    "少",
                    "淡一点",
                    "轻一点",
                    "暗",
                    "冷",
                    "缩鼻翼",
                    "头小",
                    "减小",
                    "弱一点",
                )
            )
            else 1
        )
        if any(t in phrase for t in ("关闭", "取消", "不要", "去掉效果", "不开")):
            value = 0
        elif n:
            value = int(n[2])
            if n[1]:
                value = old + value * (1 if n[1] == "+" else -1)
            elif sign < 0 and k in SIGNED:
                value = -value
        else:
            step = 9 if any(t in phrase for t in ("一点", "微", "点", "少", "轻")) else 22
            value = old + step * sign
        value = min(100, max(-100 if k in SIGNED else 0, value))
        r.set(k, value, who, region)
        actions.append(f"{LABELS[k]} {value}")
    return r, actions, skipped
