"""Small, on-device scene parsing and camera-style, region-aware colour adjustments."""

from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import cv2 as cv
from accelerator import runtime
from pixels import fit, gray, resize, blur, byte, unit, smoothstep, maxval, sample, stripes, cast, rgb8
from recipe import Recipe
from colors import grade, detail

# ADE20K zero-based indices. Leave people, boats, signs etc. outside landscape regions.
GROUPS = {
    "terrain_sky": (2,),
    "mountains": (16, 34, 68),
    "greenery": (4, 9, 17, 29, 66, 72),
    "water": (21, 26, 60, 104, 109, 113, 128),
    "buildings": (1, 25, 48, 61, 79, 84),
    "ground": (6, 11, 13, 46, 52, 54, 91, 94, 140),
}
KNOBS = {
    "dehaze": "通透去雾",
    "terrain_sky": "天空层次",
    "greenery": "植被鲜活",
    "water": "水面清透",
    "mountains": "山体细节",
    "buildings": "建筑质感",
    "ground": "前景提亮",
}
LOOKS = {
    "自然通透": (
        dict(vibrance=10, contrast=3, low=7, high=-6),
        dict(dehaze=18, terrain_sky=29, greenery=18, water=18, mountains=25, buildings=23, ground=20),
    ),
    "晴空湖蓝": (
        dict(warm=-9, contrast=6, vibrance=14, high=-9, low=12, h_b=-5),
        dict(dehaze=24, terrain_sky=58, greenery=19, water=60, mountains=30, ground=16),
    ),
    "金色日落": (
        dict(warm=26, tint=8, vibrance=9, shadowsHue=-20, lightsHue=37, contrast=8, low=10, high=-17),
        dict(dehaze=14, terrain_sky=32, mountains=27, water=7, ground=14),
    ),
    "山野胶片": (
        dict(
            fade=25,
            contrast=18,
            sat=-9,
            warm=8,
            shadowsHue=-28,
            lightsHue=19,
            h_g=-17,
            s_g=-13,
            high=-12,
            low=12,
        ),
        dict(dehaze=25, mountains=42, greenery=24, terrain_sky=14, ground=16),
    ),
    "森系清晨": (
        dict(warm=-4, tint=-4, low=20, high=-13, h_y=8, l_g=12, exposure=4),
        dict(dehaze=7, greenery=55, ground=28, terrain_sky=16, water=22),
    ),
    "城市夜景": (
        dict(
            low=18, high=-28, black=-4, contrast=8, vibrance=11, warm=-13, tint=6, denoise=25, shadowsHue=-18
        ),
        dict(buildings=48, dehaze=17, terrain_sky=20, water=17, ground=24),
    ),
    "雪峰清光": (
        dict(low=19, high=-21, white=5, warm=-6, contrast=9, sat=-7),
        dict(mountains=52, terrain_sky=39, dehaze=21, water=14, greenery=8),
    ),
    "雾中留白": (
        dict(high=-18, contrast=-22, low=20, fade=18, exposure=7, sat=-16, warm=-3),
        dict(dehaze=-22, terrain_sky=12, mountains=10, ground=10),
    ),
}
GENERIC = {
    "原色还原": dict(contrast=-5, low=6, vibrance=-6),
    "静物鲜活": dict(vibrance=26, contrast=12, low=7, clarity=15),
    "柔光暖调": dict(warm=13, exposure=9, high=-9, low=15, fade=15),
}


@dataclass
class Terrain:
    masks: dict
    portions: dict
    category: str = ""

    def region(self, k, shape):
        h, w = shape[:2]
        a = self.masks.get(k)
        return np.zeros((h, w), np.float32) if a is None else resize(a, w, h).astype(np.float32) / 255


def identify(image, scene):
    with scene.lock:
        if scene.parsed:
            return scene.terrain
        try:
            a = rgb8(fit(image, 920))
            rgb = cv.resize(a, (512, 512), interpolation=cv.INTER_AREA).astype(np.float32) / 255
            x = (rgb - np.float32([0.485, 0.456, 0.406])) / np.float32([0.229, 0.224, 0.225])
            out = runtime.run("scenery", x.transpose(2, 0, 1)[None])[0]
            labels = np.argmax(out, axis=0)
            h, w = a.shape[:2]
            guide = a.astype(np.float32) / 255
            masks = {}
            portions = {}
            for key, ids in GROUPS.items():
                hard = np.isin(labels, ids)
                p = float(hard.mean())
                portions[key] = p
                if p < 0.003:
                    continue
                rough = cv.resize(hard.astype(np.float32), (w, h))
                guided = cv.ximgproc.guidedFilter(guide, rough, max(3, round(0.014 * max(h, w))), 0.0013)
                masks[key] = byte(255 * smoothstep((guided - 0.04) / 0.92))
            category = ""
            sky, mt, green, water, city, land = portions.values()
            human = float((labels == 12).mean())
            if human < 0.22 and (
                (sky + water + mt + green > 0.22) or city > 0.25 or (city + land + sky > 0.24 and sky > 0.028)
            ):
                category = "自然风景"
                if city > 0.14 and city > max(green, water, mt) * 0.55:
                    category = "城市风光"
                elif mt > 0.085 and water > 0.065:
                    category = "湖光山色"
                elif mt > 0.075:
                    category = "山地风光"
                elif water > 0.085:
                    category = "水岸风景"
                elif green > 0.24:
                    category = "林野风光"
                elif sky > 0.3:
                    category = "天空风光"
                if np.median(gray(a)) < 53:
                    category = "城市夜景" if city > 0.09 else "夜色风光"
            scene.terrain = Terrain(masks, portions, category)
        except Exception as ex:
            scene.warn("风景分区不可用，保留全图调整", ex)
            scene.terrain = Terrain({}, {}, "")
        scene.parsed = True
        return scene.terrain


def options(category):
    special = {
        "湖光山色": "晴空湖蓝",
        "山地风光": "雪峰清光",
        "城市风光": "城市夜景",
        "城市夜景": "城市夜景",
        "水岸风景": "晴空湖蓝",
        "夜色风光": "城市夜景",
        "林野风光": "森系清晨",
        "天空风光": "晴空湖蓝",
    }
    return ("自然通透", special.get(category, "森系清晨"), "金色日落", "山野胶片")


def style(auto, name):
    """Build each choice relative to measured exposure, not a fixed picture preset."""
    result = Recipe()
    result.params.update(auto.values)
    result.persons = {k: v.copy() for k, v in auto.individual.items()}
    if name in LOOKS:
        params, changes = LOOKS[name]
    else:
        params, changes = GENERIC.get(name, {}), {}
    for k, v in params.items():
        result.params[k] = int(np.clip(result.params.get(k, 0) + v, -100, 100))
    if name in LOOKS:
        result.landscape = changes.copy()
        if auto.terrain:
            result.landscape = {
                k: v for k, v in result.landscape.items() if k == "dehaze" or k in auto.terrain.masks
            }
    return result


def adjust(image, scene, source, settings, *, terrain=None):
    """Apply softly bounded luminance and chroma deltas in the current working space."""
    if not any(settings.values()):
        return
    if terrain is None:
        terrain = identify(source, scene)
    H, W = image.shape[:2]
    shrunk = fit(image, 1150)
    f = shrunk.astype(np.float32) * (255 / maxval(shrunk))
    h, w = f.shape[:2]
    y = gray(f)
    L = y / 255
    detail_map = y - blur(y, max(1.5, max(h, w) * 0.006))
    d = np.zeros_like(y)
    c = np.zeros_like(y)
    rgb = np.zeros_like(f)
    mid = 4 * unit(L) * (1 - unit(L))
    haze = settings.get("dehaze", 0) * 0.01
    if haze:
        dark = blur(cv.erode(np.min(f, axis=2), np.ones((7, 7), np.uint8)), 8)
        atmospheric = unit((dark - 9) / 145)
        if haze > 0:
            d += haze * (
                np.clip(detail_map, -28, 28) * 0.95 + mid * (y - 115) * 0.115 - 19 * atmospheric * mid
            )
            c += haze * (0.1 + atmospheric * 0.16)
        else:
            d += -haze * (228 - y) * (0.08 + 0.22 * atmospheric)
            c += haze * 0.2
    for region in GROUPS:
        amount = settings.get(region, 0) * 0.01
        if not amount or region not in terrain.masks:
            continue
        m = terrain.region(region, (h, w)) * amount
        if region == "terrain_sky":
            # Clouds and pale horizon highlights retain headroom.
            d += m * (np.clip(detail_map, -33, 33) * 1.06 - mid * (9 + 16 * L))
            c += m * 0.28
            rgb[:, :, 2] += m * mid * unit((f[:, :, 2] - f[:, :, 0] + 10) / 37) * 8
        elif region == "greenery":
            c += m * 0.36
            d += m * (np.clip(detail_map, -24, 24) * 0.43 + mid * 19 + 8 * (1 - L))
            rgb[:, :, 1] += mid * m * 5
        elif region == "water":
            c += m * 0.32
            d += m * (np.clip(detail_map, -28, 28) * 0.48 + mid * 8)
            rgb += (m * mid * unit((f[:, :, 2] - f[:, :, 0] + 22) / 42))[..., None] * np.float32([-10, 6, 15])
        elif region in ("buildings", "mountains"):
            d += m * (np.clip(detail_map, -29, 29) * 1.24 + (y - 110) * mid * 0.20 + 13 * (1 - L))
            c += m * 0.11
        else:
            d += m * (54 * (1 - L) * unit(L * 7) + np.clip(detail_map, -20, 20) * 0.34)
    rgb += d[..., None] + (f - y[..., None]) * c[..., None]
    if scene is not None and scene.faces and scene.parts:
        rgb *= (1 - scene.mask("subject", w, h))[..., None]
    for i, j in stripes(image.shape, 800000):
        block = image[i:j]
        block[:] = cast(block + sample(rgb, W, H, i, j) * (maxval(image) / 255.0), image)


def score(before, candidate, auto, name):
    """A transparent technical fit score; it is not a learned aesthetic ground truth."""
    y = gray(candidate)
    lum = gray(before)
    old_dark = float((lum < 6).mean())
    old_hi = float((lum > 249).mean())
    dark = float((y < 6).mean())
    bright = float((y > 249).mean())
    p10, p90 = np.percentile(y, [10, 90])
    target = float(np.clip(lum.mean(), 85, 165))
    score = 94 - min(13, abs((p90 - p10) - 144) * 0.068) - abs(y.mean() - target) * 0.12
    score -= min(30, max(0, dark - old_dark) * 175 + max(0, bright - old_hi) * 240)
    clipped = float(np.mean(np.max(candidate, axis=2) > 252))
    score -= min(10, clipped * 45)
    if auto.individual or auto.values.get("ai", 0):
        score -= np.mean(np.abs(candidate.astype(np.float32) - before)) * 0.12
        score += 3 if name == "智能自然" else 0
    elif auto.terrain and auto.terrain.category:
        if name == "自然通透":
            score += 2
        if name == "金色日落":
            hot = (before[:, :, 0].astype(float) - before[:, :, 2]) > 35
            score += 5 if hot[: len(hot) // 3].mean() > 0.25 else -2
        if name == options(auto.terrain.category)[1]:
            score += 2.5
    elif name == "智能自然":
        score += 3
    return int(np.clip(round(score), 1, 99))


def candidates(image, auto):
    """Score four colour proofs without running a neural session for each preview."""
    a = fit(image, 350)
    proofs = {}
    for name in auto.choices:
        recipe = auto.recipe(name)
        out = a.copy()
        grade(out, recipe.params)
        detail(out, recipe.params)
        if auto.terrain:
            adjust(out, None, a, recipe.landscape, terrain=auto.terrain)
        proofs[name] = out
        auto.scores[name] = score(a, out, auto, name)
    return proofs


def gradient_mask(shape, data):
    H, W = shape[:2]
    s = min(1, 1520 / max(H, W))
    h, w = max(1, round(H * s)), max(1, round(W * s))
    origin, end = np.float32(data["points"]) * [w, h]
    dx, dy = end - origin
    denom = max(0.01, float(dx * dx + dy * dy))
    y = np.arange(h, dtype=np.float32)[:, None] - np.float32(origin[1])
    x = np.arange(w, dtype=np.float32)[None, :] - np.float32(origin[0])
    if data["kind"] == "linear":
        t = (np.float32(dx) * x + np.float32(dy) * y) / denom
        center = 0.5
    else:
        t = np.sqrt((x * x + y * y) / denom)
        center = 1 - 0.5 * max(0.02, data["feather"] * 0.01)
    m = smoothstep(0.5 + (center - t) / max(0.02, data["feather"] * 0.01))
    return 1 - m if data["invert"] else m
