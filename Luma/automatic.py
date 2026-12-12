"""Explainable, per-image starting settings. Geometry and makeup always require opt-in."""

from dataclasses import dataclass, field

import cv2 as cv
import numpy as np
from pixels import fit, gray, polygon, vector
from recipe import Recipe
import scenery
from vision import BROWS, EYES, MOUTH, OVAL

PROFILES = ("智能自然", "轻柔保真", "精致人像", "明亮通透")


def val(n, lo=0, hi=100):
    return int(np.clip(round(float(n)), lo, hi))


@dataclass
class Observations:
    scene: str
    summary: str
    values: dict
    individual: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    score: int = 0
    signature: object = None

    terrain: object = None
    category: str = "人像"
    choices: tuple = PROFILES
    scores: dict = field(default_factory=dict)
    best: str = "智能自然"
    proofs: dict = field(default_factory=dict)

    def brief(self):
        from dataclasses import replace

        # A filmstrip item never needs to own the large masks or four previews.
        terrain = replace(self.terrain, masks=dict.fromkeys(self.terrain.masks)) if self.terrain else None
        return replace(self, proofs={}, terrain=terrain)

    def rank(self, preferences=None):
        counts = (preferences or {}).get(self.category, {})

        def weighted(name):
            return self.scores.get(name, 0) + min(9, 3 * counts.get(name, 0))

        self.best = max(self.choices, key=weighted)
        return self.best

    def face_finish(self, profile):
        """Recompute only portrait sliders. Never stack global grades or face geometry."""
        from recipe import FEATURE_GROUPS, SKIN_GROUPS, keys

        ranges = keys(SKIN_GROUPS + FEATURE_GROUPS[:1])
        source = self.recipe(profile)
        strength = {"轻柔保真": 0.72, "精致人像": 1.12, "明亮通透": 1.02}.get(profile, 1.0)

        def adapt(values):
            out = {k: values[k] for k in ranges}
            tiny = values["ai"] and values["ai"] <= 32
            amount = strength * (0.63 if tiny else 1.0)
            out.update(
                ai=val((68 + values["ai"] * 0.26) * amount),
                refine=val((73 + min(13, max(0, values["light"]) * 0.37)) * amount),
                smooth=val((17 + values["smooth"] * 0.60) * amount, 6, 53),
                even=val((31 + values["even"] * 0.46) * amount, 10, 66),
                blemish=val((56 + values["blemish"] * 0.50) * amount),
                under=val((27 + values["under"] * 1.04) * amount, 8, 72),
                folds=val((31 + values["folds"] * 1.25) * amount, 9, 66),
                eyeBag=val((9 + values["eyeBag"]) * amount, 0, 36),
                shine=val((13 + values["shine"] * 0.8) * amount, 0, 56),
                uniform=val((18 + values["uniform"] * 0.92) * amount, 9, 56),
                light=val((8 + values["light"] * 0.77) * strength, 0, 32),
                texture=val(values["texture"] + 5, 5, 20),
                eyes=val((12 + values["eyes"] * 0.79) * amount, 7, 38),
                iris=val((10 + values["iris"] * 0.74) * amount, 0, 28),
                contour=val((15 + values["contour"] * 0.66) * amount, 6, 32),
                red=val((9 + values["red"] * 0.91) * amount, 0, 42),
            )
            out.pop("keepMarks", None)
            return out

        common = adapt(source.params)
        per_face = {i: adapt(source.params | p) for i, p in source.persons.items()}
        return common, per_face

    def recipe(self, profile="智能自然"):
        if profile == "自动推荐":
            profile = self.best
        if profile in scenery.LOOKS or profile in scenery.GENERIC:
            return scenery.style(self, profile)
        result = Recipe()
        result.params.update(self.values)
        result.persons = {i: p.copy() for i, p in self.individual.items()}
        adjustments = {
            "轻柔保真": dict(
                refine=0.58,
                smooth=0.55,
                ai=0.7,
                blemish=0.58,
                even=0.72,
                under=0.72,
                light=0.8,
                contour=0.62,
                eyes=0.8,
                uniform=0.62,
                lip=0.3,
                sharp=0.8,
            ),
            "精致人像": dict(
                refine=1.63,
                ai=1.20,
                blemish=1.17,
                smooth=1.30,
                even=1.18,
                under=1.22,
                eyes=1.22,
                uniform=1.22,
                contour=1.24,
                teeth=1.25,
                folds=1.24,
                bodySmooth=1.4,
                eyeBag=1.18,
            ),
            "明亮通透": dict(light=1.2, even=1.1, bodyLight=1.2, low=1.12, high=1.08, uniform=1.15),
        }.get(profile, {})
        if profile == "明亮通透":
            result.params["exposure"] = min(result.params["exposure"] + 6, 50)
            result.params["warm"] = max(-35, result.params["warm"] - 4)
            result.params["high"] = min(-12, result.params["high"])
        for p in [result.params, *result.persons.values()]:
            for k, scale in adjustments.items():
                if k in p:
                    p[k] = val(p[k] * scale, -100)
        if profile == "轻柔保真" and result.params.get("ai", 0):
            result.params.update(texture=12, red=4, shine=10)
        elif profile == "精致人像" and result.params.get("ai", 0):
            result.params.update(shine=29, red=24, contour=27, brow=8, lip=15, whites=16, iris=19)
        return result


def _inspect_face(rgb, points):
    """Use robust samples from both cheeks; avoid lashes, nostrils and lips."""
    h, w = rgb.shape[:2]
    f = points * np.float32([w, h])
    span = vector(f, 234, 454)
    x, y = np.maximum(0, f.min(0) - span * 0.05).astype(int)
    u, v = np.minimum([w, h], f.max(0) + span * 0.05).astype(int)
    crop = rgb[y:v, x:u]
    p = f - [x, y]
    if min(crop.shape[:2]) < 8:
        return None
    mask = polygon(crop.shape, p[OVAL], 0, -span * 0.045)
    for idx in [*EYES, *BROWS, MOUTH, [98, 2, 327, 294, 4, 64]]:
        mask *= 1 - polygon(crop.shape, p[idx], 0, span * 0.04)
    valid = mask > 0.6
    if valid.sum() < 20:
        return None
    Y, cr, cb = cv.split(cv.cvtColor(crop, cv.COLOR_RGB2YCrCb))
    values = Y[valid]
    lo, mid, hi, peak = [float(t) for t in np.percentile(values, [12, 50, 87, 99])]
    red = float(np.median(cr[valid]) - 128.0)
    yellow = float(128.0 - np.median(cb[valid]))
    sig = float(np.percentile(np.abs(cr[valid].astype(np.float32) - np.median(cr[valid])), 80))
    # Detail measured at a consistent face scale, as opposed to camera pixel count.
    scale = min(1.0, 320 / span)
    small = cv.resize(
        Y, (max(2, round(Y.shape[1] * scale)), max(2, round(Y.shape[0] * scale))), interpolation=cv.INTER_AREA
    )
    res = cv.absdiff(small, cv.GaussianBlur(small, (0, 0), 1.55))
    sel = cv.resize(mask, (small.shape[1], small.shape[0])) > 0.75
    detail = float(np.percentile(res[sel], 75)) if sel.any() else 4.0
    openness = []
    for corner, opposite, upper, lower in [(33, 133, 159, 145), (362, 263, 386, 374)]:
        openness.append(vector(p, upper, lower) / max(vector(p, corner, opposite), 1))
    eye_shadow = []
    for i in [145, 374]:
        cx, cy = np.rint(p[i] + (p[152] - p[10]) * 0.053).astype(int)
        xx, yy = max(1, int(0.065 * span)), max(1, int(0.02 * span))
        a = Y[max(0, cy - yy) : cy + yy, max(0, cx - xx) : cx + xx]
        if a.size:
            eye_shadow.append(float(np.median(a)))
    shade = mid - np.mean(eye_shadow) if eye_shadow else 0
    return dict(
        mid=mid,
        span=span,
        range=hi - lo,
        peak=peak,
        red=red,
        yellow=yellow,
        spread=sig,
        detail=detail,
        under=float(shade),
        closed=max(openness) < 0.135 and span > 60,
    )


def _portrait_values(f, key, base):
    """All corrections follow scene lighting. Do not force skin to a common target."""
    d = f["detail"]
    boost = max(0, (key - f["mid"]))
    exposure = base.get("exposure", 0)
    hot = max(0, (f["peak"] - 210))
    dark = max(0, (125 - f["mid"]))
    is_small = f["span"] < 85
    out = dict(
        ai=val(52 + 2.3 * d, 38, 78),
        blemish=val(55 + d * 3.2, 35, 84),
        keepMarks=72,
        smooth=val(17 + 2.8 * d, 17, 43),
        texture=val(9 - 0.6 * d, 3, 9),
        even=val(32 + f["range"] * 0.18 + min(8, d), 33, 57),
        light=val(9 + (154 - f["mid"]) * 0.12 + boost * 0.28 + dark * 0.11 - max(0, exposure) * 0.18, -6, 48),
        under=val(17 + f["under"] * 0.73, 6, 56),
        eyeBag=val(5 + f["under"] * 0.25, 3, 24),
        shine=val(7 + hot * 0.9, 6, 52),
        browLines=val(3 + d, 4, 16),
        folds=val(16 + d * 1.18, 14, 32),
        refine=val(24 + dark * 0.24 + boost * 0.24, 20, 48),
        uniform=val(14 + f["spread"] * 2.2, 15, 42),
        red=val((f["red"] - 14) * 1.75, 0, 35),
        skinTemp=val(-(f["yellow"] - 25) * 0.6 if f["yellow"] > 25 else 0, -13, 0),
        contour=val(23 - f["range"] * 0.095, 9, 23),
        eyes=val(16 + dark * 0.09, 12, 31),
        iris=12,
        whites=9,
        teeth=21,
        lip=6,
    )
    if is_small:
        out.update(blemish=20, smooth=10, texture=4, ai=28, even=22, eyes=9, under=10, iris=0, refine=18)
    return out


def analyse(im, faces):
    """Returns a reproducible recipe, shooting warnings and a similarity descriptor."""
    rgb = fit(im, 1100)
    small = fit(rgb, 420)
    y = gray(small)
    p1, p10, p50, p90, p995 = [float(v) for v in np.percentile(y, [1, 10, 50, 90, 99.5])]
    span = p90 - p10
    # Clip detection is a quality hint only. A white studio backdrop can legitimately clip.
    clipped = float((y >= 253).mean())
    black = float((y <= 5).mean())
    chroma = np.ptp(small, axis=2)
    chroma_med = float(np.percentile(chroma, 65))
    neutral = (chroma < 29) & (y > 65) & (y < 232)
    notes = []
    alerts = []
    p = {}
    stats = {str(i): _inspect_face(rgb, f) for i, f in enumerate(faces)}
    stats = {i: f for i, f in stats.items() if f}
    key = float(np.median([v["mid"] for v in stats.values()])) if stats else p50
    backlit = bool(stats) and ((p50 - key > 29 and p90 > 165) or (p90 - key > 118 and key < 112))
    dim = p50 < 72 and key < 145
    bright = p50 > 188 and key > 163
    soft = span < 108
    if backlit:
        scene = "逆光"
    elif dim:
        scene = "暗光"
    elif bright:
        scene = "高调"
    elif soft:
        scene = "柔光"
    elif span > 174:
        scene = "强反差"
    else:
        scene = "自然光"
    scene += ("合照" if len(stats) > 1 else "人像") if stats else "场景"

    # Respect intentional low/high key scenes and leave a headroom margin.
    if p50 < 101:
        exposure = min(28, (101 - p50) * 0.28)
    elif p50 > 167:
        exposure = max(-17, (167 - p50) * 0.24)
    else:
        exposure = 0.0
    if stats:
        exposure += max(-6, min(8, (140 - key) * 0.08))
        if bright and p50 > 195 and key < 198:
            exposure *= 0.5
        if backlit:
            exposure = min(4.0, exposure)
        if p995 > 244:
            exposure = min(exposure, 7)
    p["exposure"] = val(exposure, -26, 34)
    p["low"] = val(4 + (66 - p10) * 0.27 + (6 if backlit else 0), -5, 34)
    p["high"] = val(-5 - (p995 - 205) * 0.4 - 60 * clipped, -49, 6)
    p["contrast"] = val((128 - span) * 0.11, -6, 15)
    if p1 > 22:
        p["black"] = val((22 - p1) * 0.4, -16, 0)
    if p995 < 200:
        p["white"] = val((200 - p995) * 0.28, 0, 25)
    p["vibrance"] = 0 if chroma_med < 4 else val(13 - chroma_med * 0.13, -5, 15)
    p["sharp"] = 11 if stats else 15
    p["clarity"] = 0 if stats else 7
    if dim:
        p["denoise"] = 19
    if np.count_nonzero(neutral) > 0.055 * y.size:
        r, g, b = np.median(small[neutral], axis=0)
        p["warm"] = val((b - r) * 0.78, -15, 15)
        p["tint"] = val((g - (r + b) * 0.5) * 1.1, -12, 12)
        if max(abs(p["warm"]), abs(p["tint"])) >= 7:
            notes.append("校正偏色")
    if backlit:
        notes.insert(0, "逆光补脸")
    elif p["exposure"] >= 6:
        notes.insert(0, "提亮暗部")
    elif p["exposure"] <= -5:
        notes.insert(0, "回收亮度")
    if p["high"] < -15:
        notes.append("保留高光")
    if soft:
        notes.append("增加层次")

    individual = {}
    if stats:
        settings = {i: _portrait_values(f, key, p) for i, f in stats.items()}
        avg = {k: int(np.median([x[k] for x in settings.values()])) for k in next(iter(settings.values()))}
        p.update(avg)
        p.update(
            bodySmooth=14,
            neck=32,
            bodyLight=val(avg["light"] * 0.55),
            hairDetail=11,
            fill=val((127 - key) * 0.32 + (9 if backlit else 0), 0, 29),
        )
        if len(stats) > 1:
            individual = {i: {k: v for k, v in s.items() if avg[k] != v} for i, s in settings.items()}
            notes.insert(0, "分人补光")
        notes.append("保留肤质")
        if any(f["closed"] for f in stats.values()):
            alerts.append("疑似闭眼")
    if chroma_med < 3:
        # Do not tint a monochrome image with the skincare controls.
        p.update(vibrance=0, warm=0, tint=0, sat=-100)
    if p995 < 98 or black > 0.41:
        alerts.append("偏暗")
    if clipped > 0.17:
        alerts.append("高光较多")
    focus = float(cv.Laplacian(y, cv.CV_32F).var())
    if focus < 19 and span > 35:
        alerts.append("可能失焦")
    score = val(
        85
        + min(11, np.log1p(focus) * 1.55)
        - len(alerts) * 15
        - max(0, abs(key - 143) - 40) * 0.12
        - 15 * min(1, black + clipped)
    )
    small_gray = cv.resize(y, (9, 8), interpolation=cv.INTER_AREA)
    bits = np.packbits(small_gray[:, 1:] >= small_gray[:, :-1]).tobytes()
    desc = np.mean(small, axis=(0, 1)).round().astype(int).tolist()
    signature = (int.from_bytes(bits, "big"), desc)
    return Observations(
        scene, "、".join(notes[:3]) or "平衡明暗与色彩", p, individual, alerts, score, signature
    )


def assess(im, scene, preferences=None):
    result = analyse(im, scene.faces)
    if not scene.faces:
        obj = scenery.identify(im, scene)
        if obj.category:
            result.terrain = obj
            result.category = obj.category
            result.scene = obj.category
            result.choices = scenery.options(obj.category)
            result.summary = (
                "、".join([scenery.KNOBS[k][:2] for k, v in obj.portions.items() if v > 0.065][:3])
                + "分区优化"
            )
        else:
            result.category = "静物"
            result.choices = ("智能自然", *scenery.GENERIC)
    elif len(scene.faces) > 1:
        result.category = "合照"
    elif "暗光" in result.scene or "逆光" in result.scene:
        result.category = result.scene
    result.proofs = scenery.candidates(im, result)
    result.rank(preferences)
    return result


def similar(a, b):
    if not a or not b:
        return False
    return (a[0] ^ b[0]).bit_count() <= 7 and max(abs(x - y) for x, y in zip(a[1], b[1])) < 20
