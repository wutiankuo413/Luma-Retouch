"""Background-only treatments with one shared foreground matte.

Smooth colours and lens effects are evaluated separately from retouching. The
unblurred subject is composited once at the very end, including on a new backdrop.
"""

from __future__ import annotations

import cv2 as cv
import numpy as np
from colors import detail, grade
from effects import _backdrop, _empty_bg
from icc import SRGB, convert
from matting import depth_map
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
from recipe import BACKGROUND_STYLES, DEFAULT

MAPPING = {
    "brightness": "exposure",
    "contrast": "contrast",
    "temperature": "warm",
    "tint": "tint",
    "saturation": "sat",
    "highlights": "high",
    "shadows": "low",
    "clarity": "clarity",
}


def active(r):
    b = r.background
    return (
        any(r.local.get("back", {}).values())
        or b["style"] != "原色"
        or any(b[k] for k in (*MAPPING, "depth", "falloff", "dehaze", "grade"))
    )


def suggest(im, mask):
    # A starting point for people who don't want to choose a photographic style.
    a = rgb8(fit(im, 500))
    h, w = a.shape[:2]
    background = resize(mask, w, h) < 0.24
    if background.sum() < 100:
        return dict(style="奶油柔焦", strength=23, brightness=0, depth=0)
    y = gray(a)[background]
    med = float(np.median(y))
    contrast = float(np.percentile(y, 93) - np.percentile(y, 9))
    colour = a[background].astype(np.float32)
    green = float(np.mean((colour[:, 1] > colour[:, 0] * 1.06) & (colour[:, 1] > colour[:, 2] * 1.11)))
    chroma = float(np.median(np.ptp(colour, axis=1)))
    if green > 0.22:
        style = "通透绿意"
    elif med > 179 and chroma < 35:
        style = "纯净棚拍"
    elif med < 73:
        style = "青橙电影"
    elif chroma > 60:
        style = "清冷蓝灰"
    else:
        style = "奶油柔焦"
    return dict(
        style=style,
        strength=45 if green > 0.22 else 32,
        depth=28 if np.any(mask > 0.65) and contrast > 68 else 0,
        falloff=11 if med > 58 else 4,
        highlights=-17 if np.mean(y > 226) > 0.06 else -6,
        saturation=-12 if chroma > 67 else -3,
        brightness=-7 if med > 142 else 3 if med < 67 else 0,
    )


def _disk_filter(a, r):
    """Normalized circular point spread, at a bounded processing scale."""
    r = max(1.0, r)
    ratio = min(1.0, 10 / r)
    h, w = a.shape[:2]
    small = resize(a, max(3, round(w * ratio)), max(3, round(h * ratio)), cv.INTER_AREA)
    rr = max(1, int(round(r * ratio)))
    cy, cx = np.ogrid[-rr : rr + 1, -rr : rr + 1]
    kernel = unit(rr + 0.5 - np.sqrt(cx * cx + cy * cy)).astype(np.float32)
    kernel /= kernel.sum()
    mixed = cv.filter2D(small, cv.CV_32F, kernel, borderType=cv.BORDER_REFLECT_101)
    return resize(mixed, w, h)


def lens(src, mask, dep, b):
    """Depth-layered disk blur with edge-aware normalized convolution and highlight lift."""
    h, w = src.shape[:2]
    sky = resize(dep, w, h)
    # Keep highly uncertain hair boundary out of the background samples.
    weight = 1 - smoothstep((mask - 0.04) / 0.45)
    if b["focus"] is not None:
        u, v = b["focus"]
        x, y = min(w - 1, max(0, int(w * u))), min(h - 1, max(0, int(h * v)))
        focal = float(np.median(sky[max(0, y - 3) : y + 4, max(0, x - 3) : x + 4]))
    elif (mask > 0.6).sum() > 80:
        focal = float(np.median(sky[mask > 0.6]))
    else:
        focal = float(np.median(sky))
    power = b["depth"] * 0.01
    transition = b["transition"] * 0.01
    spread = unit((np.abs(sky - focal) - (0.008 + 0.095 * transition)) / (0.18 + 0.53 * transition))
    if b["focus"] is None and (mask > 0.6).any():
        spread = np.maximum(spread, 0.22 * (1 - mask))
    amount = power * (0.17 + 0.83 * power) * (1.0 * spread**0.82)
    size = min(72, max(h, w) * 0.051)
    radius = amount * size
    lum = gray(src) / 255
    glow = smoothstep((lum - 0.69) / 0.28)
    boost = b["flare"] * 0.01
    light = 1 + glow * boost * 5
    # Exclude the subject before gathering local radiance. Avoid dark rims in bright scenes.
    rgb = np.power(unit(src / 255), 1.9)
    combined = np.dstack((rgb * (weight * light)[..., None], weight * light)).astype(np.float32)
    out = src.copy()
    prev = 0.0
    for r in (1.45, 3.6, 7.5, 15.5, 32, 65, 92):
        if prev > radius.max():
            break
        v = _disk_filter(combined, r)
        den = v[..., 3]
        rgb = unit(v[:, :, :3] / np.maximum(den, 0.0001)[..., None])
        layer = np.power(rgb, 1 / 1.9) * 255
        ratio = (unit((radius - prev) / (r - prev)) * unit(den * 64))[..., None]
        out += (layer - out) * ratio
        prev = r
    return out, unit(radius / 1.8)


def _tone(b, work):
    v = b["tone"].strip().lstrip("#")
    c = np.uint8([int(v[i : i + 2], 16) for i in (0, 2, 4)]).reshape(1, 1, 3)
    rgb = convert(c, SRGB, work, np.uint16).astype(np.float32) / 257
    return rgb - rgb.mean()


def _atmosphere(img, b, work):
    strength = b["grade"] * 0.01
    hue = _tone(b, work) if strength else 0
    shade = b["falloff"] * 0.01
    haze = b["dehaze"] * 0.01
    if not any((strength, shade, haze)):
        return
    H, W = img.shape[:2]
    scale = maxval(img) / 255
    if haze:
        source = fit(img, 850).astype(np.float32) / scale
        dark = np.min(source, axis=2)
        dark = blur(cv.erode(dark, np.ones((9, 9), np.uint8)), 6) / 255.0
    for i, j in stripes(img.shape, 620000):
        rows = img[i:j]
        q = rows.astype(np.float32) / scale
        l = unit(gray(q) / 255)
        if strength:
            q += hue * (4 * l * (1 - l))[..., None] * (strength * 0.83)
        if shade:
            x = (np.arange(W, dtype=np.float32) / W - 0.5) ** 2
            y = (np.arange(i, j, dtype=np.float32) / H - 0.5) ** 2
            q *= 1 - shade * 0.86 * smoothstep((x[None, :] + y[:, None] - 0.025) / 0.42)[..., None]
        if haze:
            d = sample(dark, W, H, i, j)
            v = unit(d * 1.8)[..., None]
            if haze > 0:
                q = (q - 190.0) * (1 + 0.52 * v * haze) + 190
            else:
                q += (237 - q) * (-haze * 0.47) * (0.4 + 0.6 * v)
        rows[:] = cast(q * scale, img)


def _styled(im, r, work):
    b = r.background
    style = BACKGROUND_STYLES.get(b["style"], {})
    mix = b["strength"] * 0.01
    if style and mix:
        style_params = DEFAULT | {k: round(value * mix) for k, value in style.items()}
        grade(im, style_params)
        detail(im, style_params)
    params = {v: b[k] for k, v in MAPPING.items()}
    params["exposure"] = params["exposure"] + r.params["bgLight"] * 0.56
    params["sat"] = max(-100, min(100, params["sat"] + r.params["bgSat"]))
    if any(params.values()):
        grade(im, DEFAULT | params)
        detail(im, params)
    _atmosphere(im, b, work)
    local = r.local.get("back")
    if local and any(local.values()):
        grade(im, DEFAULT | local)
        detail(im, local)


def process(im, mask, scene, recipe, original, work, cache=None):
    """Build the final background in working RGB at output resolution."""
    H, W = im.shape[:2]
    b = recipe.background
    s = recipe.factors()
    scale = maxval(im) / 255
    replaced = recipe.backdrop["kind"] != "原背景"
    if replaced:
        target = _backdrop(recipe.backdrop, W, H)
        target = convert(byte(target), SRGB, work, im.dtype)
        bg = resize(target, W, H, cv.INTER_LINEAR).copy()
    else:
        bg = im.copy()
    blur_key = (
        s["backBlur"],
        s["clean"],
        b["depth"],
        b["focus"],
        b["flare"],
        b["transition"],
        replaced,
        work,
    )
    stored = cache.get("lens_output") if cache is not None else None
    if stored and stored[0] == blur_key and np.array_equal(stored[1], bg) and np.array_equal(stored[2], mask):
        bg = stored[3].copy()
    elif s["backBlur"] or s["clean"] or b["depth"]:
        if cache is not None:
            raw_input = bg.copy()
        reduced = fit(bg, 1250)
        sh, sw = reduced.shape[:2]
        alpha = resize(mask, sw, sh) if not replaced else np.zeros((sh, sw), np.float32)
        data = reduced.astype(np.float32) / scale
        amount = np.zeros_like(alpha)
        if s["clean"] or s["backBlur"]:
            soft = _empty_bg(reduced, alpha, s)
            flat = unit((66 - np.abs(gray(soft) - gray(data))) / 40)
            amount = unit(flat * s["clean"] + 3 * s["backBlur"])
            data += (soft - data) * amount[..., None]
        if b["depth"]:
            # A replacement image has no shared depth with the original, so use a single plane.
            if replaced:
                r = max(1, b["depth"] * 0.01 * max(sw, sh) * 0.035)
                data = _disk_filter(data, r)
                amount = np.ones_like(amount)
            else:
                dep = depth_map(scene, original)
                data, blur_amount = lens(data, alpha, dep, b)
                amount = np.maximum(amount, blur_amount)
        # Preserve full-resolution texture anywhere that is optically in focus.
        if max(H, W) == max(sh, sw):
            bg[:] = cast(data * scale, bg)
        else:
            residual = reduced.astype(np.float32) / scale
            for i, j in stripes(im.shape, 650000):
                chunk = bg[i:j]
                layer = sample(data, W, H, i, j, cv.INTER_CUBIC)
                original_small = sample(residual, W, H, i, j, cv.INTER_CUBIC)
                layer += (chunk.astype(np.float32) / scale - original_small) * (
                    1 - sample(amount, W, H, i, j)
                )[..., None]
                chunk[:] = cast(layer * scale, bg)
        if cache is not None:
            cache["lens_output"] = (blur_key, raw_input, mask, bg.copy())
    _styled(bg, recipe, work)
    return bg
