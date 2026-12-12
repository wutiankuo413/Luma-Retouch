"""Manual tools, illumination and background compositing."""

from functools import lru_cache

import cv2 as cv
import numpy as np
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

BRUSHES = {
    "heal": "点修",
    "remove": "智能消除",
    "pick": "AI 点选",
    "reject": "点选减去",
    "clone": "仿制图章",
    "push": "液化推移",
    "protect": "保留原貌",
    "unprotect": "恢复效果",
    "paint": "涂选调色",
    "unpaint": "擦除选区",
    "foreground": "保留前景",
    "edgeBrush": "重新判边",
    "erasePick": "物体消除点选",
    "eraseReject": "减去消除物体",
    "removeAdd": "涂选消除",
    "removeSub": "擦除选区边缘",
    "safeZone": "锁定保护区",
    "safeOff": "解锁保护区",
    "focusPoint": "景深对焦",
    "background": "抠图擦除",
    "skyAdd": "添加天空",
    "skySub": "擦除天空",
    "linear": "线性渐变",
    "radial": "径向渐变",
}


def _path_mask(shape, stroke, extra=0, hard=False):
    h, w = shape[:2]
    pts = np.rint(np.float32(stroke["points"]) * [w, h]).astype(np.int32)
    pts = np.clip(pts, [0, 0], [w - 1, h - 1]).astype(np.int32)
    radius = max(1, min(round(stroke["radius"] * max(w, h)), max(h, w) // 5))
    pad = radius * 2 + 8 + extra
    x, y = np.maximum(0, pts.min(0) - pad)
    u, v = np.minimum([w, h], pts.max(0) + pad)
    local = pts - np.int32([x, y])
    a = np.zeros((v - y, u - x), np.uint8)
    if len(local) > 1:
        cv.polylines(a, [local], False, 255, radius * 2, lineType=cv.LINE_AA)
    for p in (local[0], local[-1]):
        cv.circle(a, tuple(p), radius, 255, -1, lineType=cv.LINE_AA)
    if hard:
        return (x, y, u, v), a, radius
    return (x, y, u, v), blur(a.astype(np.float32) / 255, radius * 0.28) * stroke.get("power", 1.0), radius


def brush_mask(shape, strokes, kind, initial=None, limit=1600, objects=None):
    h, w = shape[:2]
    scale = min(1.0, limit / max(h, w))
    h, w = max(1, round(h * scale)), max(1, round(w * scale))
    positive, negative = {
        "paint": ("paint", "unpaint"),
        "protect": ("protect", "unprotect"),
        "alpha": ("foreground", "background"),
        "remove": ("removeAdd", "removeSub"),
        "safe": ("safeZone", "safeOff"),
        "sky": ("skyAdd", "skySub"),
    }[kind]
    current = (
        np.zeros((h, w), np.float32)
        if initial is None
        else resize(initial, w, h).astype(np.float32, copy=True)
    )
    for mark in strokes:
        if (
            kind in ("paint", "remove")
            and mark["kind"] in (("pick", "reject") if kind == "paint" else ("erasePick", "eraseReject"))
            and objects
        ):
            obj = objects.get(tuple(mark["points"][0]))
            if obj is not None:
                alpha = resize(obj, w, h).astype(np.float32) / 255
                current += (float(mark["kind"] in ("pick", "erasePick")) - current) * alpha
            continue
        if mark["kind"] not in (positive, negative):
            continue
        (x, y, u, v), mask, r = _path_mask(current.shape, mark)
        patch = current[y:v, x:u]
        patch += (float(mark["kind"] == positive) - patch) * mask
    return current


def blend_into(out, other, mask):
    h, w = out.shape[:2]
    for y, end in stripes(out.shape):
        a = sample(mask, w, h, y, end)
        if not np.any(a):
            continue
        block = out[y:end]
        d = other[y:end].astype(np.float32) - block
        block[:] = cast(block + d * a[..., None], out)


def hand_repair(im, strokes, scene=None, recipe=None, work=None, protected=None):
    H, W = im.shape[:2]
    if scene is not None and any(mark["kind"] == "remove" for mark in strokes):
        from icc import SRGB
        from removal import erase

        merged = [item | dict(kind="removeAdd") for item in strokes if item["kind"] == "remove"]
        area = brush_mask(im.shape, merged, "remove", limit=2600)
        erase(
            im,
            area,
            scene,
            recipe.repair,
            protect=protected,
            profile=work or SRGB,
            strength=1.0,
        )
    for stroke in strokes:
        mode = stroke["kind"]
        if mode not in ("heal", "clone"):
            continue
        extra = 0
        (x, y, u, v), mask, r = _path_mask(im.shape, stroke, extra, hard=True)
        roi = im[y:v, x:u]
        if min(roi.shape[:2]) < 3:
            continue
        if mode == "clone":
            src = np.float32(stroke["source"])
            delta = (src - np.float32(stroke["points"][0])) * [W, H]
            i, j = np.rint(delta).astype(int)
            mat = np.float32([[1, 0, x + i], [0, 1, y + j]])
            fixed = cv.warpAffine(
                im,
                mat,
                (u - x, v - y),
                flags=cv.WARP_INVERSE_MAP | cv.INTER_LINEAR,
                borderMode=cv.BORDER_REFLECT_101,
            )
            soft = blur(mask.astype(np.float32) / 255, r * 0.29)
        else:
            # Bound runtime on large files, map repair to original coordinates and
            # feather only the replaced part rather than softening the full patch.
            small = fit(roi, 1520)
            h, w = small.shape[:2]
            m = resize(mask, w, h, cv.INTER_NEAREST)
            m = np.uint8(m > 90) * 255
            k = max(2, min(12, round(r * 0.65 * w / (u - x))))
            if small.dtype == np.uint16:
                fixed = cv.merge([cv.inpaint(c, m, k, cv.INPAINT_TELEA) for c in cv.split(small)])
            else:
                fixed = cv.inpaint(small, m, k, cv.INPAINT_TELEA)
            fixed = resize(fixed, u - x, v - y, cv.INTER_CUBIC)
            soft = blur(mask.astype(np.float32) / 255, max(0.45, r * 0.105))
        alpha = unit(soft * stroke.get("power", 1.0))
        roi[:] = cast(roi + (fixed.astype(np.float32) - roi) * alpha[..., None], roi)


def subject_mask(scene, im, recipe, selection=None):
    """One central matte feeds subject, colour, blur and compositing."""
    from matting import refined

    s = recipe.factors()
    m = refined(scene, im, recipe, selection)
    side = max(m.shape)
    if s["edge"]:
        k = max(1, round(abs(s["edge"]) * side * 0.008))
        kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (k * 2 + 1, k * 2 + 1))
        m = (cv.erode if s["edge"] < 0 else cv.dilate)(m, kernel)
    if s["feather"]:
        m = blur(m, max(0.5, s["feather"] * side * 0.01))
    if recipe.background.get("protect", True):
        m = unit((m - 0.012) / 0.972)
    return unit(m)


def relight(im, scene, s):
    if not any(s[k] for k in ("fill", "sideLight", "topLight", "rim")):
        return
    H, W = im.shape[:2]
    small = rgb8(fit(im, 1000))
    h, w = small.shape[:2]
    matte = scene.mask("subject", w, h)
    if matte.max() < 0.1:
        return
    y = gray(small).astype(np.float32) / 255
    cx, cy = 0.5, 0.48
    if scene.faces:
        cx, cy = np.median([f[1] for f in scene.faces], axis=0)
    x_axis = np.arange(w, dtype=np.float32)[None, :] / w
    y_axis = np.arange(h, dtype=np.float32)[:, None] / h
    dx = (x_axis - cx) * 2
    dy = (y_axis - cy) * 2
    strength = np.exp(-1.4 * (dx * dx + 0.72 * dy * dy))
    direction = dx * s["sideLight"] - dy * s["topLight"]
    incident = (1.0 - 0.73 * y) * (40 * s["fill"] * (0.48 + 0.64 * strength) + direction * 48)
    if s["rim"]:
        edge = unit((matte - blur(matte, 0.023 * max(h, w))) * 2.2)
        # Orient the rim toward the selected source and preserve highlights.
        normals = blur(matte, 0.006 * max(h, w))
        nx = -cv.Sobel(normals, cv.CV_32F, 1, 0)
        ny = -cv.Sobel(normals, cv.CV_32F, 0, 1)
        n = np.sqrt(nx * nx + ny * ny + 0.0001)
        light = np.clip(1 + 0.87 * (nx * s["sideLight"] - ny * s["topLight"]) / n, 0.14, 1.65)
        incident += s["rim"] * edge * light * (68 - 28 * y)
    delta = incident * matte * smoothstep((1 - y) * 5)
    for a, b in stripes(im.shape):
        step = sample(delta, W, H, a, b) * (maxval(im) / 255)
        q = im[a:b]
        cv.add(
            q,
            cv.cvtColor(step, cv.COLOR_GRAY2RGB),
            dst=q,
            dtype=cv.CV_8U if im.dtype == np.uint8 else cv.CV_16U,
        )


@lru_cache(maxsize=2)
def _picture(path, tag, size):
    return load(path, side=min(size, 5500))[0]


def _cover_source(back, w, h):
    path = back.get("file")
    if not path:
        raise ValueError("请选择用作背景的图片")
    img = _picture(path, stamp(path), max(w, h))
    sh, sw = img.shape[:2]
    factor = max(w / sw, h / sh) * max(1, back["scale"])
    fw, fh = w / factor, h / factor
    x, y = round((sw - fw) * back["x"]), round((sh - fh) * back["y"])
    return img[y : y + max(1, round(fh)), x : x + max(1, round(fw))]


def _backdrop(back, w, h):
    kind = back["kind"]
    if kind == "自选图片":
        return _cover_source(back, w, h)
    text = back["color"].strip().lstrip("#")
    if len(text) != 6:
        raise ValueError("请输入六位十六进制色值。")
    color = np.float32([int(text[i : i + 2], 16) for i in (0, 2, 4)])
    if kind == "渐变蓝":
        strength = np.linspace(0, 0.74, min(h, 1800), dtype=np.float32)[:, None, None]
        return color * (1 - strength) + 255 * strength
    return color.reshape(1, 1, 3)


def _empty_bg(im, mask, s):
    """Normalized blur excludes the subject, reducing coloured halos around edges."""
    small = rgb8(fit(im, 1440))
    h, w = small.shape[:2]
    mat = resize(mask, w, h)
    radius = (0.002 + 0.034 * s["backBlur"] ** 1.4) * max(h, w)
    if s["clean"]:
        radius = max(radius, 0.055 * max(h, w) * s["clean"])
    weight = unit((0.95 - mat) * 4)
    denom = np.maximum(blur(weight, radius), 0.001)
    return blur(small.astype(np.float32) * weight[..., None], radius) / denom[..., None]


def replace_background(im, mask, s, back, transparent=False, preview=False, rendered=None):
    """Composite a studio background, return unassociated alpha for cut-out exports."""
    H, W = im.shape[:2]
    mode = back["kind"]
    alpha_needed = transparent or mode == "透明抠图"
    new = mode != "原背景" or alpha_needed
    scale = maxval(im) / 255.0
    if new and np.max(mask) < 0.32:
        raise ValueError("没有找到可靠的前景，请用「保留前景」补画人物。")
    if s["decontaminate"] and new:
        reduced = rgb8(fit(im, 1000))
        h, w = reduced.shape[:2]
        reduced_mask = resize(mask, w, h)
        weights = unit((reduced_mask - 0.87) * 8)
        pure = blur(reduced.astype(np.float32) * weights[..., None], 6)
        norm = blur(weights, 6)
        pure /= np.maximum(norm, 0.001)[..., None]
        outer = unit((0.14 - reduced_mask) * 8)
        outer_norm = blur(outer, 7)
        ambient = (
            blur(reduced.astype(np.float32) * outer[..., None], 7) / np.maximum(outer_norm, 0.001)[..., None]
        )
        # Estimate contamination from the old surround. Do not brighten fine dark
        # hair toward unrepresentative skin or nearby bright clothes.
        spill = reduced.astype(np.float32) - ambient
        gain = np.minimum(1.5, (1 - reduced_mask) / np.maximum(reduced_mask, 0.22))
        delta = np.clip(spill * gain[..., None], -53, 53) * unit(outer_norm * 10)[..., None]
        inner = np.clip(pure - reduced, -30, 30) * unit(norm * 10)[..., None]
        corrected = np.clip(reduced + delta * 0.72 + inner * 0.28, 0, 255)
    else:
        pure = None
    for y, end in stripes(im.shape, 700000):
        block = im[y:end]
        subject = sample(mask, W, H, y, end)
        if pure is not None:
            edge = 4 * subject * (1 - subject) * s["decontaminate"]
            correction = sample(corrected, W, H, y, end) * scale - block
            block[:] = cast(block + correction * edge[..., None], im)
        if alpha_needed and not preview:
            continue
        if alpha_needed:
            step = max(8, max(W, H) // 72)
            tile = (np.arange(y, end)[:, None] // step + np.arange(W)[None, :] // step) % 2
            background = (tile.astype(np.float32) * 23 + 69)[..., None]
        else:
            background = rendered[y:end].astype(np.float32)
        target = background * scale if alpha_needed else background
        block[:] = cast(block + (target - block) * (1 - subject)[..., None], im)
    return byte(mask * 255) if alpha_needed and not preview else None
