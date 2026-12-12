"""Frequency-preserving portrait correction maps and opt-in makeup."""

from collections import OrderedDict
from threading import RLock

import cv2 as cv
import numpy as np
from pixels import (
    blur,
    disk,
    fit,
    gray,
    polygon,
    rgb8,
    sample,
    smoothstep,
    soften,
    stripes,
    unit,
    vector,
)
from vision import BROWS, EYES, INNER, MOUTH, OVAL

_lock = RLock()
_cache = OrderedDict()
_CAP = 128 * 1024 * 1024


def flush():
    with _lock:
        _cache.clear()


def _project(data, source_rect, rect, w, h):
    x, y, u, v = rect
    i, j, k, l = source_rect
    rows, cols = data.shape[:2]
    sx, sy = cols / (k - i), rows / (l - j)
    ax, ay = (u - x) / w * sx, (v - y) / h * sy
    m = np.float32([[ax, 0, (x - i) * sx + (ax - 1) * 0.5], [0, ay, (y - j) * sy + (ay - 1) * 0.5]])
    return cv.warpAffine(
        data, m, (w, h), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP, borderMode=cv.BORDER_REPLICATE
    )


def _layers(patch, p, rect, pred, semantic, visibility=None):
    h, w = patch.shape[:2]
    width = vector(p, 234, 454)
    d = max(width, 0.61 * vector(p, 10, 152))

    def shape(idx, blur_r=0.008, pad=0):
        return polygon((h, w), p[idx], d * blur_r, d * pad)

    def combine(polys, r=0.008, pad=0):
        return np.maximum.reduce([shape(idx, r, pad) for idx in polys])

    axis = p[263] - p[33]
    angle = float(np.degrees(np.arctan2(axis[1], axis[0])))
    vertical = (p[152] - p[10]) / max(vector(p, 10, 152), 1)

    def ellipse(center, a, b, soft=0.42):
        return disk((h, w), center, d * a, d * b, angle, soft)

    y, cr, cb = cv.split(cv.cvtColor(patch, cv.COLOR_RGB2YCrCb).astype(np.float32))
    oval = shape(OVAL, 0.025, 0.004)
    eye = combine(EYES, 0.005)
    brow = combine(BROWS, 0.01)
    cavity = shape(INNER, 0.003)
    lips = shape(MOUTH, 0.005) * (1 - cavity)
    guard = combine([*EYES, *BROWS, MOUTH, [98, 2, 327, 294, 4, 64]], 0.013, 0.012)
    sample_mask = (oval > 0.91) & (guard < 0.08) & (y > 25) & (y < 246)
    if sample_mask.sum() < 24:
        return {}
    center_cr, center_cb = np.median(cr[sample_mask]), np.median(cb[sample_mask])
    dist = (cr - center_cr) ** 2 + (cb - center_cb) ** 2
    weight = soften(unit((y - 15) / 46) * unit((256 - y) / 29) * unit((1680 - dist) / 1170), 0.008 * d)
    if semantic is not None:
        face_mask = _project(semantic, (0, 0, 1, 1), rect, w, h).astype(np.float32) / 255
        weight *= 0.27 + 0.73 * blur(unit(face_mask * 1.5), d * 0.009)
    if visibility is not None:
        face_rect, skin_pred, visible, _ = visibility
        visible = _project(visible, face_rect, rect, w, h).astype(np.float32) / 255
        visible = blur(visible, max(1, d * 0.0035))
        weight *= unit(_project(skin_pred, face_rect, rect, w, h).astype(np.float32) / 255)
        eye *= visible
        lips *= visible
        brow *= visible
        cavity *= visible
    skin = oval * (1 - guard) * weight
    fine = blur(y, d * 0.0022)
    local = blur(y, d * 0.010)
    mid = blur(y, d * 0.034)
    residual = y - fine
    var = np.maximum(blur(fine * fine, d * 0.034) - mid * mid, 0)
    even = (mid - local) * (330 / (var + 330))
    # Attenuate only small excursions, leaving structure, stubble and flyaway hair intact.
    detail = local - fine
    edge = unit((38 - np.abs(detail)) / 23) * unit((36 - np.abs(residual)) / 23)
    smooth = (detail * 0.87 - residual * 0.42) * edge
    red = cr - blur(cr, d * 0.016)
    spot_hint = unit((detail - 4 + np.maximum(0, red) * 1.35) / 10) * unit((36 - detail) / 14)
    spot_hint = soften(cv.dilate(spot_hint, np.ones((3, 3), np.uint8)), d * 0.0021)
    # Retain the original contrast of compact dark, non-red skin marks.
    # A local black-hat filter suppresses extended shading from facial contours.
    radius = max(2, round(0.012 * d))
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    blackhat = cv.morphologyEx(fine, cv.MORPH_BLACKHAT, kernel)
    dots = unit((blackhat - 6) / 16) * unit((7 - red) / 5) * unit((mid - y - 4) / 12)
    marks = soften(cv.dilate(dots, np.ones((3, 3), np.uint8)), max(0.6, d * 0.002))

    # Isolated texture valleys with red chroma are better blemish candidates
    # than eyelashes, spectacle rims or long deep furrows.
    def shifted(a, direction, distance):
        dx, dy = direction * distance * d
        return cv.warpAffine(
            a, np.float32([[1, 0, -dx], [0, 1, -dy]]), (w, h), borderMode=cv.BORDER_REFLECT_101
        )

    horizontal = axis / max(1, float(np.linalg.norm(axis)))

    def valley(a, direction, amount):
        left = shifted(a, direction, -amount)
        right = shifted(a, direction, amount)
        return 0.5 * (left + right) - 0.19 * np.abs(right - left) - a

    compact = unit((np.minimum(valley(fine, horizontal, 0.019), valley(fine, vertical, 0.019)) - 1.5) / 7)
    red_defect = unit((red - 1.0) / 8) * compact * edge * skin * spot_hint
    clean = skin * spot_hint * compact * (local - y) * 0.72 + red_defect * (local - y) * 0.21
    frame_protect = unit((36 - np.abs(detail)) / 24) * unit((24 - np.abs(residual)) / 15)
    clean *= frame_protect
    correction = skin * even * 0.98
    # Blend-map displacement is proportional to the available channel headroom.
    neural_chroma = None
    fix_chroma = (-red_defect * red * 0.79, red_defect * (blur(cb, d * 0.015) - cb) * 0.65)
    if pred:
        blend = (_project(pred.blend, pred.box, rect, w, h).astype(np.float32) - 127.5) / 255
        rgb = patch.astype(np.float32)
        delta = 2 * blend * rgb * (1 - rgb / 255)
        delta = np.clip(delta, -33, 33)
        correction = gray(delta) * skin + 0.30 * skin * even
        neural_chroma = (
            (delta[:, :, 0] - gray(delta)) * 0.713 * skin,
            (delta[:, :, 2] - gray(delta)) * 0.564 * skin,
        )
        if pred.spots is not None:
            spots = _project(pred.spots, pred.box, rect, w, h).astype(np.float32) / 255
            fill = _project(pred.repair, pred.box, rect, w, h)
            fy, fr, fb = cv.split(cv.cvtColor(fill, cv.COLOR_RGB2YCrCb).astype(np.float32))
            # For outliers, prefer the low-frequency neighbourhood over a color discontinuity.
            fy = local + np.clip(fy - local, -18, 18)
            trusted = skin * spots * unit((49 - np.abs(residual)) / 27)
            clean = trusted * np.clip(fy - y + 0.24 * residual, -37, 48) + clean * (1 - spots) * 0.78
            fix_chroma = (
                trusted * np.clip(fr - cr, -18, 18) + fix_chroma[0] * (1 - spots),
                trusted * np.clip(fb - cb, -18, 18) + fix_chroma[1] * (1 - spots),
            )

    under = np.zeros((h, w), np.float32)
    cheeks = np.zeros_like(under)
    bags = np.zeros_like(under)
    mascara = np.zeros_like(under)
    shadow = np.zeros_like(under)
    folds = np.zeros_like(under)
    for k, (bottom, side, mouth, nostril) in enumerate(((145, 50, 61, 98), (374, 280, 291, 327))):
        offset = p[bottom] + vertical * d * 0.061
        eye_span = vector(p, 33, 133) if not k else vector(p, 263, 362)
        under += ellipse(offset, float(np.clip(eye_span / d * 0.84, 0.077, 0.156)), 0.081, 0.78)
        bags += ellipse(offset + vertical * d * 0.026, 0.135, 0.055, 0.45)
        cheeks += ellipse((p[side] + p[bottom]) * 0.5 + vertical * d * 0.102, 0.124, 0.093, 0.72)
        eyelid = p[EYES[k][:9]]
        line = np.zeros_like(under)
        cv.polylines(line, [np.rint(eyelid).astype(np.int32)], False, 1.0, max(1, int(d * 0.008)))
        mascara += blur(line, d * 0.004)
        shadow += ellipse(eyelid.mean(0) - vertical * d * 0.031, 0.112, 0.042, 0.62)
        line.fill(0)
        outward = horizontal * d * (-1 if not k else 1)
        start = p[nostril] + outward * 0.019 + vertical * d * 0.004
        control = 0.57 * p[nostril] + 0.43 * p[mouth] + outward * 0.076 - vertical * d * 0.016
        end = p[mouth] + outward * 0.041 + vertical * d * 0.045
        t = np.linspace(0, 1, 18, dtype=np.float32)[:, None]
        crease = start * (1 - t) ** 2 + control * (2 * t * (1 - t)) + end * t * t
        cv.polylines(line, [np.rint(crease).astype(np.int32)], False, 1.0, max(1, int(d * 0.055)))
        folds += blur(line, d * 0.020)
    forehead = ellipse(p[10] + vertical * d * 0.173, 0.34, 0.16, 0.51)
    bridge = ellipse(p[6], 0.063, 0.188, 0.66)
    temple = ellipse(p[234], 0.165, 0.32, 0.70) + ellipse(p[454], 0.165, 0.32, 0.70)
    iris = np.zeros_like(under)
    for i, indices in [(468, EYES[0]), (473, EYES[1])]:
        if len(p) > i + 4:
            rad = np.mean(np.linalg.norm(p[i + 1 : i + 5] - p[i], axis=1))
            iris += disk((h, w), p[i], rad, rad, 0, 0.15)
        else:
            iris += ellipse(p[indices].mean(0), 0.045, 0.045, 0.2)
    iris = unit(iris) * eye
    whites = (eye - iris) * unit((y - 40) / 88) * unit((245 - y) / 60)
    teeth = cavity * unit((y - 73) / 78) * unit((153 - cr) / 13)
    specular = unit((y - np.percentile(y[sample_mask], 72) - 5) / 35) * unit((y - mid + 8) / 18)
    skin_light = skin * (4 * unit(y / 255) * unit(1 - y / 255)) * smoothstep((252 - y) / 84) * 37
    folds_delta = (
        np.clip(0.76 * valley(local, horizontal, 0.043) + 0.38 * detail - 0.85, 0, 24) * frame_protect
    )
    cheek_ref = shifted(local, vertical, 0.080)
    shade = np.clip(0.52 * cheek_ref + 0.48 * mid - local - 1, 0, 40)
    eye_lift = skin * unit(under) * frame_protect * (0.71 * shade + 0.22 * np.clip(detail, 0, 14))
    # Retain microtexture. Dodge and burn uneven patches while preserving the
    # facial planes and the brightest catchlights.
    planes = blur(y, d * 0.076)
    depth = planes - mid
    local_light = skin * frame_protect * (0.75 * even + 0.56 * depth / (1 + depth**2 / 600))
    local_light += (
        skin * frame_protect * np.clip((165 - planes) * 0.24 + 2, 0, 18) * smoothstep((242 - y) / 75)
    )
    local_light -= skin * unit((mid - 175) / 49) * np.maximum(0, mid - planes) * 0.32
    y_maps = dict(
        ai=correction,
        blemish=clean,
        smooth=skin * smooth,
        even=skin * even * 1.15,
        texture=skin * residual * 0.95,
        under=eye_lift,
        refine=local_light,
        eyeBag=skin * bags * frame_protect * np.clip((mid - local) * 0.98, -9, 16),
        shine=-skin * specular * np.clip((y - mid) * 0.74 + 13, 0, 38),
        folds=skin * unit(folds) * folds_delta,
        browLines=skin * forehead * edge * detail * 1.11,
        light=skin_light,
        contour=skin * (12 * bridge + 6 * cheeks - 15 * temple),
        eyes=eye * (16 + 0.68 * (y - blur(y, 0.005 * d))) * unit(y / 45),
        whites=whites * (252 - y) * 0.28,
        iris=iris * (np.clip(y - blur(y, 0.009 * d), -16, 23) * 1.35 + unit((y - 25) / 80) * 11),
        teeth=teeth * (255 - y) * 0.4,
        lip=-lips * (0.05 * y + 3.3),
        lipGlow=lips * unit((y - blur(y, d * 0.022) + 1) / 23) * 27,
        blush=cheeks * skin * 2.2,
        brow=-brow * np.minimum(37, y * 0.33),
        liner=-mascara * np.minimum(55, y * 0.45),
        shadow=-shadow * skin * 26,
    )
    if visibility is not None:
        y_maps["liner"] *= visible
    return dict(
        y=y_maps,
        luminosity=y,
        skin=skin,
        cr=(center_cr - cr) * skin,
        cb=(center_cb - cb) * skin,
        neur=neural_chroma,
        repair=fix_chroma,
        red=skin * unit((cr - center_cr + 7) / 12) * 10,
        teeth=(teeth * (128 - cr), teeth * (128 - cb)),
        whites=(whites * (128 - cr), whites * (128 - cb)),
        lips=lips,
        blush=cheeks * skin,
        shadow=shadow * skin,
        mark=marks,
        spot=spot_hint * skin,
    )


def _size(value):
    if isinstance(value, dict):
        return sum(_size(v) for v in value.values())
    if isinstance(value, tuple):
        return sum(_size(v) for v in value)
    return value.nbytes if isinstance(value, np.ndarray) else 0


def _make(patch, p, rect, pred, sem, visibility):
    key = (patch.shape, p.tobytes(), id(pred), id(sem), id(visibility))
    with _lock:
        entry = _cache.get(key)
        if entry is not None and np.array_equal(patch, entry[0]):
            _cache.move_to_end(key)
            return entry[1]
    layers = _layers(patch, p, rect, pred, sem, visibility)
    total = _size(layers) + patch.nbytes
    if total <= _CAP:
        with _lock:
            _cache[key] = (patch.copy(), layers, total)
            while sum(item[2] for item in _cache.values()) > _CAP:
                _cache.popitem(last=False)
    return layers


def _combine(m, s):
    if not m:
        return None
    dy = np.zeros_like(m["skin"])
    attenuation = 1 - m["mark"] * s.get("keepMarks", 0)
    for key, layer in m["y"].items():
        if s[key]:
            if key in ("ai", "smooth", "even", "blemish", "browLines"):
                layer = layer * attenuation
            cv.scaleAdd(layer, s[key], dy, dst=dy)
    lift = np.maximum(dy - 18, 0)
    dy += 18 * np.tanh(lift / 18) - lift
    dy = np.minimum(dy, np.maximum(0, 252 - m["luminosity"]) * 0.8)
    cr = m["cr"] * (s["uniform"] * 0.79) - m["red"] * s["red"]
    cb = m["cb"] * (s["uniform"] * 0.79)
    for name, r, b in (
        (
            "skin",
            s["pink"] * 9 - s["light"] * 1.6 + s["skinTemp"] * 7,
            s["light"] * 2 + s["pink"] * 3 - s["skinTemp"] * 13,
        ),
        ("lips", s["lip"] * 20 + s["lipHue"] * 2, s["lip"] * 4 - s["lipHue"] * 20),
        ("blush", s["blush"] * 19, s["blush"] * 2),
        ("shadow", s["shadow"] * 7, -s["shadow"] * 3),
    ):
        if r:
            cv.scaleAdd(m[name], r, cr, dst=cr)
        if b:
            cv.scaleAdd(m[name], b, cb, dst=cb)
    for k, v in (
        ("neur", s["ai"] * 0.87),
        ("repair", s["blemish"] * 0.95),
        ("teeth", s["teeth"] * 0.95),
        ("whites", s["whites"] * 0.75),
    ):
        if m[k] is not None and v:
            for plane, dest in zip(m[k], (cr, cb)):
                cv.scaleAdd(plane * attenuation if k in ("neur", "repair") else plane, v, dest, dst=dest)
    return cv.merge(
        [
            cv.scaleAdd(cr, 1.403, dy),
            cv.scaleAdd(cb, -0.344, cv.scaleAdd(cr, -0.714, dy)),
            cv.scaleAdd(cb, 1.773, dy),
        ]
    )


def apply_faces(rgb, scene, recipe):
    H, W = rgb.shape[:2]
    for idx, face in enumerate(scene.faces):
        s = recipe.factors(idx)
        pts = face * np.float32([W, H])
        d = vector(pts, 234, 454)
        if d < 20:
            continue
        x, y = np.maximum(0, pts.min(axis=0) - 0.09 * d).astype(int)
        u, v = np.minimum([W, H], pts.max(axis=0) + 0.09 * d).astype(int)
        roi = rgb[y:v, x:u]
        if min(roi.shape[:2]) < 12:
            continue
        patch = rgb8(fit(roi, 996))
        h, w = patch.shape[:2]
        p = (pts - np.float32([x, y])) * np.float32([w / (u - x), h / (v - y)])
        rect = (x / W, y / H, u / W, v / H)
        layers = _make(
            patch,
            p,
            rect,
            scene.skin.get(idx),
            scene.parts.get("face"),
            scene.parsing.get(idx) if recipe.background["occlusion"] else None,
        )
        corr = _combine(layers, s)
        if corr is None:
            continue
        for a, b in stripes(roi.shape):
            delta = sample(corr, u - x, v - y, a, b)
            if roi.dtype == np.uint16:
                cv.add(roi[a:b], delta * 257, dst=roi[a:b], dtype=cv.CV_16U)
            else:
                cv.add(roi[a:b], delta, dst=roi[a:b], dtype=cv.CV_8U)


def apply_parts(im, scene, s):
    """Hair colour, skin light and body/neck harmonization on separate semantic masks."""
    if not scene.parts:
        return
    do_hair = any(s[k] for k in ("hairDetail", "hairShine", "hairWarm", "hairTint", "hairBlack"))
    do_body = any(s[k] for k in ("bodySmooth", "neck", "bodyLight", "bodyTemp"))
    if not (do_hair or do_body):
        return
    h, w = im.shape[:2]
    small = rgb8(fit(im, 1050))
    hh, ww = small.shape[:2]
    y = gray(small).astype(np.float32)
    delta = np.zeros(small.shape, np.float32)
    if do_body:
        body = scene.mask("body", ww, hh)
        body = blur(smoothstep((body - 0.08) / 0.84), 2.1)
        change = np.zeros(3, np.float32)
        if s["neck"]:
            face = scene.mask("face", ww, hh)
            mask = (body > 0.65) & (y > 25) & (y < 240)
            target = (face > 0.7) & (y > 25) & (y < 240)
            if min(mask.sum(), target.sum()) > 100:
                diff = np.median(small[target], axis=0) - np.median(small[mask], axis=0)
                change = np.clip(diff - diff.mean(), -20, 20) * 0.96 + np.clip(diff.mean(), -27, 27) * 0.71
        change = np.float32(change * s["neck"]) + np.float32([10, 2, -15]) * s["bodyTemp"]
        light = (1 - y / 298) * (s["bodyLight"] * 50)
        if s["bodySmooth"]:
            residual = blur(y, max(1.2, hh / 220)) - y
            light += s["bodySmooth"] * residual * unit((40 - np.abs(residual)) / 22) * 0.89
        delta += body[..., None] * (light[..., None] + change)
    if do_hair:
        hair = blur(smoothstep((scene.mask("hair", ww, hh) - 0.1) / 0.84), 1.8)
        light = unit(y / 55) * (s["hairShine"] * 39 - s["hairBlack"] * y * 0.56)
        if s["hairDetail"]:
            light += (y - blur(y, 2.6)) * s["hairDetail"] * 0.9
        hue = np.float32([21, 0, -22]) * s["hairWarm"] + np.float32([12, -14, 13]) * s["hairTint"]
        delta += hair[..., None] * (light[..., None] + unit((y + 16) / 75)[..., None] * hue)
    for start, stop in stripes(im.shape):
        shift = sample(delta, w, h, start, stop)
        rows = im[start:stop]
        if im.dtype == np.uint16:
            cv.add(rows, shift * 257, dst=rows, dtype=cv.CV_16U)
        else:
            cv.add(rows, shift, dst=rows, dtype=cv.CV_8U)
