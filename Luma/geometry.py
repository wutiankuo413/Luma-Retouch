"""Parametric portrait warps plus reversible crop coordinates for all manual tools."""

from __future__ import annotations

import math

import cv2 as cv
import numpy as np
from pixels import sample, stripes, unit, vector
from recipe import BODY_WARP, ID_SIZES, RATIOS, SHAPE_KEYS


def normal(v):
    return v / max(1e-5, float(np.linalg.norm(v)))


class Field:
    """Inverse displacement field on a bounded grid; full-resolution pixels sampled once."""

    def __init__(self, shape):
        self.H, self.W = shape[:2]
        self.scale = min(1.0, 1480 / max(self.H, self.W))
        self.w = max(2, round(self.W * self.scale))
        self.h = max(2, round(self.H * self.scale))
        self.shift = np.zeros((self.h, self.w, 2), np.float32)
        self.scalevec = np.float32([self.w / self.W, self.h / self.H])

    def move(self, at, r, delta=(0.0, 0.0), *, axis=None, along=0.0, across=0.0, aspect=1.0):
        if not (np.any(delta) or along or across) or r < 2:
            return
        anchor = np.float32(at) * self.scalevec
        radius = r * self.scale
        d = radius * max(aspect, 1)
        x0, y0 = np.maximum(0, np.floor(anchor - d)).astype(int)
        x1, y1 = np.minimum([self.w, self.h], np.ceil(anchor + d) + 1).astype(int)
        if x1 <= x0 or y1 <= y0:
            return
        x = np.arange(x0, x1, dtype=np.float32)[None, :] - anchor[0]
        y = np.arange(y0, y1, dtype=np.float32)[:, None] - anchor[1]
        ax, ay = (1.0, 0.0) if axis is None else normal(axis)
        u = ax * x + ay * y
        v = ay * x - ax * y
        effort = unit(1 - (u * u + v * v / (aspect * aspect)) / (radius * radius)) ** 2
        # Forward desired motion = positive; inverse lookup runs in the opposite direction.
        f = self.shift[y0:y1, x0:x1]
        f[..., 0] -= effort * (delta[0] + (along * ax * u + across * ay * v) / self.scale)
        f[..., 1] -= effort * (delta[1] + (along * ay * u - across * ax * v) / self.scale)

    def contour(self, p, s, d, right, down):
        if not any(s.get(k) for k in ("small", "narrow", "slim", "jaw", "cheek", "chin", "forehead")):
            return
        center = p[10] * 0.488 + p[152] * 0.512
        origin = center * self.scalevec
        size = d * self.scale
        x0, y0 = np.maximum(0, np.floor(origin - size * 1.1)).astype(int)
        x1, y1 = np.minimum([self.w, self.h], np.ceil(origin + size * 1.1)).astype(int)
        if x0 >= x1 or y0 >= y1:
            return
        gx = (np.arange(x0, x1, dtype=np.float32) - origin[0])[None, :] / size
        gy = (np.arange(y0, y1, dtype=np.float32) - origin[1])[:, None] / size
        sx = np.zeros((y1 - y0, x1 - x0), np.float32)
        sy = np.zeros_like(sx)
        den = np.full_like(sx, 0.25)

        def control(k, x=0, y=0, r=0.22, power=1.0):
            # Compact support keeps the solve proportional to face area.
            u, v = (p[k] - center) / d
            a, b = np.maximum(0, np.floor(origin + np.float32([u - r, v - r]) * size) - [x0, y0]).astype(int)
            c, e = np.minimum(
                [x1 - x0, y1 - y0], np.ceil(origin + np.float32([u + r, v + r]) * size) - [x0, y0]
            ).astype(int)
            if c <= a or e <= b:
                return
            w = unit(1 - ((gx[:, a:c] - u) ** 2 + (gy[b:e] - v) ** 2) / (r * r)) ** 3 * power
            sx[b:e, a:c] += w * x
            sy[b:e, a:c] += w * y
            den[b:e, a:c] += w

        def window(t, mid, sigma):
            return math.exp(-0.5 * ((t - mid) / sigma) ** 2)

        for sign, ids in (
            (-1, (127, 234, 93, 132, 58, 172, 136, 150, 149, 176, 148)),
            (1, (356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377)),
        ):
            seen = float(np.clip(vector(p, ids[1], 1) / (d * 0.45), 0.36, 1.0))
            for j, k in enumerate(ids):
                t = j / (len(ids) - 1)
                a = 0.033 * s["slim"] * window(t, 0.44, 0.21) + 0.026 * s.get("narrow", 0) * window(
                    t, 0.28, 0.36
                )
                a -= 0.030 * s["jaw"] * window(t, 0.57, 0.15) + 0.028 * s["cheek"] * window(t, 0.19, 0.14)
                control(k, sign * 0.055 * math.tanh(a / 0.055) * seen, -0.03 * s["chin"] * window(t, 1, 0.14))
        for k in (33, 133, 263, 362, 168, 1, 61, 291, 98, 327, 13, 17, 70, 300, 145, 374):
            control(k, r=0.19, power=2.3)
        control(152, y=-0.043 * s["chin"], power=1.4)
        control(10, y=0.043 * s["forehead"], r=0.36)
        ratio = np.clip(vector(p, 10, 152) / (2 * d), 0.48, 0.74)
        t = np.hypot((gx * right[0] + gy * right[1]) / 0.5, (gx * down[0] + gy * down[1]) / ratio)
        envelope = unit((1.435 - t) / 0.49)
        envelope *= envelope * (3 - 2 * envelope)
        shrink = 0.056 * s.get("small", 0)
        sx /= den
        sy /= den
        dx = (gx * shrink / (1 - shrink) + sx * right[0] + sy * down[0]) * envelope
        dy = (gy * shrink / (1 - shrink) + sx * right[1] + sy * down[1]) * envelope
        cap = d / (1 + ((dx * dx + dy * dy) / (0.078**2)) ** 2) ** 0.25
        self.shift[y0:y1, x0:x1, 0] += dx * cap
        self.shift[y0:y1, x0:x1, 1] += dy * cap

    def face(self, p, s):
        d = vector(p, 234, 454)
        right = normal(p[263] - p[33])
        down = np.float32([-right[1], right[0]])
        if d < 26:
            return
        self.contour(p, s, d, right, down)
        for side, sign in [(0, -1), (1, 1)]:
            outer = p[(33, 263)[side]]
            inner = p[(133, 362)[side]]
            size = s["bigger"] * 0.152
            self.move(
                (outer + inner) * 0.5,
                d * 0.21,
                right * (sign * d * 0.022 * s["spacing"]),
                along=size,
                across=size,
                axis=right,
                aspect=0.80,
            )
            self.move(outer, d * 0.123, -down * d * 0.023 * s["eyeTilt"])
            self.move(p[(98, 327)[side]], d * 0.126, right * (sign * d * 0.022 * s["nose"]))
            corner = p[(61, 291)[side]]
            self.move(corner, 0.139 * d, (right * sign * 0.014 - down * 0.036) * d * s["smile"])
        self.move(p[1], d * 0.185, down * d * 0.034 * s["noseLen"])
        self.move(
            (p[13] + p[14]) * 0.5,
            d * 0.265,
            along=0.115 * s["lipSize"],
            across=0.24 * s["lipSize"],
            axis=right,
            aspect=0.63,
        )

    def pose(self, pose, s):
        p = pose[:, :2] * np.float32([self.W, self.H])

        def seen(*ids):
            return all(
                pose[i, 2] > 0.48 and np.all((pose[i, :2] > -0.08) & (pose[i, :2] < 1.08)) for i in ids
            )

        if not seen(11, 12):
            return
        shoulder = (p[11] + p[12]) * 0.5
        width = vector(p, 11, 12)
        if width < 18:
            return
        axis = normal(p[11] - p[12])
        self.move(shoulder, 1.12 * width, axis=axis, along=s["shoulder"] * 0.137, aspect=0.39)
        if seen(0):
            self.move(p[0], 0.68 * width, along=0.115 * s["headSize"], across=0.115 * s["headSize"])
        if seen(23, 24):
            hip = (p[23] + p[24]) * 0.5
            trunk = float(np.linalg.norm(hip - shoulder))
            if trunk > width * 0.42:
                waist = 0.37 * shoulder + 0.63 * hip
                self.move(waist, width * 0.89, axis=axis, along=-0.15 * s["waist"], aspect=0.47)
                self.move(hip, 0.98 * width, axis=axis, along=0.12 * s["hips"], aspect=0.50)

        def limb(a, b, amt, radius):
            if not amt or not seen(a, b):
                return
            v = p[b] - p[a]
            length = vector(p, a, b)
            if length < 8:
                return
            width_axis = normal(np.float32([v[1], -v[0]]))
            self.move(
                (p[a] + p[b]) * 0.5,
                radius,
                axis=width_axis,
                along=-amt * 0.185,
                aspect=max(1.0, length * 0.78 / radius),
            )

        for side in (0, 1):
            limb(11 + side, 13 + side, s["arms"], 0.29 * width)
            limb(13 + side, 15 + side, s["arms"] * 0.83, 0.23 * width)
            limb(23 + side, 25 + side, s["legs"], 0.39 * width)
            limb(25 + side, 27 + side, s["legs"] * 0.78, 0.305 * width)
            if seen(23 + side, 25 + side, 27 + side) and s["legLength"]:
                hip, knee, ankle = p[23 + side], p[25 + side], p[27 + side]
                direct = ankle - hip
                self.move(knee, 0.61 * width, direct * 0.024 * s["legLength"], axis=axis, aspect=1.46)
                self.move(ankle, 0.76 * width, direct * 0.056 * s["legLength"], axis=axis, aspect=1.4)

    def push(self, stroke):
        pts = np.float32(stroke["points"]) * [self.W, self.H]
        r = stroke["radius"] * max(self.W, self.H)
        power = stroke.get("power", 0.75)
        for start, end in zip(pts, pts[1:]):
            delta = end - start
            length = float(np.linalg.norm(delta))
            pieces = max(1, int(math.ceil(length / max(r * 0.32, 2.0))))
            for i in range(pieces):
                self.move(start + delta * ((i + 0.55) / pieces), r, delta * power / pieces)

    def warp(self, im):
        h, w = im.shape[:2]
        out = im.copy()
        for top, end in stripes(im.shape, 900000):
            rel = sample(self.shift, w, h, top, end)
            if not np.any(rel):
                continue
            rel = rel * np.float32([w / self.W, h / self.H])
            rel[:, :, 0] += np.arange(w, dtype=np.float32)[None, :]
            rel[:, :, 1] += np.arange(top, end, dtype=np.float32)[:, None]
            out[top:end] = cv.remap(im, rel, None, cv.INTER_CUBIC, borderMode=cv.BORDER_REFLECT_101)
        return out


def displacement(shape, scene, recipe):
    hand = [stroke for stroke in recipe.strokes if stroke["kind"] == "push"]
    faces = bool(scene.faces) and recipe.any(SHAPE_KEYS)
    body = bool(scene.poses) and recipe.any(BODY_WARP)
    if not (hand or faces or body):
        return None
    field = Field(shape)
    if faces:
        for idx, face in enumerate(scene.faces):
            field.face(face * np.float32([shape[1], shape[0]]), recipe.factors(idx))
    if body:
        for p in scene.poses:
            field.pose(p, recipe.factors())
    if recipe.warp_guard and (faces or body) and scene.parts:
        mask = scene.mask("subject", field.w, field.h)
        if np.any(mask > 0.35):
            radius = max(3, round(max(field.w, field.h) * 0.009))
            expanded = cv.dilate(
                mask, cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
            )
            guard = cv.GaussianBlur(expanded, (0, 0), max(1, radius * 0.68))
            field.shift *= unit(guard * 1.35)[..., None]
    for stroke in hand:
        field.push(stroke)
    return field


def auto_id(frame, scene, shape, ratio):
    """Center the largest face and leave headroom; only a framing aid, not a compliance check."""
    if ratio not in ID_SIZES or not scene.faces:
        return frame
    h, w = shape[:2]
    x = frame.copy()
    x.update(ratio=ratio, quarter=0, angle=0, flip=False, box=None)
    face = max(scene.faces, key=lambda f: vector(f, 10, 152))
    cx = float((face[234, 0] + face[454, 0]) * 0.5)
    eyes = float((face[33, 1] + face[263, 1]) * 0.5)
    full = Framing(shape, x | dict(scale=1))
    desired = float(abs(face[152, 1] - face[10, 1]) * h * 1.69)
    x["scale"] = max(0.10, min(1.0, desired / full.out_h))
    x["x"] = cx
    x["y"] = eyes + 0.104 * full.out_h * x["scale"] / h
    return x


class Framing:
    """Map between uncropped pixels and output pixels (quarter turns, flip, straightening)."""

    def __init__(self, shape, frame):
        H, W = shape[:2]
        self.src_w, self.src_h = W, H
        quarter = frame.get("quarter", 0) % 4
        w, h = (W, H) if quarter % 2 == 0 else (H, W)
        self.quarter = quarter
        self.flip = bool(frame.get("flip"))
        self.angle = float(frame.get("angle", 0))
        self.w, self.h = w, h
        self.rot = cv.getRotationMatrix2D(((w - 1) * 0.5, (h - 1) * 0.5), -self.angle, 1)
        ratio = frame.get("ratio", "原始")
        target = RATIOS.get(ratio)
        if ratio == "自由" and frame.get("box"):
            x, y, u, v = frame["box"]
            aspect = max(0.03, min(35.0, (u - x) * w / max(1.0, (v - y) * h)))
        else:
            aspect = target[0] / target[1] if target else w / h
        radians = math.radians(abs(self.angle))
        co, si = math.cos(radians), math.sin(radians)
        # Largest centred rectangle that fits a rotated source without blank triangles.
        full = min(w / (co * aspect + si), h / (co + si * aspect))
        z = max(0.045, min(1.0, frame.get("scale", 1)))
        if ratio == "自由" and frame.get("box"):
            z = min(z, max(0.045, (v - y) * h / full))
        self.out_h = max(1, min(h, round(full * z)))
        self.out_w = max(1, min(w, round(full * z * aspect)))
        cx = float(frame.get("x", 0.5)) * w
        cy = float(frame.get("y", 0.5)) * h
        # Clamp the desired centre in the source's unrotated frame.
        a, b = self.rot[0, :2]
        dx = a * (cx - w * 0.5) - b * (cy - h * 0.5)
        dy = b * (cx - w * 0.5) + a * (cy - h * 0.5)
        rx = max(0, (w - co * self.out_w - si * self.out_h) * 0.5)
        ry = max(0, (h - si * self.out_w - co * self.out_h) * 0.5)
        dx, dy = np.clip(dx, -rx, rx), np.clip(dy, -ry, ry)
        self.x = int(np.clip(round(a * dx + b * dy + (w - self.out_w) * 0.5), 0, w - self.out_w))
        self.y = int(np.clip(round(-b * dx + a * dy + (h - self.out_h) * 0.5), 0, h - self.out_h))

    def orient(self, im):
        if self.quarter:
            im = np.rot90(im, -self.quarter)
        if self.flip:
            im = im[:, ::-1]
        return np.ascontiguousarray(im)

    def apply(self, im):
        im = self.orient(im)
        if self.angle:
            m = self.rot.copy()
            m[:, 2] -= [self.x, self.y]
            return cv.warpAffine(
                im, m, (self.out_w, self.out_h), flags=cv.INTER_CUBIC, borderMode=cv.BORDER_REFLECT_101
            )
        return np.ascontiguousarray(im[self.y : self.y + self.out_h, self.x : self.x + self.out_w])

    def point(self, u, v):
        inv = cv.invertAffineTransform(self.rot)
        x, y = inv @ np.float64([u * self.out_w + self.x - 0.5, v * self.out_h + self.y - 0.5, 1])
        x = (x + 0.5) / self.w
        y = (y + 0.5) / self.h
        if self.flip:
            x = 1 - x
        for _ in range(self.quarter):
            x, y = y, 1 - x
        return [round(float(unit(x)), 6), round(float(unit(y)), 6)]

    def radius(self, r):
        return r * max(self.out_w, self.out_h) / max(self.src_w, self.src_h)

    def project(self, x, y):
        for _ in range(self.quarter):
            x, y = 1 - y, x
        if self.flip:
            x = 1 - x
        u, v = self.rot @ np.float64([x * self.w - 0.5, y * self.h - 0.5, 1])
        return ((u + 0.5 - self.x) / self.out_w, (v + 0.5 - self.y) / self.out_h)
