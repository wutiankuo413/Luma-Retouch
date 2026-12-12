"""Content-aware inpainting for arbitrary freehand and semantic selections."""

from __future__ import annotations

import cv2 as cv
import numpy as np
from accelerator import runtime
from icc import SRGB, convert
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


def _model(scene, photo, mask, key, orientation):
    """Square, undistorted context with mirrored source and mask. No uploaded data."""
    h, w = photo.shape[:2]
    side = max(h, w)
    kx = int((side - w) * 0.5)
    ky = int((side - h) * 0.5)
    rgb = rgb8(photo)
    if kx or ky or h != w:
        border = (ky, side - h - ky, kx, side - w - kx, cv.BORDER_REFLECT_101)
        rgb = cv.copyMakeBorder(rgb, *border)
        mask = cv.copyMakeBorder(mask, *border)
    size = 512 if key == "lama_fast" else min(980, side)
    scaled = resize(rgb, size, size, cv.INTER_AREA if size < side else cv.INTER_LINEAR)
    m = resize(mask, size, size, cv.INTER_AREA if size < side else cv.INTER_NEAREST)
    m = np.uint8(m > 32)
    if not m.any() or np.all(m):
        raise ValueError("选区没有留下可参考的边缘，请缩小选区。")
    if orientation == 1:
        scaled = scaled[:, ::-1]
        m = m[:, ::-1]
    if orientation == 2:
        scaled = scaled[::-1]
        m = m[::-1]
    if orientation == 3:
        scaled = scaled.transpose(1, 0, 2)
        m = m.T
    cache = scene.repair_cache
    cache_key = (key, orientation, scaled.shape)
    saved = cache.get(cache_key)
    if saved is not None and np.array_equal(saved[1], m) and np.array_equal(saved[0], scaled):
        result = saved[2]
    else:
        if key == "lama_fast":
            output = runtime.run(
                key,
                scaled.transpose(2, 0, 1)[None].astype(np.float32) / 255,
                m[None, None].astype(np.float32),
            )
        else:
            output = runtime.run(key, scaled.transpose(2, 0, 1)[None], (1 - m[None, None]) * 255)
        result = output[0].transpose(1, 2, 0)
        if orientation == 1:
            result = result[:, ::-1]
        if orientation == 2:
            result = result[::-1]
        if orientation == 3:
            result = result.transpose(1, 0, 2)
        result = np.clip(result, 0, 255).astype(np.float32)
        if len(cache) >= 6:
            cache.pop(next(iter(cache)))
        cache[cache_key] = scaled.copy(), m.copy(), result
    prediction = resize(result, side, side, cv.INTER_CUBIC)
    return prediction[ky : ky + h, kx : kx + w].copy()


def _rings(mask, r):
    r = max(1, int(r))
    # Euclidean distance gives circular expansion with linear memory, even on large files.
    marked = cv.distanceTransform(mask, cv.DIST_L2, 5)
    outside = cv.distanceTransform(1 - mask, cv.DIST_L2, 5)
    return marked - outside + r


def _harmonic(photo, mask):
    """Multigrid continuation of smooth illumination and colour, no invented objects."""
    a = photo.astype(np.float32)
    known = np.float32(mask == 0)
    weighted = a * known[..., None]
    chain = []
    while min(known.shape) > 12:
        chain.append((weighted, known))
        known = cv.pyrDown(known)
        weighted = cv.pyrDown(weighted)
    value = weighted.sum((0, 1)) / max(0.001, known.sum())
    fill = np.full_like(weighted, value)
    for w, k in [(weighted, known), *reversed(chain)]:
        fill = resize(fill, w.shape[1], w.shape[0])
        f = 1 - k[..., None]
        for _ in range(6):
            fill = w + cv.GaussianBlur(fill, (5, 5), 1.12) * f
    return fill


def _restore_texture(pred, src, mask, distance, amount):
    """Borrow real fine luminance detail near the patch, never a second copy of the subject."""
    if not amount:
        return pred
    y = gray(src).astype(np.float32)
    residual = y - blur(y, 1.15)
    # Exclude structure and area edges from the texture pool.
    strength = cv.boxFilter(np.square(residual), -1, (9, 9))
    near = (distance < -3) & (distance > -62) & (strength < 140)
    if np.count_nonzero(near) < 80:
        return pred
    pool = np.clip(residual[near], -16, 16)
    target = float(np.median(np.sqrt(strength[near])))
    observed = gray(pred)
    sigma = np.sqrt(cv.boxFilter(np.square(observed - blur(observed, 1.15)), -1, (9, 9)))
    need = unit((target - sigma) / max(1, target)) * smoothstep(distance / 9) * amount
    if np.max(need) < 0.03:
        return pred
    rng = np.random.default_rng(412)
    noise = rng.choice(pool, size=y.shape)
    noise -= blur(noise, 0.85)
    return pred + noise[..., None] * need[..., None]


def _continuity(src, pred, d):
    # Score a narrow strip on both sides of the seam without looking inside the removed object.
    ring = (d > 0) & (d < 3)
    if not np.any(ring):
        return 0.0
    delta = np.abs(pred[ring] - src[ring].astype(np.float32))
    inside = (d >= 4) & (d < 10)
    outside = (d < -2) & (d > -8)
    if not inside.any() or not outside.any():
        return float(delta.mean())
    a = cv.cvtColor(pred.astype(np.float32), cv.COLOR_RGB2GRAY)
    b = cv.cvtColor(src.astype(np.float32), cv.COLOR_RGB2GRAY)

    def energy(m, mask):
        return np.mean(np.abs(cv.Laplacian(m, cv.CV_32F))[mask])

    return float(
        delta.mean() + 0.32 * np.percentile(delta, 92) + 0.38 * abs(energy(a, inside) - energy(b, outside))
    )


def _reconstruct(scene, src, binary, options, pad, strength):
    h, w = src.shape[:2]
    margin = max(1, pad)
    d = _rings(binary, margin)
    halo = 0.30 if options.get("shadow") else 0.08
    soft_width = max(1.25, margin * (halo + options["feather"] * 0.016))
    alpha = smoothstep((d - 1.25) / soft_width)
    mask = (d >= -1).astype(np.uint8) * 255
    if not np.any(alpha > 0.3):
        return src.astype(np.float32), np.zeros_like(alpha)
    if mask.mean() > 242:
        raise ValueError("周围可参考的内容不够，请缩小消除范围。")
    method = options["method"]
    if method == "纹理延展":
        pred = _harmonic(src, mask)
    else:
        deep = method == "大范围修复" or (method == "自动判断" and (mask.mean() > 8.9 or max(w, h) >= 325))
        key = "lama_fast" if deep else "erase"
        variant = options["variation"]
        try:
            pred = _model(scene, src, mask, key, variant)
        except Exception as ex:
            if method != "自动判断":
                raise
            scene.warn("消除模型切换至备用模型", ex)
            pred = _model(scene, src, mask, "erase" if deep else "lama_fast", variant)
        if deep and options.get("autoPick"):
            least = _continuity(src, pred, d)
            first = variant
            for j in (1, 3):
                try:
                    other = _model(scene, src, mask, key, (first + j) % 4)
                except Exception as exc:
                    scene.warn("消除比选未完成，保留已有方案", exc)
                    break
                score = _continuity(src, other, d)
                if score < least:
                    pred, least, variant = other, score, (first + j) % 4
        if options["passes"] > 1 and deep:
            # Give the second pass more of the already filled context. Only refine the interior.
            inner = max(2, round(min(h, w) * 0.025))
            m2 = (d >= inner + 2).astype(np.uint8) * 255
            if m2.sum() > 6000:
                detail = _model(scene, byte(pred), m2, "lama_fast", (variant + 1) % 4)
                mix = smoothstep((d - inner - 4) / max(inner, 4)) * 0.62
                pred = pred + (detail - pred) * mix[..., None]
        # Preserve lighting at the seam using the narrow outer ring (not the object colour).
        width = max(2.0, min(11.0, margin * 0.24))
        ring = unit(1.0 - np.abs(d - 1.0) / width) * unit(d / 2.0)
        ring = np.where(d > margin - 1, 0.0, ring).astype(np.float32)
        if np.any(ring):
            r = max(3.0, 0.021 * max(h, w))
            light = blur(np.clip(src - pred, -42, 42) * ring[..., None], r)
            weight = blur(ring, r)
            fade = unit(weight * 35) * unit(1 - d / (4 * r))
            pred += light / np.maximum(weight, 0.015)[..., None] * fade[..., None] * 0.7
    amount = options["texture"] * 0.01
    if amount > 0.5 and max(w, h) > 175:
        pred = borrowed_texture(pred, src, mask, d, (amount - 0.5) * 2.0)
    pred = _restore_texture(pred, src, mask, d, min(0.5, amount))
    return np.clip(pred, 0, 255), alpha * strength


def _components(binary, pad):
    """Split well-separated objects so each gets a high-resolution model pass."""
    h, w = binary.shape
    joined = cv.dilate(binary, cv.getStructuringElement(cv.MORPH_RECT, (max(9, pad * 3) | 1,) * 2))
    count, labels, stats, _ = cv.connectedComponentsWithStats(joined, 8)
    if count <= 2 or count > 14:
        return [binary]
    return [binary * (labels == i) for i in range(1, count) if stats[i, cv.CC_STAT_AREA] > 6]


def erase(im, selected, scene, options, *, protect=None, profile=SRGB, strength=1.0):
    """Apply only within a feathered halo around the selection, leaving all other pixels identical."""
    if selected is None:
        return
    H, W = im.shape[:2]
    h, w = selected.shape[:2]
    selected = unit(selected)
    if protect is not None:
        protect = resize(protect, w, h)
        selected *= 1 - protect
    # Keep the model's hole binary but composite each stroke at its own strength.
    # A five-percent brush must not be discarded by a global threshold.
    binary = np.uint8(selected > 0.018)
    if binary.mean() > 0.82:
        raise ValueError("选区过大，至少保留约五分之一画面作为参考。")
    if not binary.any():
        return
    if options.get("shadow"):
        # Project power as well as geometry, then dilate across the feather halo.
        selected = include_shadow(selected, im, options.get("direction", "自动"), options["shadow"])
        binary = np.uint8(selected > 0.018)
        if protect is not None:
            binary *= np.uint8(protect < 0.51)
        if binary.mean() > 0.91:
            raise ValueError("投影扩展过大，请调低投影范围。")
    _, _, bw, bh = cv.boundingRect(binary)
    pad = max(2, int(min(max(h, w) * 0.040, max(bw, bh) * 0.11) * options["padding"] * 0.01) + 2)
    strength_mask = cv.dilate(selected, cv.getStructuringElement(cv.MORPH_RECT, (pad * 2 + 3, pad * 2 + 3)))
    for island in _components(binary, pad + round(0.02 * max(w, h))):
        x0, y0, cw, ch = cv.boundingRect(island)
        if cw * ch < 4:
            continue
        # Include enough intact lines on all four sides to recover perspective.
        extra = 0.38 + 0.12 * (options["variation"] % 2)
        side = max(116, round(max(cw, ch) * (1 + 2 * extra) + 4 * pad))
        cx = x0 + cw * 0.5
        cy = y0 + ch * 0.5
        x = max(0, min(w - side, round(cx - side * 0.5)))
        y = max(0, min(h - side, round(cy - side * 0.5)))
        u = min(x + side, w)
        v = min(y + side, h)
        roi = im[round(y * H / h) : round(v * H / h), round(x * W / w) : round(u * W / w)]
        if min(roi.shape[:2]) < 4:
            continue
        # Crop in image-relative coordinates, bound analysis independently of export size.
        src = convert(fit(roi, 1420), profile, SRGB, np.uint8)
        ph, pw = src.shape[:2]
        m = resize(island[y:v, x:u], pw, ph, cv.INTER_NEAREST)
        img, alpha = _reconstruct(scene, src, m, options, max(2, round(pad * pw / (u - x))), strength)
        alpha *= resize(strength_mask[y:v, x:u], pw, ph)
        if protect is not None:
            alpha *= 1 - smoothstep(resize(protect[y:v, x:u], pw, ph))
        if profile != SRGB:
            mapped = convert(np.uint16(np.rint(img * 257)), SRGB, profile, np.uint16)
            img = mapped.astype(np.float32) / 257.0
        rh, rw = roi.shape[:2]
        for start, end in stripes(roi.shape, 600000):
            a = sample(alpha, rw, rh, start, end)
            if not np.any(a):
                continue
            buf = roi[start:end]
            colour = sample(img, rw, rh, start, end, cv.INTER_CUBIC) * (maxval(im) / 255)
            buf[:] = cast(buf + (colour - buf) * a[..., None], buf)


SHADOW_DIR = ("自动", "左下", "右下", "正下", "四周")


def include_shadow(mask, im, direction, amount):
    h, w = mask.shape
    binary = np.uint8(mask > 0.018)
    x, y, rw, rh = cv.boundingRect(binary)
    radius = max(1, round(max(rw, rh) * 0.225 * amount / 100))
    radius = min(radius, round(max(h, w) * 0.126))
    p = cv.distanceTransform(1 - binary, cv.DIST_L2, 5)
    if direction == "自动":
        src = gray(rgb8(resize(im, w, h))).astype(np.float32)
        mid = (p > 2) & (p < radius + 5)
        outer = (p > radius + 6) & (p < radius * 1.75 + 8)
        cols = np.arange(w)[None, :]
        scores = []
        for half in (cols < x + rw * 0.27, cols > x + rw * 0.73):
            inner = src[mid & half]
            rest = src[outer & half]
            scores.append(
                float(np.median(rest) - np.median(inner)) if min(inner.size, rest.size) > 20 else -5
            )
        direction = ("左下" if scores[0] > scores[1] else "右下") if max(scores) > 6 else "正下"
    if direction == "四周":
        return cv.dilate(mask, np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)) * (p <= radius)
    dx = {"左下": -radius, "右下": radius}.get(direction, 0)
    # Project onto adjacent surface. The footprint gets a little wider near the floor.
    swept = (
        cv.dilate(mask, np.ones((1, radius + 1), np.uint8), anchor=(radius if dx > 0 else 0, 0))
        if dx
        else mask
    )
    foot = cv.dilate(
        mask,
        np.ones((max(2, radius // 2), max(3, radius + 1)), np.uint8),
        anchor=(radius // 2, max(1, radius // 2 - 1)),
    )
    bottom = np.arange(h)[:, None] > (y + rh * 0.81)
    return np.maximum(np.maximum(mask, swept), foot * bottom)


def borrowed_texture(pred, src, binary, distance, strength):
    """Rebuild high-frequency texture using nearby unmasked examples.

    Use small overlapping, feathered luminance patches. Coarse structure and all
    colours stay with the generative fill. The donor search never uses the hole.
    """
    if strength <= 0:
        return pred
    h, w = binary.shape
    radius = max(5, min(11, round(max(w, h) / 105)))
    if min(h, w) < radius * 5:
        return pred
    k = 2 * radius + 1
    y = gray(src).astype(np.float32)
    estimate = gray(pred).astype(np.float32)
    known = (binary == 0).astype(np.uint8)
    safe = cv.erode(known, np.ones((k + 6, k + 6), np.uint8))
    yy, xx = np.mgrid[radius + 2 : h - radius - 2 : radius, radius + 2 : w - radius - 2 : radius]
    valid = safe[yy, xx] > 0
    centers = distance[yy, xx] > radius * 1.15
    if not centers.any() or np.sum(valid) < 10:
        return pred
    edge = int(max(12, min(w, h) * 0.28))
    donors = valid & (distance[yy, xx] > -edge)
    if donors.sum() < 30:
        donors = valid

    def features(rgb, y):
        trend = blur(y, 3.6)
        broad = blur(y, 11.0)
        colour = cv.cvtColor(rgb.astype(np.float32) / 255, cv.COLOR_RGB2YCrCb)
        tone = blur(colour[:, :, 1:], 3.5)
        weight = cv.Sobel(trend, cv.CV_32F, 1, 0) + cv.Sobel(trend, cv.CV_32F, 0, 1)
        return np.stack(
            [
                broad[yy, xx] * 0.63,
                160 * tone[yy, xx, 0],
                160 * tone[yy, xx, 1],
                (trend[yy, xx] - broad[yy, xx]) * 0.93,
                trend[yy, xx - radius] - trend[yy, xx + radius],
                trend[yy - radius, xx] - trend[yy + radius, xx],
                0.4 * weight[yy, xx],
                xx * 21 / w,
                yy * 21 / h,
            ],
            axis=-1,
        ).astype(np.float32)

    database = features(src, y)[donors]
    targets = features(pred, estimate)[centers]
    dists, ids = cv.batchDistance(targets, database, cv.CV_32F, normType=cv.NORM_L2SQR, K=3)
    texture = y - blur(y, 1.7)
    texture -= 0.33 * (y - blur(y, 0.63))
    high = estimate - blur(estimate, 1.7)
    env = np.sqrt(cv.blur(texture**2, (k, k)))
    level = np.sqrt(cv.blur(high**2, (k, k)))
    coverage = unit((env.mean() + 1.0 - level) / (env.mean() + 1))
    ty, tx = yy[centers], xx[centers]
    ry, rx = yy[donors], xx[donors]
    detail = np.zeros_like(y)
    count = np.zeros_like(y)
    window = np.outer(np.hanning(k), np.hanning(k)).astype(np.float32)
    for i, (t, u) in enumerate(zip(ty, tx)):
        if dists[i, 0] > 900:
            continue
        ind = ids[i, 0]
        if len(ids[i]) > 1 and dists[i, 1] - dists[i, 0] < 8 and i % 3 == 2:
            ind = ids[i, 1]
        v, s = ry[ind], rx[ind]
        amp = env[v, s]
        if amp < 0.35 or amp > 16:
            continue
        source = texture[v - radius : v + radius + 1, s - radius : s + radius + 1]
        area = np.s_[t - radius : t + radius + 1, u - radius : u + radius + 1]
        gain = min(1.0, 5.7 / max(amp, 0.01)) * (1 - dists[i, 0] / 1000.0)
        detail[area] += np.clip(source, -16, 16) * window * gain
        count[area] += window
    fraction = smoothstep(distance / (radius * 2)) * coverage * strength
    return np.clip(pred + (fraction * detail / np.maximum(0.1, count))[..., None], 0, 255)
