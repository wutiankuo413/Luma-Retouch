"""Hair-aware trimap refinement, protected face areas and relative scene depth."""

from __future__ import annotations

import cv2 as cv
import numpy as np
from accelerator import runtime
from pixels import (
    blur,
    bounds,
    byte,
    fit,
    polygon,
    resize,
    rgb8,
    sample,
    smoothstep,
    unit,
    vector,
)
from vision import OVAL, face_box

MEAN = np.float32([0.485, 0.456, 0.406])
STD = np.float32([0.229, 0.224, 0.225])


def segment_face(image, face):
    """Classify only a face ROI. Do not infer identity, gender or age."""
    h, w = image.shape[:2]
    if vector(face * np.float32([w, h]), 10, 152) < 78:
        return None
    rect = face_box(face, image.shape, 1.56)
    x, y, u, v = bounds(rect, w, h)
    data = cv.resize(image[y:v, x:u], (512, 512), interpolation=cv.INTER_LINEAR)
    data = (data.astype(np.float32) / 255.0 - MEAN) / STD
    pred = runtime.run("parsing", data.transpose(2, 0, 1)[None])[0]
    labels = np.argmax(pred, axis=0).astype(np.uint8)
    pts = (face * [w, h] - [x, y]) * [512 / (u - x), 512 / (v - y)]
    oval = polygon(labels.shape, pts[OVAL], 3, 2)
    skin_mask = np.isin(labels, [1, 10]).astype(np.float32)
    visible = np.isin(labels, [1, 2, 3, 4, 5, 7, 8, 10, 11, 12, 13]).astype(np.float32)
    # Only trust a parsing result that overlaps the detected facial mesh.
    if np.sum(skin_mask * oval) < 0.095 * np.sum(oval):
        return None
    occluded = cv.dilate(1 - visible, np.ones((3, 3), np.uint8))
    light = cv.ximgproc.guidedFilter(
        cv.resize(image[y:v, x:u], (512, 512)).astype(np.float32) / 255, 1 - occluded, 4, 0.001
    )
    skin = unit(blur(skin_mask, 1.75)) * unit(light)
    keep = unit(0.7 * light + 0.3 * blur(1 - occluded, 2))
    # Parsing class 6 includes the entire lens. Admit skin seen through clear
    # lenses only where its chroma and local contrast agree with the cheek.
    lens = (labels == 6).astype(np.float32)
    if lens.any():
        y, cr, cb = cv.split(
            cv.cvtColor(cv.resize(image[y:v, x:u], (512, 512)), cv.COLOR_RGB2YCrCb).astype(np.float32)
        )
        cheek = (skin_mask > 0.5) & (oval > 0.8) & (y > 35) & (y < 236)
        if np.count_nonzero(cheek) > 64:
            dr = cr - np.median(cr[cheek])
            db = cb - np.median(cb[cheek])
            match = np.exp(-(dr * dr + db * db) / 340.0)
            grad = np.abs(y - blur(y, 2.35))
            barrier = cv.dilate(smoothstep((grad - 5) / 17), np.ones((3, 3), np.uint8))
            transparency = match * smoothstep((y - 26) / 49) * smoothstep((249 - y) / 41) * (1 - barrier)
            through = unit(blur(lens * transparency, 1.5)) * (1 - barrier)
            skin = np.maximum(skin, 0.84 * through)
            keep = np.maximum(keep, 0.85 * through)
    hair = np.isin(labels, [17, 18]).astype(np.uint8) * 255
    return rect, byte(skin * 255), byte(keep * 255), hair


def face_protection(scene, im):
    with scene.lock:
        for idx, f in enumerate(scene.faces):
            if idx in scene.parsing:
                continue
            try:
                scene.parsing[idx] = segment_face(im, f)
            except Exception as ex:
                scene.warn("面部遮挡保护改用基础蒙版", ex)
                scene.parsing[idx] = None


def occlusion_overlay(scene, im):
    h, w = im.shape[:2]
    m = np.zeros((h, w), np.float32)
    face_protection(scene, im)
    for idx, face in enumerate(scene.faces):
        value = scene.parsing.get(idx)
        if value is None:
            continue
        rect, _, keep, _ = value
        x, y, u, v = bounds(rect, w, h)
        region = polygon((v - y, u - x), face[OVAL] * [w, h] - [x, y], 2)
        blocked = 1 - resize(keep, u - x, v - y).astype(np.float32) / 255
        m[y:v, x:u] = np.maximum(m[y:v, x:u], region * blocked)
    return m


def depth_map(scene, im):
    """Depth Anything V2 returns relative inverse depth (1 is near)."""
    with scene.lock:
        if scene.distance is None:
            a = rgb8(fit(im, 1100))
            inp = (cv.resize(a, (518, 518)).astype(np.float32) / 255 - MEAN) / STD
            depth = runtime.run("depth", inp.transpose(2, 0, 1)[None])[0]
            near, far = np.percentile(depth, [98.5, 2.0])
            if near - far < 0.001:
                depth[:] = 0.5
            else:
                depth = unit((depth - float(far)) / float(near - far)).astype(np.float32)
            h, w = a.shape[:2]
            result = resize(depth, w, h)
            result = cv.ximgproc.guidedFilter(a.astype(np.float32) / 255, result, 6, 0.002)
            scene.distance = unit(result)
        return scene.distance


def _trimap(alpha, spread, guide=None):
    """0 and 1 are fixed classes, 0.5 is an unknown border region."""
    radius = max(2, round(max(alpha.shape) * (0.004 + spread * 0.00027)))
    k = cv.getStructuringElement(cv.MORPH_ELLIPSE, (1 + 2 * radius, 1 + 2 * radius))
    fg = cv.erode(np.uint8(alpha > 0.89), k)
    bg = cv.erode(np.uint8(alpha < 0.075), k)
    trim = np.full(alpha.shape, 0.5, np.float32)
    trim[fg > 0] = 1
    trim[bg > 0] = 0
    if guide is not None:
        unknown, known_fg, known_bg = guide
        trim[unknown > 0.17] = 0.5
        trim[known_fg > 0.55] = 1
        trim[known_bg > 0.55] = 0
    return trim


def _matte_one(photo, trim):
    """The fourth channel is a linear trimap; the first three channels are normalized RGB."""
    a = cv.resize(
        photo, (512, 512), interpolation=cv.INTER_AREA if max(photo.shape[:2]) > 512 else cv.INTER_LINEAR
    )
    x = np.empty((1, 4, 512, 512), np.float32)
    x[0, :3] = (a.astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)
    x[0, 3] = resize(trim, 512, 512, cv.INTER_NEAREST)
    out = runtime.run("vitmatte", x)[0, 0]
    return resize(unit(out), photo.shape[1], photo.shape[0])


def _tiles(n):
    if n <= 512:
        return [0]
    return list(np.rint(np.linspace(0, n - 512, int(np.ceil((n - 512) / 376)) + 1)).astype(int))


def _fine_matte(photo, trim, alpha):
    h, w = photo.shape[:2]
    acc = np.zeros((h, w), np.float32)
    weights = np.zeros_like(acc)
    for y in _tiles(h):
        for x in _tiles(w):
            sl = np.s_[y : y + 512, x : x + 512]
            segment = trim[sl]
            if np.count_nonzero(segment == 0.5) < 10 or np.max(segment) == np.min(segment):
                continue
            mat = _matte_one(photo[sl], segment)
            hh, ww = segment.shape
            ix, iy = np.arange(ww, dtype=np.float32), np.arange(hh, dtype=np.float32)
            ax = np.minimum(1, np.minimum(ix + 1, ww - ix) / 64)
            ay = np.minimum(1, np.minimum(iy + 1, hh - iy) / 64)
            weight = ax[None, :] * ay[:, None]
            acc[sl] += weight * mat
            weights[sl] += weight
    return np.where(weights > 0.00005, acc / np.maximum(weights, 0.00001), alpha)


def _prior(scene, im, mode, selection):
    h, w = im.shape[:2]
    if selection is not None:
        return resize(selection, w, h)
    if mode == "全图":
        return np.zeros((h, w), np.float32)
    m = scene.mask("subject", w, h)
    if scene.faces:
        # Restore disconnected skin, clothes and hair only near the portrait.
        body = scene.mask("body", w, h)
        hair = scene.mask("hair", w, h)
        face = scene.mask("face", w, h)
        clothes = scene.mask("clothes", w, h)
        sure = smoothstep((np.maximum.reduce([face, body, hair, clothes]) - 0.75) / 0.23)
        close = cv.dilate(np.uint8(m > 0.32), np.ones((25, 25), np.uint8))
        m = np.maximum(m, sure * close)
    return m


def _known(strokes, h, w):
    from effects import _path_mask

    fg = np.zeros((h, w), np.float32)
    bg = np.zeros_like(fg)
    unknown = np.zeros_like(fg)
    for mark in strokes:
        mode = mark["kind"]
        if mode not in ("edgeBrush", "foreground", "background"):
            continue
        (x, y, u, v), weight, r = _path_mask(fg.shape, mark)
        for name, m in (("edgeBrush", unknown), ("foreground", fg), ("background", bg)):
            inner = m[y:v, x:u]
            inner += (float(mode == name) - inner) * weight
    return (unknown, fg, bg)


def refined(scene, im, recipe, selection=None):
    """Cache only in memory and recompute when the user's foreground strokes change."""
    b = recipe.background
    mode = b["matte"]
    if b["isolate"] == "全图" and selection is None:
        mode = "快速"
    strokes = [
        m
        for m in recipe.strokes
        if m["kind"] in ("foreground", "background", "edgeBrush")
        or (selection is not None and m["kind"] in ("paint", "unpaint", "pick", "reject"))
    ]
    key = (mode, im.shape[:2], b["refineWidth"], b["isolate"], selection is not None, repr(strokes))
    with scene.lock:
        if scene.matte_cache and scene.matte_cache[0] == key:
            return scene.matte_cache[1]
        photo = rgb8(fit(im, 1580 if mode == "复杂遮挡" else 1280))
        h, w = photo.shape[:2]
        if not scene.parts and selection is None and b["isolate"] != "全图":
            raise ValueError("人物分区不可用，请检查模型或用画笔选取主体。")
        initial = _prior(scene, photo, b["isolate"], selection)
        manual = _known(strokes, h, w) if strokes else None
        if manual:
            _, fg, bg = manual
            initial = initial * (1 - bg - fg) + fg
        result = initial
        if mode != "快速" and np.any(initial > 0.52) and np.any(initial < 0.28):
            trim = _trimap(initial, b["refineWidth"], manual)
            try:
                if mode == "复杂遮挡":
                    full = _matte_one(photo, trim)
                    tile = _fine_matte(photo, trim, full)
                    prediction = 0.26 * full + 0.74 * tile
                else:
                    prediction = _matte_one(photo, trim)
                # Apply edge-aware refinement only to the uncertain band.
                prediction = np.where(trim == 0.5, prediction, trim).astype(np.float32)
                relaxed = cv.ximgproc.guidedFilter(photo.astype(np.float32) / 255, prediction, 4, 0.0005)
                pred = unit(prediction * 0.78 + relaxed * 0.22)
                soft = blur(np.float32(trim == 0.5), 1.6)
                result = initial + soft * (pred - initial) * (0.96 if mode == "复杂遮挡" else 0.84)
            except Exception as ex:
                scene.warn("精细边缘模型改用快速分割", ex)
        if manual:
            result = result * (1 - bg - fg) + fg
        result = unit(result).astype(np.float32)
        scene.matte_cache = (key, result)
    return result


def full_detail(matte, photo, mode):
    """Guided upsampling at export scale using overlapping rows to avoid strip seams."""
    h, w = photo.shape[:2]
    if mode == "快速" or max(h, w) < max(matte.shape) * 1.2:
        return matte
    radius = max(2, min(14, round(max(h, w) / max(matte.shape) * 1.6)))
    result = np.empty((h, w), np.float32)
    from pixels import stripes

    for a, b in stripes(photo.shape, 780000):
        top = max(0, a - 2 * radius - 2)
        end = min(h, b + 2 * radius + 2)
        weight = sample(matte, w, h, top, end)
        cut = weight[a - top : b - top]
        if np.max(cut) < 0.006 or np.min(cut) > 0.996:
            result[a:b] = cut
            continue
        guide = rgb8(photo[top:end]).astype(np.float32) / 255
        detail = cv.ximgproc.guidedFilter(guide, weight, radius, 0.00068)
        # Only the uncertain band follows high-resolution textures.
        uncertain = cv.dilate(
            np.float32((weight > 0.018) & (weight < 0.985)), np.ones((radius * 2 + 1,) * 2, np.uint8)
        )
        level = 0.83 if mode == "复杂遮挡" else 0.62
        corrected = unit(weight + (detail - weight) * uncertain * level)
        result[a:b] = corrected[a - top : b - top]
    return result
