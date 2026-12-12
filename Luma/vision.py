"""Offline face, pose, semantic and portrait-matte inference.

Only normalized geometry and byte masks leave the inference functions. Full size
exports can reuse the preview analysis without retaining original-sized buffers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from threading import RLock

import cv2 as cv
import numpy as np
from accelerator import ASSETS, MODELS, runtime
from pixels import (
    blur,
    bounds,
    byte,
    fit,
    gray,
    polygon,
    resize,
    rgb8,
    sample,
    smoothstep,
    unit,
    vector,
)

_tasks = {}
_mp_lock = RLock()
PREVIEW = 1920

EYES = (
    [33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7],
    [362, 398, 384, 385, 386, 387, 388, 466, 263, 249, 390, 373, 374, 380, 381, 382],
)
BROWS = ([70, 63, 105, 66, 107, 55, 65, 52, 53, 46], [336, 296, 334, 293, 300, 276, 283, 282, 295, 285])
MOUTH = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146]
INNER = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95]
OVAL = [
    10,
    338,
    297,
    332,
    284,
    251,
    389,
    356,
    454,
    323,
    361,
    288,
    397,
    365,
    379,
    378,
    400,
    377,
    152,
    148,
    176,
    149,
    150,
    136,
    172,
    58,
    132,
    93,
    234,
    127,
    162,
    21,
    54,
    103,
    67,
    109,
]


def _task(kind):
    import mediapipe as mp

    if kind in _tasks:
        return _tasks[kind]
    vision = mp.tasks.vision

    def options(path):
        return mp.tasks.BaseOptions(model_asset_buffer=path.read_bytes())

    if kind == "face":
        opt = vision.FaceLandmarkerOptions(
            base_options=options(ASSETS / "face_landmarker.task"),
            num_faces=8,
            min_face_detection_confidence=0.4,
            min_face_presence_confidence=0.45,
        )
        obj = vision.FaceLandmarker.create_from_options(opt)
    elif kind == "semantic":
        opt = vision.ImageSegmenterOptions(
            base_options=options(MODELS / "selfie.tflite"),
            output_confidence_masks=True,
            output_category_mask=False,
        )
        obj = vision.ImageSegmenter.create_from_options(opt)
    elif kind == "click":
        opt = vision.InteractiveSegmenterOptions(
            base_options=options(MODELS / "magic_touch.tflite"),
            output_confidence_masks=True,
            output_category_mask=False,
        )
        obj = vision.InteractiveSegmenter.create_from_options(opt)
    elif kind == "pose":
        opt = vision.PoseLandmarkerOptions(
            base_options=options(MODELS / "pose.task"),
            num_poses=4,
            min_pose_detection_confidence=0.46,
            min_pose_presence_confidence=0.45,
        )
        obj = vision.PoseLandmarker.create_from_options(opt)
    else:
        raise ValueError(kind)
    _tasks[kind] = obj
    return obj


def _mp_image(rgb):
    import mediapipe as mp

    return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))


def close_models():
    with _mp_lock:
        for model in _tasks.values():
            model.close()
        _tasks.clear()
        _yunet.cache_clear()
    runtime.close()


@lru_cache(maxsize=1)
def _yunet():
    return cv.FaceDetectorYN.create(
        "onnx", (MODELS / "yunet.onnx").read_bytes(), b"", (320, 320), 0.68, 0.35, 1000
    )


def face_box(points, shape, ratio=1.38):
    h, w = shape[:2]
    p = points[OVAL] * np.float32([w, h])
    center = (p.max(0) + p.min(0)) * 0.5
    side = max(np.ptp(p, axis=0)) * ratio
    x, y = center - side * 0.5
    return (
        max(0.0, float(x / w)),
        max(0.0, float(y / h)),
        min(1.0, float((x + side) / w)),
        min(1.0, float((y + side) / h)),
    )


def _landmarks(rgb):
    if min(rgb.shape[:2]) < 12:
        return []
    result = _task("face").detect(_mp_image(rgb))
    return [np.array([(p.x, p.y) for p in f], np.float32) for f in result.face_landmarks]


def detect(rgb):
    """Find close-ups directly and recover small faces with YuNet-guided crops."""
    if min(rgb.shape[:2]) < 28:
        return []
    with _mp_lock:
        im = fit(rgb8(rgb), 1600)
        h, w = im.shape[:2]
        faces = []

        def add(face):
            pt = face * np.float32([w, h])
            span = vector(pt, 234, 454)
            height = vector(pt, 10, 152)
            if (
                span < 22
                or height < 30
                or span > 1.55 * height
                or not np.all((face[1] >= 0) & (face[1] <= 1))
            ):
                return
            for f in faces:
                if (
                    np.linalg.norm((face[1] - f[1]) * [w, h])
                    < max(height, vector(f * np.float32([w, h]), 10, 152)) * 0.40
                ):
                    return
            faces.append(face)

        for f in _landmarks(im):
            add(f)
        probe = fit(im, 1152)
        ph, pw = probe.shape[:2]
        locator = _yunet()
        locator.setInputSize((pw, ph))
        boxes = locator.detect(cv.cvtColor(probe, cv.COLOR_RGB2BGR))[1]
        if boxes is not None:
            for row in boxes[:18]:
                if len(faces) >= 10:
                    break
                left, top, bw, bh = row[:4]
                cx, cy = (left + bw / 2) / pw, (top + bh / 2) / ph
                if bh * h / ph < 31 or any(
                    abs(f[1, 0] - cx) * pw < 0.52 * bw and abs(f[1, 1] - cy) * ph < 0.51 * bh for f in faces
                ):
                    continue
                length = max(bh, bw) * 0.98
                x, y, u, v = bounds(
                    [cx - length / pw, cy - length / ph, cx + length / pw, cy + length / ph], w, h
                )
                for patch in _landmarks(im[y:v, x:u]):
                    add((patch * np.float32([u - x, v - y]) + np.float32([x, y])) / np.float32([w, h]))
        return sorted(faces, key=lambda f: f[1, 0])


def detect_pose(im):
    with _mp_lock:
        poses = _task("pose").detect(_mp_image(fit(rgb8(im), 1180))).pose_landmarks
        values = [np.float32([(p.x, p.y, p.visibility or 0) for p in pose]) for pose in poses]
        return sorted(values, key=lambda p: p[0, 0])


def semantic(im):
    # 0 background, 1 hair, 2 body skin, 3 face skin, 4 clothes, 5 accessories.
    small = fit(im, 704)
    with _mp_lock:
        result = _task("semantic").segment(_mp_image(small))
        data = [
            byte(mask.numpy_view().reshape(mask.height, mask.width) * 255) for mask in result.confidence_masks
        ]
    if len(data) != 6:
        raise ValueError("分区模型类别数不正确")
    return data


def click_region(im, point):
    """Single-point object segmentation in original, normalized coordinates."""
    import mediapipe as mp
    from mediapipe.tasks.python.components.containers.keypoint import NormalizedKeypoint

    source = rgb8(fit(im, 960))
    rect = mp.tasks.vision.InteractiveSegmenterRegionOfInterest
    roi = rect(format=rect.Format.KEYPOINT, keypoint=NormalizedKeypoint(x=point[0], y=point[1]))
    with _mp_lock:
        res = _task("click").segment(_mp_image(source), roi)
        mask = res.confidence_masks[-1]
        weight = mask.numpy_view().reshape(mask.height, mask.width).copy()
    h, w = weight.shape
    if weight[min(h - 1, int(h * point[1])), min(w - 1, int(w * point[0]))] < 0.25 and weight.mean() > 0.54:
        weight = 1 - weight
    weight = smoothstep((weight - 0.24) / 0.5)
    if np.count_nonzero(weight > 0.5) < 8:
        raise ValueError("选区太小，请尝试点击物体内部。")
    guide = gray(source).astype(np.float32) / 255
    refined = cv.ximgproc.guidedFilter(guide, weight, max(2, round(max(h, w) * 0.005)), 0.0012)
    return byte(unit(refined) * 255)


def _tensor(im, w, h):
    a = cv.resize(
        im, (w, h), interpolation=cv.INTER_AREA if max(im.shape[:2]) > max(w, h) else cv.INTER_LINEAR
    )
    return ((a.astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)[None]


def _matte(im, sem):
    """Keep the subject's aspect ratio, with a bounded set of DML input shapes."""
    h, w = im.shape[:2]
    if w / h > 1.12:
        size = (768, 512)
    elif w / h < 0.89:
        size = (512, 768)
    else:
        size = (640, 640)
    alpha = runtime.run("modnet", _tensor(im, *size))[0, 0]
    reduced = fit(im, 1280)
    H, W = reduced.shape[:2]
    alpha = resize(alpha, W, H)
    rough = 1 - resize(sem[0], W, H).astype(np.float32) / 255
    if np.mean(alpha > 0.55) < 0.012 and np.mean(rough > 0.75) > 0.025:
        alpha = rough
    # Retain detail from MODNet where the semantic model has a coarse edge.
    guide = gray(reduced).astype(np.float32) / 255
    matte = cv.ximgproc.guidedFilter(guide, alpha, max(2, round(max(H, W) * 0.004)), 0.0011)
    return byte(255 * unit(0.65 * alpha + 0.35 * matte))


@dataclass
class SkinPrediction:
    box: tuple
    blend: np.ndarray
    spots: np.ndarray | None = None
    repair: np.ndarray | None = None


def predict_skin(im, face, with_spots=True):
    """Predict an adaptive blend layer and sparse repairs, never re-synthesize a face."""
    h, w = im.shape[:2]
    rect = face_box(face, im.shape, 1.48)
    x, y, u, v = bounds(rect, w, h)
    patch = im[y:v, x:u]
    if min(patch.shape[:2]) < 85:
        return None
    rgb = _tensor(patch, 512, 512)

    def fused(input_rgb):
        # Predict the tonal layer after spot removal, so the same blemish
        # isn't brightened a second time by the global skin model.
        pred = runtime.run("portrait_blend", input_rgb)[0].transpose(1, 2, 0)
        return SkinPrediction(rect, byte(255 * pred))

    if not with_spots or min(patch.shape[:2]) < 148:
        return fused(rgb)
    field = runtime.run("spot_map", _tensor(patch, 768, 768))[0, 0]
    prob = 1 / (1 + np.exp(-np.clip(field, -30, 30)))
    q = (face * [w, h] - [x, y]) * [768 / (u - x), 768 / (v - y)]
    valid = polygon((768, 768), q[OVAL], 1.5, -3)
    for feature in [*EYES, *BROWS, MOUTH, [98, 2, 327, 294, 4, 64]]:
        valid *= 1 - polygon((768, 768), q[feature], 1.2, 6)
    probability = prob * valid
    hard = byte((probability > 0.34) * 255.0)
    # Discard large connected patches. These tend to be hair, accessories or shadows.
    n, labels, stats, _ = cv.connectedComponentsWithStats(hard, 8)
    sizes = stats[:, cv.CC_STAT_AREA]
    keep = (
        (sizes >= 3) & (sizes < 1300) & (stats[:, cv.CC_STAT_WIDTH] < 58) & (stats[:, cv.CC_STAT_HEIGHT] < 58)
    )
    keep[0] = False
    selected = keep[labels]
    if not np.any(selected):
        return fused(rgb)
    matte = smoothstep((probability - 0.28) / 0.23) * selected
    confidence = blur(cv.dilate(matte, np.ones((3, 3), np.uint8)), 1.25) * valid
    valid_mask = 1 - resize(matte, 512, 512, cv.INTER_AREA)[None, None]
    fill = runtime.run("spot_fill", rgb * valid_mask, valid_mask)[0].transpose(1, 2, 0)
    alpha = resize(confidence, 512, 512, cv.INTER_AREA)[None, None]
    result = fused(rgb + (fill.transpose(2, 0, 1)[None] - rgb) * alpha)
    result.spots = byte(255 * confidence)
    result.repair = byte((fill + 1) * 127.5)
    return result


@dataclass
class Scene:
    faces: list = field(default_factory=list)
    parts: dict = field(default_factory=dict)
    skin: dict = field(default_factory=dict)
    poses: object = None
    notes: list = field(default_factory=list)
    objects: dict = field(default_factory=dict)
    table: object = None
    sky: object = None
    terrain: object = None
    parsed: bool = False
    parsing: dict = field(default_factory=dict)
    distance: object = None
    matte_cache: object = None
    repair_cache: dict = field(default_factory=dict)
    lock: object = field(default_factory=RLock, repr=False)

    def warn(self, label, ex):
        note = f"{label} · {str(ex)[:240]}"
        if note not in self.notes:
            self.notes.append(note)

    def ensure(self, rgb, *, masks=False, beauty=False, shape=False):
        with self.lock:
            need_mask = masks and not self.parts
            need_face = beauty and len(self.skin) < len(self.faces)
            need_pose = shape and self.poses is None
            if not any((need_mask, need_face, need_pose)):
                return
            small = rgb8(fit(rgb, PREVIEW))
            if need_mask:
                try:
                    sem = semantic(small)
                    try:
                        alpha = _matte(small, sem)
                    except Exception as ex:
                        self.warn("精细抠图改用分区蒙版", ex)
                        alpha = 255 - sem[0]
                    self.parts = {
                        "subject": alpha,
                        "hair": sem[1],
                        "body": sem[2],
                        "face": sem[3],
                        "clothes": sem[4],
                        "other": sem[5],
                    }
                except Exception as ex:
                    self.warn("人物分区失败", ex)
            if need_face:
                for idx, face in enumerate(self.faces):
                    if idx not in self.skin:
                        try:
                            self.skin[idx] = predict_skin(small, face)
                        except Exception as ex:
                            self.skin[idx] = None
                            self.warn("皮肤模型改用局部明暗算法", ex)
            if need_pose:
                try:
                    self.poses = detect_pose(small)
                except Exception as ex:
                    self.poses = []
                    self.warn("姿态定位失败", ex)

    def get_object(self, im, point):
        with self.lock:
            key = tuple(point)
            if key not in self.objects:
                if len(self.objects) > 18:
                    self.objects.pop(next(iter(self.objects)))
                self.objects[key] = click_region(im, key)
            return self.objects[key]

    def size_bytes(self):
        total = sum(x.nbytes for x in self.parts.values())
        for pred in self.skin.values():
            if pred:
                total += sum(x.nbytes for x in [pred.blend, pred.spots, pred.repair] if x is not None)
        return total

    def mask(self, name, w, h, start=0, stop=None):
        stop = h if stop is None else stop
        if name == "all":
            return np.ones((stop - start, w), np.float32)
        if name == "back":
            return 1 - self.mask("subject", w, h, start, stop)
        if name == "skin":
            return unit(self.mask("face", w, h, start, stop) + self.mask("body", w, h, start, stop))
        data = self.parts.get(name)
        if data is None:
            return np.zeros((stop - start, w), np.float32)
        return sample(data, w, h, start, stop).astype(np.float32) / 255


def scan(rgb):
    scene = Scene()
    try:
        scene.faces = detect(rgb)
    except Exception as ex:
        scene.warn("人脸识别失败", ex)
    return scene
