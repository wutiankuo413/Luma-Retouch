"""Local sky isolation, harmonised sky plates and user-correctable edges."""

from functools import lru_cache

import cv2 as cv
import numpy as np
from accelerator import ASSETS, runtime
from effects import brush_mask
from photoio import load, stamp
from pixels import (
    blur,
    byte,
    cast,
    fit,
    gray,
    maxval,
    resize,
    rgb8,
    sample,
    smoothstep,
    stripes,
    unit,
)

SKIES = ("保留原天空", "夏日晴空", "暖调暮霞", "蓝调时刻", "自选天空")


def estimate(scene, base):
    with scene.lock:
        if scene.sky is None:
            small = rgb8(fit(base, 1400))
            h, w = small.shape[:2]
            rgb = cv.resize(small, (320, 320)).astype(np.float32) / 255
            rgb = (rgb - np.float32([0.485, 0.456, 0.406])) / np.float32([0.229, 0.224, 0.225])
            pred = runtime.run("skyseg", rgb.transpose(2, 0, 1)[None])[0, 0]
            if np.percentile(pred, 99.92) < 0.54:
                scene.sky = np.zeros((h, w), np.uint8)
            else:
                raw = resize(unit(pred), w, h)
                guide = small.astype(np.float32) / 255
                matte = cv.ximgproc.guidedFilter(guide, raw, max(3, round(max(w, h) * 0.009)), 0.00065)
                # Recover thin branches and fingers even when they have similar luminance.
                ycc = cv.cvtColor(small, cv.COLOR_RGB2YCrCb).astype(np.float32)
                sure = unit((matte - 0.76) / 0.23)
                radius = max(4, max(h, w) * 0.018)
                weight = blur(sure, radius)
                sky_color = blur(sure[..., None] * ycc, radius) / np.maximum(weight[..., None], 0.001)
                diff = ycc - sky_color
                error = np.sqrt(
                    diff[:, :, 1] ** 2 + diff[:, :, 2] ** 2 + 0.38 * np.minimum(diff[:, :, 0], 0) ** 2
                )
                guard = smoothstep((error - 17) / 24) * smoothstep((weight - 0.05) / 0.32)
                scene.sky = byte(255 * smoothstep((matte - 0.055) / 0.88) * (1 - guard))
        return scene.sky


def sky_mask(scene, base, r):
    m = estimate(scene, base).astype(np.float32) / 255
    if scene.parts and scene.faces:
        h, w = m.shape
        m *= 1.0 - smoothstep(scene.mask("subject", w, h))
    if any(mark["kind"] in ("skyAdd", "skySub") for mark in r.strokes):
        m = brush_mask(m.shape, r.strokes, "sky", m)
    edge = r.params["skyFeather"] * 0.01
    if edge:
        m = blur(m, edge * max(m.shape) * 0.013)
    return m


@lru_cache(maxsize=3)
def _plate(kind, file, tag):
    src, _ = load(file or ASSETS / "clouds.png", side=3400)
    if kind in ("夏日晴空", "自选天空"):
        return src
    # Preserve the same cloud geometry while matching an evening illuminant.
    light = gray(src).astype(np.float32) / 255
    h, w = light.shape
    v = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    if kind == "暖调暮霞":
        dark = [61, 85, 144]
        near = [255, 174, 111]
        cloud = [255, 210, 182]
        main = 0.7
    else:
        dark = [24, 41, 96]
        near = [170, 150, 190]
        cloud = [194, 184, 212]
        main = 0.43
    sky = np.float32(dark) * (1 - v) + np.float32(near) * v
    opacity = smoothstep((light[..., None] - 0.38 - 0.25 * v) * 3.5)
    return byte((sky * (1 - opacity) + np.float32(cloud) * opacity) * (main + (1 - main) * light[..., None]))


def replace_sky(im, mask, recipe, scene):
    b = recipe.backdrop
    kind = b["sky"]
    if kind == "保留原天空":
        return
    if not np.any(mask > 0.6):
        return
    s = recipe.factors()
    file = b["skyFile"] if kind == "自选天空" else ""
    plate = _plate(kind, file, stamp(file) if file else None)
    h, w = mask.shape
    H, W = im.shape[:2]
    y, x = np.where(mask > 0.55)
    horizon = float(np.clip(np.percentile(y, 99.6) / h, 0.09, 1.0))
    depth = max(1, round(h * horizon))
    p_h, p_w = plate.shape[:2]
    # Cover the visible sky only, with source offsets for portrait crops.
    aspect = w / depth
    crop_h = max(1, min(p_h, round(p_w / aspect)))
    crop_w = max(1, min(p_w, round(p_h * aspect)))
    left = max(0, round((p_w - crop_w) * (s["skyHorizontal"] * 0.5 + 0.5)))
    top = max(0, round((p_h - crop_h) * (s["skyVertical"] * 0.5 + 0.5)))
    part = plate[top : top + crop_h, left : left + crop_w]
    if b["skyFlip"]:
        part = part[:, ::-1]
    target = cv.resize(part, (w, depth)).astype(np.float32)
    target *= 2 ** (s["skyLight"] * 0.9)
    if s["skyBlur"]:
        target = blur(target, s["skyBlur"] * 14)
    if depth < h:
        target = cv.copyMakeBorder(target, 0, h - depth, 0, 0, cv.BORDER_REPLICATE)
    strength = s["skyOpacity"]
    old = rgb8(resize(im, w, h)).astype(np.float32)
    valid = mask > 0.75
    shift = 0
    if s["skyMatch"] and np.any(valid):
        diff = np.clip(np.mean(target[valid] - old[valid], axis=0), -58, 58)
        shift = diff * 0.53 * s["skyMatch"] * strength
    if s["skyReflection"] and depth < h - 4:
        pool = cv.resize(target[:depth][::-1], (w, h - depth))
        pool = blur(pool, max(3, w * 0.011))
        bg = old[depth:]
        light = gray(bg)
        influence = unit(1 - np.abs(light - 131) / 125) * s["skyReflection"] * 0.53
        if scene.parts:
            influence *= 1 - scene.mask("subject", w, h, depth, h)
        target[depth:] = pool
        mask = mask.copy()
        mask[depth:] = np.maximum(mask[depth:], influence)
    scale = maxval(im) / 255.0
    for a, z in stripes(im.shape, 500000):
        region = im[a:z]
        colour = region.astype(np.float32) / scale
        matte = sample(mask, W, H, a, z)[..., None] * strength
        replacement = sample(target, W, H, a, z)
        mixed = colour + (replacement - colour) * matte
        if not np.isscalar(shift):
            mixed += shift * (1 - matte) * unit(1 - np.abs(gray(colour) - 127) / 131)[..., None]
        region[:] = cast(mixed * scale, region)
