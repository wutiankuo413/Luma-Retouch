"""sRGB tonal adjustments, hue bands, point curves and reference colour matching."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np
from pixels import (
    blur,
    byte,
    cast,
    fit,
    gray,
    maxval,
    rgb8,
    sample,
    smoothstep,
    stripes,
    unit,
)
from recipe import BANDS, HSL_GROUPS, REGIONS, keys

HSL_KEYS = keys(HSL_GROUPS)
TONES = ("exposure", "low", "high", "contrast", "white", "black", "warm", "tint", "shadowsHue", "lightsHue")
HUES = np.float32([0, 30, 60, 119, 178, 230, 272, 320, 360])
PERCENT = [0.5, 3, 10, 25, 40, 55, 70, 85, 96, 99.5]


def _stats(rgb, mask=None):
    a = fit(rgb8(rgb), 480)
    space = cv.cvtColor(a, cv.COLOR_RGB2Lab).reshape((-1, 3))
    if mask is not None:
        valid = cv.resize(mask, (a.shape[1], a.shape[0]), interpolation=cv.INTER_LINEAR).reshape(-1) > 0.64
        if valid.sum() < 50:
            raise ValueError("选中区域太小，无法分析参考色彩。请换一张照片或选其他区域。")
        space = space[valid]
    l = space[:, 0]
    q = np.percentile(l, PERCENT)
    center = np.percentile(l, [16, 50, 84])
    groups = []
    mean = space.mean(0)
    for low, hi in ((0, center[0]), (center[0], center[2]), (center[2], 256)):
        sel = (l >= low) & (l < hi)
        groups.append(space[sel].mean(0).tolist() if sel.sum() >= 15 else mean.tolist())
    return dict(mean=mean.tolist(), sd=space.std(0).tolist(), q=q.tolist(), bands=groups)


def reference(rgb, scene=None):
    result = {"all": _stats(rgb)}
    if scene is not None:
        scene.ensure(rgb, masks=True)
        a = fit(rgb, 480)
        for name in REGIONS:
            if name in ("all", "paint"):
                continue
            try:
                result[name] = _stats(a, scene.mask(name, a.shape[1], a.shape[0]))
            except ValueError:
                pass
    return result


def _match_tables(src, ref, s):
    dst_q = np.float32(ref["q"])
    src_q = np.float32(src["q"])
    axis = np.arange(256, dtype=np.float32)
    # Damp extremes and repeated quantiles to prevent ringing and tonal inversions.
    src_q = src_q * 0.985 + np.linspace(1, 254, len(src_q)) * 0.015
    xp = np.r_[0, src_q, 255]
    lum = np.interp(axis, xp, np.r_[0, dst_q, 255])
    delta = np.clip(lum - axis, -60, 60)
    delta = cv.GaussianBlur(delta.astype(np.float32).reshape(1, -1), (21, 1), 4).ravel()
    delta *= s["matchLum"] * s["match"] * smoothstep(np.minimum(axis, 255 - axis) / 25)
    gain = np.clip(np.float32(ref["sd"][1:]) / np.maximum(np.float32(src["sd"][1:]), 2), 0.54, 1.76)
    gain = 1 + (gain - 1) * 0.75
    mean = np.float32(src["mean"][1:])
    offset = np.clip(np.float32(ref["mean"][1:]) - mean, -24, 24)
    src_b = np.float32(src["bands"])[:, 1:]
    ref_b = np.float32(ref["bands"])[:, 1:]
    shifts = np.clip(ref_b - src_b, -23, 23) * 0.52 + offset * 0.48
    lut = np.zeros((256, 3), np.float32)
    lut[:, 0] = delta
    for i in range(2):
        lut[:, i + 1] = np.interp(axis, src_q[[2, 5, 8]], shifts[:, i])
    return lut, mean, gain, s["matchColor"] * s["match"]


def match_colour(im, target, s, region=None):
    if not s["match"] or (not s["matchLum"] and not s["matchColor"]):
        return
    src = _stats(im, region)
    if isinstance(target, list):
        # Old presets only stored mean and standard deviation.
        m, sd = np.float32(target)
        q = (np.float32(src["q"]) - src["mean"][0]) * sd[0] / max(src["sd"][0], 1) + m[0]
        target = dict(mean=m, sd=sd, q=unit(q / 255) * 255, bands=[m] * 3)
    lut, m, r, amount = _match_tables(src, target, s)
    h, w = im.shape[:2]
    mul = maxval(im) / 255
    for a, b in stripes(im.shape, 390000):
        block = im[a:b]
        cur = block.astype(np.float32) / maxval(im)
        lab = cv.cvtColor(cur, cv.COLOR_RGB2Lab)
        level = byte(lab[:, :, 0] * 2.55)
        shifts = lut[level]
        lab[:, :, 0] += shifts[:, :, 0] / 2.55
        lab[:, :, 1:] += amount * ((lab[:, :, 1:] + 128 - m) * (r - 1) + shifts[:, :, 1:])
        color = cv.cvtColor(lab, cv.COLOR_Lab2RGB)
        if region is not None:
            blend = sample(region, w, h, a, b)
            color = cur + (color - cur) * blend[..., None]
        block[:] = cast(color * (mul * 255), im)


def _tone_table(s, n):
    v = np.linspace(0, 1, n, dtype=np.float32)
    bell = 4 * v * (1 - v)
    # An S-curve shoulder preserves the ordering of highlights at large positive EV.
    gain = 2 ** (s["exposure"] * 1.30)
    l = v * gain / (1 + v * (gain - 1))
    mid = 4 * l * (1 - l)
    l += mid * ((l - 0.5) * s["contrast"] * 0.75 + s["low"] * (1 - l) ** 3 * 0.49 + s["high"] * l**3 * 0.49)
    l += s["white"] * l**3 * 0.22 + s["black"] * (1 - l) ** 3 * 0.16
    l = np.maximum.accumulate(l)
    warm = s["warm"] * bell + (s["shadowsHue"] * (1 - v) + s["lightsHue"] * v) * bell
    tint = s["tint"] * bell
    offsets = np.stack((warm * 23 + tint * 9, -tint * 17, -warm * 27 + tint * 10), axis=1)
    return (((l - v) * 255)[:, None] + offsets).astype(np.float32)


def curve_table(points, size=256):
    """Shape-preserving cubic interpolation, including artistic inverted curves."""
    knots = sorted({max(0, min(255, int(x))): max(0, min(255, int(y))) for x, y in points}.items())
    if len(knots) < 2:
        return np.linspace(0, 1, size, dtype=np.float32)
    x, y = np.asarray(knots, dtype=np.float64).T / 255
    slopes = np.diff(y) / np.diff(x)
    tangents = np.zeros_like(x)
    tangents[0], tangents[-1] = slopes[0], slopes[-1]
    for i in range(1, len(x) - 1):
        a, b = slopes[i - 1], slopes[i]
        if a * b > 0:
            tangents[i] = 2 * a * b / (a + b)
    axis = np.linspace(0, 1, size)
    j = np.clip(np.searchsorted(x, axis) - 1, 0, len(x) - 2)
    dx = x[j + 1] - x[j]
    t = unit((axis - x[j]) / dx)
    vals = (
        (2 * t**3 - 3 * t * t + 1) * y[j]
        + (t**3 - 2 * t * t + t) * dx * tangents[j]
        + (-2 * t**3 + 3 * t * t) * y[j + 1]
        + (t**3 - t * t) * dx * tangents[j + 1]
    )
    return unit(vals).astype(np.float32)


def curves(im, points):
    if not points:
        return
    n = maxval(im) + 1
    master = curve_table(points.get("rgb", [(0, 0), (255, 255)]), n)
    m = np.rint((n - 1) * master).astype(np.int32)
    table = np.stack([curve_table(points[k], n)[m] if points.get(k) else master for k in "rgb"], axis=1)
    lut = np.rint(table * (n - 1)).astype(im.dtype)
    if n == 256:
        cv.LUT(im, lut[None, :, :], dst=im)
    else:
        for a, b in stripes(im.shape):
            for i in range(3):
                im[a:b, :, i] = lut[im[a:b, :, i], i]


@lru_cache(maxsize=4)
def _read_cube(path, stamp):
    file = Path(path)
    if file.suffix.lower() != ".cube" or file.stat().st_size > 40_000_000:
        raise ValueError("请选择标准 3D .cube 文件，最大 40 MB。")
    n = 0
    low, high = np.zeros(3, np.float32), np.ones(3, np.float32)
    rows = []
    with file.open(encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            values = line.split("#", 1)[0].strip().split()
            if not values:
                continue
            tag = values[0].upper()
            if tag == "TITLE":
                continue
            if tag == "LUT_3D_SIZE":
                n = int(values[1])
                if not 2 <= n <= 65:
                    raise ValueError("支持 2 至 65 阶的 3D LUT。")
            elif tag == "DOMAIN_MIN":
                low = np.float32(values[1:])
            elif tag == "DOMAIN_MAX":
                high = np.float32(values[1:])
            elif len(values) == 3 and len(rows) < 65**3:
                rows.append(values)
            else:
                raise ValueError("无法解析 3D LUT，请检查格式。")
    if not n or len(rows) != n**3 or low.shape != (3,) or high.shape != (3,) or np.any(high <= low):
        raise ValueError("LUT 尺寸或范围有误。")
    a = np.float32(rows)
    if not np.isfinite(a).all():
        raise ValueError("LUT 包含无效颜色。")
    return a.reshape(n, n, n, 3), low, high


def read_cube(path):
    return _read_cube(str(path), Path(path).stat().st_mtime_ns)


def apply_cube(im, path, strength):
    if strength <= 0 or not path:
        return
    data, low, high = read_cube(path)
    apply_table(im, data, low, high, strength)


def apply_table(im, data, low, high, strength):
    n = data.shape[0]
    flat = data.reshape(-1, 3)
    maximum = maxval(im)
    for y, end in stripes(im.shape, 400000):
        f = im[y:end].astype(np.float32) / maximum
        x = unit((f - low) / (high - low)) * (n - 1)
        # OpenCV remap quantizes coordinates to 1/32. Interpolate the eight
        # corners explicitly, including for very small 3D tables.
        base = np.minimum(x.astype(np.int32), n - 2)
        r, g, b = cv.split(base)
        idx = r + g * n + b * n * n
        dr, dg, db = (v[..., None] for v in cv.split(x - base.astype(np.float32)))

        def plane(off):
            a = flat[off] * (1 - dr) + flat[off + 1] * dr
            c = flat[off + n] * (1 - dr) + flat[off + n + 1] * dr
            return a + (c - a) * dg

        a = plane(idx)
        shifted = a + db * (plane(idx + n * n) - a)
        im[y:end] = cast((f + strength * (shifted - f)) * maximum, im)


def _hsl(f, s):
    h, l, sa = cv.split(cv.cvtColor(unit(f / 255), cv.COLOR_RGB2HLS))
    hue = unit(h / 360)
    c = np.maximum(0, np.minimum(1, sa * 6))
    # Circular interpolation across adjacent hue bands avoids seams around reds.
    anchor = np.linspace(0, 360, 1441)
    band = [b for b, _ in BANDS]
    idx = np.rint(hue * 1440).astype(np.int32)
    for prefix in ("h_", "s_", "l_"):
        offsets = [s[prefix + b] for b in band + [band[0]]]
        if not any(offsets):
            continue
        lut = np.interp(anchor, HUES, offsets).astype(np.float32)
        value = lut[idx] * c
        if prefix == "h_":
            h = (h + value * 32 + 360) % 360
        elif prefix == "s_":
            sa = unit(sa * (1 + value))
        else:
            l += value * 0.34 * (1 - np.abs(2 * l - 1))
    return cv.cvtColor(cv.merge([h, unit(l), sa]), cv.COLOR_HLS2RGB) * 255


def grade(im, values, mask=None):
    """An optional mask is registered to the full uncropped image."""
    s = {k: v * 0.01 for k, v in values.items()}
    h, w = im.shape[:2]
    tone = any(s[k] for k in TONES)
    hsl = any(s[k] for k in HSL_KEYS)
    sat = 1 + s["sat"]
    transform = s["sat"] or s["vibrance"] or s["fade"] or hsl or s["vignette"] or s["grain"]
    if not (tone or transform):
        return
    n = maxval(im)
    scale = n / 255
    if tone:
        lut = _tone_table(s, n + 1) * scale
    simple = not transform and mask is None and n == 255
    rng = np.random.default_rng(125) if s["grain"] else None
    for y, end in stripes(im.shape, 700000):
        block = im[y:end]
        if tone:
            gray_scale = gray(block)
            if n == 255:
                delta = cv.LUT(cv.cvtColor(gray_scale, cv.COLOR_GRAY2RGB), lut[None])
            else:
                delta = lut[gray_scale]
            if simple:
                cv.add(block, delta, dst=block, dtype=cv.CV_8U)
                continue
            f = cv.add(block, delta, dtype=cv.CV_32F)
        else:
            f = block.astype(np.float32)
        if scale != 1:
            f /= scale
        if hsl:
            f = _hsl(f, s)
        if s["sat"] or s["vibrance"]:
            lum = gray(f)
            if s["vibrance"]:
                r, g, b = cv.split(f)
                span = cv.max(cv.max(r, g), b) - cv.min(cv.min(r, g), b)
                amount = sat * (1 + s["vibrance"] * unit(1 - span / 135))
                base = cv.cvtColor(lum, cv.COLOR_GRAY2RGB)
                f = base + (f - base) * cv.cvtColor(amount, cv.COLOR_GRAY2RGB)
            else:
                f = cv.addWeighted(f, sat, cv.cvtColor(lum, cv.COLOR_GRAY2RGB), 1 - sat, 0)
        if s["fade"]:
            f = f * (1 - 0.24 * s["fade"]) + 44 * s["fade"]
        if s["vignette"]:
            dist = (np.arange(w, dtype=np.float32) / w - 0.5) ** 2 + (
                np.arange(y, end, dtype=np.float32)[:, None] / h - 0.5
            ) ** 2
            f *= 1 - s["vignette"] * unit((dist - 0.045) * 2.0)[..., None]
        if rng is not None:
            noise = rng.standard_normal((len(f), w), dtype=np.float32)
            f += (noise * s["grain"] * 15)[..., None]
        if scale != 1:
            f *= scale
        if mask is not None:
            alpha = sample(mask, w, h, y, end)
            f = block + (f - block) * alpha[..., None]
        cv.add(f, 0, dst=block, dtype=cv.CV_8U if n == 255 else cv.CV_16U)


def detail(im, values, mask=None):
    denoise = values.get("denoise", 0) * 0.01
    sharp = values.get("sharp", 0) * 0.01
    clarity = values.get("clarity", 0) * 0.01
    if not (denoise or sharp or clarity):
        return
    h, w = im.shape[:2]
    scale = maxval(im) / 255
    sigma = max(0.7, min(2.0, max(h, w) / 2700))
    if clarity:
        a = gray(rgb8(fit(im, 1200))).astype(np.float32)
        change = a - blur(a, 6.5)
        change *= unit((62 - np.abs(change)) / 40) * clarity * 0.88
    pad = max(6, round(4 * sigma))
    for y, end in stripes(im.shape, 900000):
        i, j = max(0, y - pad), min(h, end + pad)
        rows = im[i:j]
        block = im[y:end]
        if denoise:
            guide = gray(rows).astype(np.float32)
            smoothed = cv.ximgproc.guidedFilter(guide, rows.astype(np.float32), 3, (16 * scale) ** 2)
            smoothed = cv.GaussianBlur(smoothed, (3, 3), 0.55)
            f = cv.addWeighted(rows.astype(np.float32), 1 - denoise, smoothed, denoise, 0)
        else:
            f = rows
        if sharp:
            sm = cv.GaussianBlur(f, (0, 0), sigma)
            f = cv.addWeighted(f, 1 + sharp * 1.22, sm, -sharp * 1.22, 0)
        f = f[y - i : end - i]
        if clarity:
            d = sample(change, w, h, y, end) * scale
            f = cv.add(f, cv.cvtColor(d, cv.COLOR_GRAY2RGB), dtype=cv.CV_32F)
        if mask is not None:
            f = block + (f.astype(np.float32) - block) * sample(mask, w, h, y, end)[..., None]
        if f.dtype == im.dtype:
            block[:] = f
        else:
            cv.add(f, 0, dst=block, dtype=cv.CV_8U if im.dtype == np.uint8 else cv.CV_16U)
