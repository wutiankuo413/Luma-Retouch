"""Shared non-destructive edit pipeline for the GUI and the export queue."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import background
import cv2 as cv
import numpy as np
from accelerator import ASSETS as ASSETS
from accelerator import runtime as runtime
from automatic import Observations, assess
import light_recovery as dr
import scenery
from colors import apply_cube, curves, detail, grade, match_colour, reference
from effects import (
    blend_into,
    brush_mask,
    hand_repair,
    relight,
    replace_background,
    subject_mask,
)
from enhance import apply_look, predict_table, upscale
from geometry import Framing, displacement
from icc import SRGB, Proof, Source, apply_proxy_change, convert, export_profile
from matting import depth_map, face_protection, occlusion_overlay
from photoio import Output, load, make_sheet, native, save, stamp, RAW, _raw_source
from pixels import byte, cast, fit, resize, rgb8, stripes, unit
from portrait import apply_faces, apply_parts, flush
from recipe import (
    BG_GROUPS,
    BODY_GROUPS,
    BODY_WARP,
    COLOUR_KEYS,
    DEFAULT,
    FACE_KEYS,
    ID_SIZES,
    SHAPE_KEYS,
    STYLES,
    Recipe,
    keys,
)
from removal import erase
from skies import replace_sky, sky_mask
from vision import PREVIEW, Scene, close_models, scan

PHOTO_ADJUST = tuple(k for k in FACE_KEYS if k not in SHAPE_KEYS)
PARTS = keys(BODY_GROUPS[:2])
LIGHT = keys(BG_GROUPS[:1])
BACK = keys(BG_GROUPS[1:2])


@dataclass
class Frame:
    base: np.ndarray
    size: tuple
    scene: Scene
    auto: Observations
    version: object = None
    cache: dict = field(default_factory=dict)
    source: Source | None = None
    gamut_warning: float = 0.0
    original_path: Path | None = None
    reading: dr.Reading | None = None

    def clear(self):
        self.cache.clear()


def open_frame(path, preferences=None):
    version = stamp(path)
    src, size = native(path, PREVIEW)
    base = src.proxy()
    scene = scan(base)
    return Frame(
        base,
        size,
        scene,
        assess(base, scene, preferences),
        version,
        source=src,
        original_path=Path(path),
        reading=dr.measure(base, src.alpha),
    )


def preview_styles(frame):
    """Tiny colour proof of each style without loading another neural session."""
    small = fit(frame.base, 245)
    result = {}
    for name, params in STYLES.items():
        im = small.copy()
        grade(im, DEFAULT | params)
        result[name] = im
    if frame.scene.faces:
        # Make small portrait proofs from the actual face and lighting layers.
        a = fit(frame.base, 430)
        for name in frame.auto.choices:
            r = frame.auto.recipe(name)
            im = a.copy()
            apply_faces(im, frame.scene, r)
            if frame.scene.parts:
                apply_parts(im, frame.scene, r.factors())
                relight(im, frame.scene, r.factors())
            grade(im, r.params)
            detail(im, r.params)
            if len(frame.scene.faces) == 1:
                # Keep small faces visible in the style swatches, even when they
                # occupy only a small corner of the picture.
                from vision import face_box
                from pixels import bounds

                a0, b0, a1, b1 = bounds(
                    face_box(frame.scene.faces[0], im.shape, 1.42), im.shape[1], im.shape[0]
                )
                if a1 - a0 >= 34 and b1 - b0 >= 34:
                    im = im[b0:b1, a0:a1].copy()
            result["suggest/" + name] = im
    for name in scenery.LOOKS:
        if name in frame.auto.proofs:
            result[name] = frame.auto.proofs[name]
        else:
            recipe = frame.auto.recipe(name)
            im = small.copy()
            grade(im, recipe.params)
            if frame.auto.terrain:
                scenery.adjust(im, None, small, recipe.landscape, terrain=frame.auto.terrain)
            result[name] = im
    return result


def reference_file(path):
    base, _ = load(path, 1200)
    scene = scan(base)
    ref = reference(base, scene)
    from colors import _stats

    try:
        ref["sky"] = _stats(base, sky_mask(scene, base, Recipe()))
    except ValueError:
        pass
    return ref


def series_reference(frame, recipe):
    """Colour of the edited subject and setting, before crop and replacement backgrounds."""
    context = recipe.clone()
    context.frame = Recipe().frame
    context.backdrop = Recipe().backdrop
    context.selection_action = "局部调色"
    context.strokes = []
    context.params.update(clean=0, backBlur=0, bgLight=0, bgSat=0)
    processed, _ = _pipeline(frame.base, frame.scene, context, preview=True)
    colors = reference(processed, frame.scene if frame.scene.faces else None)
    colors["_series"] = True
    return colors


def _series_match(out, scene, r, s):
    ref = r.reference
    if not scene.faces or "skin" not in ref:
        match_colour(out, ref["all"], s)
        return
    # A subtle global balance first. Follow with independently weighted surroundings
    # and skin so a change in background colour cannot dominate face colour.
    match_colour(out, ref["all"], s | {"match": s["match"] * 0.38})
    for region, factor in (("back", 0.63), ("skin", 0.82)):
        if region not in ref:
            continue
        mask = _region(scene, region, out, r)
        if mask is None or (mask > 0.65).sum() < 200:
            continue
        try:
            match_colour(out, ref[region], s | {"match": s["match"] * factor}, mask)
        except ValueError:
            pass


def selected_mask(scene, im, recipe):
    objects = {}
    for mark in recipe.strokes:
        if mark["kind"] in ("pick", "reject"):
            point = tuple(mark["points"][0])
            objects[point] = scene.get_object(im, point)
    return brush_mask(im.shape, recipe.strokes, "paint", objects=objects)


def _region(scene, name, im, recipe):
    if name == "all":
        return None
    small = fit(im, 1480)
    h, w = small.shape[:2]
    if name in scenery.GROUPS:
        return scenery.identify(im, scene).region(name, (h, w))
    if name == "paint":
        return selected_mask(scene, im, recipe)
    if name == "sky":
        return sky_mask(scene, im, recipe)
    if name in ("back", "subject"):
        alpha = _matte(scene, im, recipe)
        return 1 - alpha if name == "back" else alpha
    return scene.mask(name, w, h)


def _matte(scene, im, r, *, people_only=False, cutout=False):
    if people_only or (cutout and r.background["isolate"] == "全图"):
        r = r.clone()
        r.background["isolate"] = "人像"
        if people_only:
            r.selection_action = "局部调色"
    cut = r.selection_action == "抠出选区" or r.background["isolate"] == "调色选区"
    chosen = selected_mask(scene, im, r) if cut else None
    if cut and not np.any(chosen > 0.3):
        raise ValueError("调色选区为空，请用「点选」选中前景，或改用人像分区。")
    return subject_mask(scene, im, r, chosen)


def _protected(scene, im, r):
    strokes = r.strokes
    locked = None
    if any(m["kind"] == "safeZone" for m in strokes):
        locked = brush_mask(im.shape, strokes, "safe")
    if r.repair["protect"]:
        scene.ensure(im, masks=True)
        if not scene.parts:
            raise ValueError("前景保护未能加载，已停止消除。")
        subject = _matte(scene, im, r, people_only=True)
        if not np.any(subject > 0.3):
            raise ValueError("未定位到可靠的前景，请确认保护区域后再消除。")
        locked = (
            subject
            if locked is None
            else np.maximum(resize(locked, subject.shape[1], subject.shape[0]), subject)
        )
    return locked


def _erase_mask(scene, im, r):
    objects = {}
    for mark in r.strokes:
        if mark["kind"] in ("erasePick", "eraseReject"):
            point = tuple(mark["points"][0])
            objects[point] = scene.get_object(im, point)
    return brush_mask(im.shape, r.strokes, "remove", objects=objects)


def overlay(frame, recipe, area):
    im, scene = frame.base, frame.scene
    if area.startswith("gradient"):
        i = int(area[8:])
        if i >= len(recipe.gradients):
            return None
        weight = scenery.gradient_mask(im.shape, recipe.gradients[i])
    elif area in scenery.GROUPS:
        weight = _region(scene, area, im, recipe)
    elif area in ("protect", "safe"):
        weight = brush_mask(im.shape, recipe.strokes, area)
    elif area == "erase":
        weight = _erase_mask(scene, im, recipe)
    elif area == "paint":
        weight = selected_mask(scene, im, recipe)
    elif area == "occlusion":
        weight = occlusion_overlay(scene, im)
    elif area == "depth":
        weight = depth_map(scene, im)
    else:
        scene.ensure(im, masks=True)
        weight = _matte(scene, im, recipe) if area == "alpha" else _region(scene, area, im, recipe)
    if weight is None:
        return None
    mapped = resize(byte(weight * 255), im.shape[1], im.shape[0])
    field = displacement(im.shape, scene, recipe)
    if field is not None:
        mapped = field.warp(mapped)
    return Framing(im.shape, recipe.frame).apply(mapped)


def _beauty(base, scene, recipe, s, cache):
    face = recipe.any(PHOTO_ADJUST) and scene.faces
    body = recipe.any(PARTS)
    lighting = recipe.any(LIGHT)
    key = (
        recipe.background["occlusion"],
        tuple(recipe.params[k] for k in PHOTO_ADJUST + PARTS + LIGHT),
        tuple((i, tuple(sorted(v.items()))) for i, v in recipe.persons.items()),
    )
    if cache is not None and cache.get("key") == key and cache.get("source") is base:
        return cache["beauty"].copy()
    out = base.copy()
    if face:
        if recipe.background["occlusion"]:
            face_protection(scene, rgb8(fit(base, PREVIEW)))
        apply_faces(out, scene, recipe)
    if body:
        apply_parts(out, scene, s)
    if lighting:
        relight(out, scene, s)
    if cache is not None:
        cache.update(key=key, source=base, beauty=out.copy())
    return out


def _pipeline(
    base,
    scene,
    r,
    *,
    preview=False,
    alpha=False,
    cache=None,
    work=SRGB,
    proxy=None,
    full_quality=False,
    source_alpha=None,
):
    """Use full-precision working RGB for colour and a separate bounded AI proxy."""
    s = r.factors()
    changed_bg = alpha or r.backdrop["kind"] != "原背景" or r.any(BACK) or background.active(r)
    sky = r.backdrop["sky"] != "保留原天空" and r.backdrop["kind"] == "原背景" and not alpha
    portrait = bool(scene.faces) and r.any(PHOTO_ADJUST)
    masked_regions = any(
        k not in ("paint", "sky", *scenery.GROUPS) and any(v.values()) for k, v in r.local.items()
    )
    series = bool(
        isinstance(r.reference, dict)
        and r.reference.get("_series")
        and s["match"]
        and r.match_source == "all"
        and r.match_target == "all"
    )
    need_parts = (
        (changed_bg and (r.background["isolate"] != "全图" or alpha or r.backdrop["kind"] != "原背景"))
        or masked_regions
        or (scene.faces and bool(r.landscape))
        or (r.warp_guard and r.any(SHAPE_KEYS + BODY_WARP))
        or portrait
        or (series and bool(scene.faces))
        or r.any(PARTS + LIGHT)
        or (s["match"] and r.match_target != "all")
    )
    reference_rgb = proxy if proxy is not None else convert(base, work, SRGB, np.uint8)
    scene.ensure(
        reference_rgb, masks=need_parts, beauty=portrait and r.any(("ai", "blemish")), shape=r.any(BODY_WARP)
    )
    # Reapply differences instead of routing the original through an 8-bit/sRGB round trip.
    use_proxy = bool(
        work != SRGB
        and (portrait or r.any(PARTS + LIGHT) or sky or s["aiColor"] or (r.reference and s["match"]))
    )
    edit_base = reference_rgb if use_proxy else base
    out = _beauty(edit_base, scene, r, s, cache)
    if sky:
        replace_sky(out, sky_mask(scene, reference_rgb, r), r, scene)
    if s["aiColor"]:
        if scene.table is None:
            scene.table = predict_table(reference_rgb)
        apply_look(out, scene.table, s["aiColor"])
    if r.reference and s["match"] and not series:
        region = _region(scene, r.match_target, reference_rgb, r)
        target = (
            (r.reference.get(r.match_source) or r.reference["all"])
            if isinstance(r.reference, dict)
            else r.reference
        )
        if region is None or (region > 0.6).sum() > 50:
            match_colour(out, target, s, region)
    if use_proxy:
        out = apply_proxy_change(base, edit_base, out, work)
    dr.recover(out, r.params)
    if r.any(COLOUR_KEYS):
        grade(out, r.params)
        detail(out, r.params)
    if r.landscape:
        scenery.adjust(out, scene, reference_rgb, r.landscape)
    curves(out, r.curves)
    if r.lut_file:
        if work == SRGB:
            apply_cube(out, r.lut_file, s["lut"])
        else:
            prev = convert(out, work, SRGB, np.uint16)
            mapped = prev.copy()
            apply_cube(mapped, r.lut_file, s["lut"])
            out = apply_proxy_change(out, prev, mapped, work)
    for name, values in r.local.items():
        if name == "back" or not any(values.values()):
            continue
        region = _region(scene, name, reference_rgb, r)
        if region is None or not np.any(region):
            continue
        grade(out, DEFAULT | values, region)
        detail(out, values, region)
    for layer in r.gradients:
        values = {k: layer[k] for k in ("exposure", "contrast", "sat", "warm")}
        if any(values.values()):
            grade(out, DEFAULT | values, scenery.gradient_mask(out.shape, layer))
    if series:
        if work == SRGB:
            _series_match(out, scene, r, s)
        else:
            img = convert(out, work, SRGB, np.uint16)
            aligned = img.copy()
            _series_match(aligned, scene, r, s)
            out = apply_proxy_change(out, img, aligned, work)
    strength = r.intensity * 0.01
    if strength != 1:
        cv.addWeighted(out, strength, base, 1 - strength, 0, dst=out)
    if any(x["kind"] == "protect" for x in r.strokes):
        blend_into(out, base, brush_mask(out.shape, r.strokes, "protect"))
    protection = (
        _protected(scene, reference_rgb, r)
        if (
            r.selection_action == "智能消除"
            or r.repair.get("active")
            or any(m["kind"] == "remove" for m in r.strokes)
        )
        else None
    )
    if r.selection_action == "智能消除":
        mask = selected_mask(scene, reference_rgb, r)
        erase(out, mask, scene, r.repair, profile=work, protect=protection)
    if r.repair.get("active"):
        erase(out, _erase_mask(scene, reference_rgb, r), scene, r.repair, profile=work, protect=protection)
    cutout = alpha or r.backdrop["kind"] != "原背景"
    matte = _matte(scene, reference_rgb, r, cutout=cutout) if changed_bg else None
    if matte is not None and (not preview or full_quality) and (cutout or r.background["isolate"] != "全图"):
        from matting import full_detail

        matte = full_detail(matte, reference_rgb, r.background["matte"])
    field = displacement(out.shape, scene, r)
    if field is not None:
        out = field.warp(out)
        if matte is not None:
            matte = unit(field.warp(matte))
        if protection is not None:
            protection = unit(field.warp(protection))
    if r.strokes:
        hand_repair(out, r.strokes, scene, r, work, protection)
    cutoff = None
    if matte is not None:
        rendered = None
        if not alpha and r.backdrop["kind"] != "透明抠图":
            rendered = background.process(out, matte, scene, r, reference_rgb, work, cache)
        cutoff = replace_background(
            out, matte, s, r.backdrop, transparent=alpha, preview=preview, rendered=rendered
        )
    transform = Framing(out.shape, r.frame)
    if cutoff is not None:
        cutoff = transform.apply(resize(cutoff, out.shape[1], out.shape[0]))
    if source_alpha is not None and r.keep_alpha and r.backdrop["kind"] == "原背景" and not alpha:
        if field is not None:
            source_alpha = field.warp(source_alpha)
        cutoff = transform.apply(source_alpha)
    result = transform.apply(out)
    if preview and cutoff is not None:
        result = flatten(result, cutoff, True)
    return result, cutoff


def flatten(rgb, mask, checker=False):
    from pixels import maxval

    h, w = rgb.shape[:2]
    step = max(8, max(w, h) // 72)
    out = np.empty_like(rgb)
    for i, j in stripes(rgb.shape):
        a = mask[i:j].astype(np.float32)[..., None] / maxval(mask)
        bg = maxval(rgb)
        if checker:
            pattern = (np.arange(i, j)[:, None] // step + np.arange(w)[None, :] // step) % 2
            bg = (69 + np.float32(pattern) * 23)[..., None] * (bg / 255)
        out[i:j] = cast(rgb[i:j] * a + bg * (1 - a), rgb)
    return out


def _source(frame):
    source = frame.source or Source(frame.base)
    if source.data.shape[:2] != frame.base.shape[:2]:
        source = Source(
            resize(source.data, frame.base.shape[1], frame.base.shape[0], cv.INTER_AREA),
            source.profile,
            source.note,
            source.bits,
            None
            if source.alpha is None
            else resize(source.alpha, frame.base.shape[1], frame.base.shape[0], cv.INTER_AREA),
        )
    return source


def _raw_develop(source, path, version, recipe, cache=None):
    """Load the extra RAW pass only on demand. It is independent of the slider."""
    if (
        not path
        or Path(path).suffix[1:].lower() not in RAW
        or not recipe.params["drRoll"]
        or not recipe.intensity
    ):
        return source
    if version and stamp(path) != version:
        raise ValueError("原片已变动，请重新导入后再修复")
    key = ("raw-headroom", source.data.shape)
    if cache is not None and key in cache:
        extra = cache[key]
    else:
        extra = None
        if source.data.max() >= int(65535 * 0.965):
            alt, _ = _raw_source(
                Path(path), max(source.data.shape[:2]) if cache is not None else None, recover=True
            )
            extra = dr.raw_shoulder(source.data, alt.data)
        if cache is not None:
            cache[key] = extra
    if extra is None:
        return source
    weight = min(1.0, recipe.params["drRoll"] / 52) * min(1.0, recipe.intensity * 0.01)
    data = extra if weight == 1 else cv.addWeighted(source.data, 1 - weight, extra, weight, 0)
    return Source(data, source.profile, source.note, source.bits, source.alpha)


def preview(frame, recipe, show_mask=None, proof=None):
    source = _source(frame)
    raw = frame.original_path and frame.original_path.suffix[1:].lower() in RAW
    strength = (recipe.params["drRoll"], recipe.intensity) if raw else None
    work_key = (id(frame.base), recipe.working, strength)
    if frame.cache.get("work_key") != work_key:
        revised = _raw_develop(source, frame.original_path, frame.version, recipe, frame.cache)
        frame.cache["work_data"] = revised.working(recipe.working)
        frame.cache["work_key"] = work_key
    base, space = frame.cache["work_data"]
    out, _ = _pipeline(
        base,
        frame.scene,
        recipe,
        preview=True,
        cache=frame.cache,
        work=space,
        proxy=frame.base,
        source_alpha=source.alpha,
    )
    proof = proof or Proof()
    display, amount = proof.view(out, space)
    frame.gamut_warning = amount
    if show_mask == "exposureLimits":
        display = dr.warning_pixels(display)
    elif show_mask:
        m = overlay(frame, recipe, show_mask)
        if m is not None:
            if show_mask == "depth":
                display = cv.cvtColor(m, cv.COLOR_GRAY2RGB)
            else:
                tint = np.float32(
                    [40, 217, 199] if show_mask in ("safe", "protect", "occlusion") else [255, 60, 113]
                )
                for i, j in stripes(display.shape, 580000):
                    weight = m[i:j].astype(np.float32) / 510.0
                    display[i:j] = byte(display[i:j] + (tint - display[i:j]) * weight[..., None])
    original = frame.base if source.alpha is None else flatten(frame.base, source.alpha, True)
    old = Framing(frame.base.shape, recipe.frame).apply(original)
    if proof.display:
        old = convert(old, SRGB, proof.display, np.uint8)
    return old, display


@dataclass(frozen=True)
class ExportReport:
    path: Path
    notes: tuple


def export(
    path,
    folder,
    opts,
    recipe=None,
    scene=None,
    version=None,
    profile="智能自然",
    cancelled=None,
    *,
    report=False,
    preferences=None,
):
    if version is not None and stamp(path) != version:
        raise ValueError("原片已变化。为避免错位，请重新导入。")
    path = Path(path)
    source, _ = native(path)
    proxy = source.proxy()
    if scene is None or recipe is None:
        small = fit(proxy, PREVIEW)
        if scene is None:
            scene = scan(small)
        if recipe is None:
            recipe = assess(small, scene, preferences).recipe(profile)
    if recipe.any(FACE_KEYS) and any(x.startswith("人脸识别失败") for x in scene.notes):
        raise RuntimeError("人脸定位失败，未导出缺少人像效果的照片，请重试。")
    source = _raw_develop(source, path, version, recipe)
    rgb, space = source.working(recipe.working)
    input_profile = source.profile
    original_alpha = source.alpha
    del source
    out, alpha = _pipeline(
        rgb, scene, recipe, alpha=opts.transparent, work=space, proxy=proxy, source_alpha=original_alpha
    )
    if (
        original_alpha is not None
        and alpha is not None
        and not opts.transparent
        and recipe.backdrop["kind"] == "原背景"
        and opts.ext not in ("png", "tif")
    ):
        out = flatten(out, alpha)
        alpha = None
    target = ID_SIZES.get(recipe.frame["ratio"])
    dest_icc = opts.custom_profile or export_profile(
        recipe.delivery if opts.space == "recipe" else opts.space, input_profile, space
    )
    del rgb, proxy
    if opts.zoom > 1 and not target:
        if space == SRGB:
            out = upscale(out, opts.zoom, opts.enhance * 0.01, cancelled)
        else:
            if out.shape[0] * out.shape[1] * opts.zoom**2 > 70000000:
                raise ValueError("放大结果超过 7000 万像素。")
            proxy = convert(out, space, SRGB, np.uint16)
            sr = upscale(proxy, opts.zoom, opts.enhance * 0.01, cancelled)
            shape = (sr.shape[1], sr.shape[0])
            out = apply_proxy_change(
                resize(out, *shape, cv.INTER_CUBIC), resize(proxy, *shape, cv.INTER_CUBIC), sr, space
            )
    dtype = np.uint16 if opts.ext == "tif" or (opts.ext == "png" and opts.png16) else np.uint8
    deliver = convert(
        out,
        space,
        dest_icc,
        dtype,
        recipe.intent if opts.space == "recipe" else opts.intent,
        recipe.bpc if opts.space == "recipe" else opts.bpc,
    )
    if not (target and opts.paper):
        del out
    saved = save(deliver, alpha, path, folder, opts, target, dest_icc)
    if target and opts.paper:
        photo = convert(out, space, SRGB, np.uint8)
        if alpha is not None:
            photo = flatten(photo, resize(alpha, photo.shape[1], photo.shape[0]))
        sheet = make_sheet(photo, target, opts.paper, opts.gap)
        try:
            save(sheet, None, saved, folder, Output("jpg", quality=99, suffix="_排版"))
        except OSError as exc:
            raise ValueError(f"单张已保存，排版图写入失败 · {exc}") from exc
    notes = list(scene.notes)
    if recipe.any(FACE_KEYS) and not scene.faces:
        notes.append("未定位到人脸，已跳过面部调整")
    if recipe.any(BODY_WARP) and not scene.poses:
        notes.append("未找到姿势，已跳过体态调整")
    return ExportReport(saved, tuple(notes)) if report else saved


def close():
    close_models()
    flush()


def draft(frame, recipe, proof=None):
    """Lightweight proof while dragging, followed by the full preview."""
    if frame.original_path and frame.original_path.suffix[1:].lower() in RAW and recipe.params["drRoll"]:
        return preview(frame, recipe, proof=proof)[1]
    src = frame.cache.get("draft")
    if src is None:
        s = _source(frame)
        native_small = Source(
            fit(s.data, 860), s.profile, s.note, s.bits, None if s.alpha is None else fit(s.alpha, 860)
        )
        src = Frame(
            fit(frame.base, 860), frame.size, frame.scene, frame.auto, frame.version, source=native_small
        )
        frame.cache["draft"] = src
    _, o = preview(src, recipe, proof=proof)
    f = Framing(frame.base.shape, recipe.frame)
    return resize(o, f.out_w, f.out_h)


def face_proof(frame, recipe, index):
    """Compare a matched crop without changing geometry, global colour, or background."""
    from recipe import SKIN_GROUPS, FEATURE_GROUPS
    from vision import OVAL
    from dataclasses import replace

    reference = recipe.clone()
    for k in keys(SKIN_GROUPS + FEATURE_GROUPS[:1]):
        reference.set(k, 0)
    clone = replace(frame, cache={})
    _, left = preview(clone, reference)
    _, right = preview(clone, recipe)
    framing = Framing(frame.base.shape, recipe.frame)
    face = frame.scene.faces[index]
    H, W = right.shape[:2]
    points = np.array([framing.project(*pt) for pt in face[OVAL]]) * np.float32([W, H])
    lo = points.min(axis=0)
    hi = points.max(axis=0)
    if np.any(lo >= [W, H]) or np.any(hi < 0):
        raise ValueError("当前画面没有保留这张脸，请调整裁切")
    pad = np.maximum(6, (hi - lo) * 0.10)
    x, y = np.maximum(0, lo - pad).astype(int)
    u, v = np.minimum([W, H], hi + pad).astype(int)
    return left[y:v, x:u].copy(), right[y:v, x:u].copy()


def full_proof(path, recipe, scene, version, proof=None):
    if stamp(path) != version:
        raise ValueError("原片已改变，请重新关联。")
    src, _ = native(path)
    base = src.proxy()
    src = _raw_develop(src, path, version, recipe)
    work, space = src.working(recipe.working)
    out, _ = _pipeline(
        work, scene, recipe, preview=True, work=space, proxy=base, full_quality=True, source_alpha=src.alpha
    )
    if src.alpha is not None:
        base = flatten(base, src.alpha, True)
    display, _ = (proof or Proof()).view(out, space)
    frame = Framing(base.shape, recipe.frame)
    if proof and proof.display:
        base = convert(base, SRGB, proof.display, np.uint8)
    return frame.apply(base), display
