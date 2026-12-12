"""Bounded-memory image operations. RGB is sRGB, masks are 0..1 unless stored as uint8."""

import cv2 as cv
import numpy as np

cv.setNumThreads(4)


def fit(image, side):
    h, w = image.shape[:2]
    scale = min(1, side / max(h, w))
    if scale == 1:
        return image
    return cv.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv.INTER_AREA)


def resize(image, w, h, method=cv.INTER_LINEAR):
    if image.shape[:2] == (h, w):
        return image
    return cv.resize(image, (w, h), interpolation=method)


def unit(a):
    return np.clip(a, 0, 1)


def byte(a):
    return np.clip(a + 0.5, 0, 255).astype(np.uint8)


def gray(a):
    return cv.cvtColor(a, cv.COLOR_RGB2GRAY)


def maxval(a):
    return 65535 if a.dtype == np.uint16 else 255


def cast(a, ref):
    return np.clip(a + 0.5, 0, maxval(ref)).astype(ref.dtype)


def rgb8(a):
    if a.dtype == np.uint8:
        return a
    return cv.convertScaleAbs(a, alpha=1 / 257.0)


def blur(a, r):
    r = max(0.48, float(r))
    if r > 5:
        h, w = a.shape[:2]
        small = cv.resize(
            a, (max(2, round(w * 4 / r)), max(2, round(h * 4 / r))), interpolation=cv.INTER_AREA
        )
        return cv.resize(cv.GaussianBlur(small, (0, 0), 4), (w, h), interpolation=cv.INTER_LINEAR)
    return cv.GaussianBlur(a, (0, 0), r)


def soften(a, r):
    k = max(1, round(r))
    return cv.blur(cv.blur(a, (k * 2 + 1, k * 2 + 1)), (k + 1, k + 1))


def stripes(shape, tile=1500000):
    h, w = shape[:2]
    length = max(32, min(768, tile // max(w, 1)))
    for y in range(0, h, length):
        yield y, min(h, y + length)


def sample(a, w, h, start=0, stop=None, mode=cv.INTER_LINEAR):
    """Slice of a resized array with pixel-centre coordinates matching cv.resize."""
    stop = h if stop is None else stop
    if a.shape[:2] == (h, w):
        return a[start:stop]
    if start == 0 and stop == h:
        return cv.resize(a, (w, h), interpolation=mode)
    sy, sx = a.shape[0] / h, a.shape[1] / w
    mat = np.float32([[sx, 0, 0.5 * (sx - 1)], [0, sy, (start + 0.5) * sy - 0.5]])
    return cv.warpAffine(
        a, mat, (w, stop - start), flags=mode | cv.WARP_INVERSE_MAP, borderMode=cv.BORDER_REPLICATE
    )


def bounds(rect, w, h):
    x, y, u, v = rect
    return (
        max(0, min(w - 1, round(x * w))),
        max(0, min(h - 1, round(y * h))),
        max(1, min(w, round(u * w))),
        max(1, min(h, round(v * h))),
    )


def polygon(shape, pts, sigma=0, dilate=0):
    m = np.zeros(shape[:2], np.uint8)
    cv.fillPoly(m, [np.rint(pts).astype(np.int32)], 255, lineType=cv.LINE_AA)
    k = abs(round(dilate))
    if k:
        f = cv.dilate if dilate > 0 else cv.erode
        m = f(m, cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
    out = m.astype(np.float32) / 255
    return blur(out, sigma) if sigma else out


def disk(shape, center, rx, ry, angle=0.0, soft=0.3):
    """Feathered ellipse defined in the rotated frame of a face."""
    m = np.zeros(shape[:2], np.float32)
    cv.ellipse(
        m, tuple(np.rint(center).astype(int)), (max(1, int(rx)), max(1, int(ry))), float(angle), 0, 360, 1, -1
    )
    return blur(m, max(0.45, min(rx, ry) * soft))


def vector(points, i, j):
    return float(np.linalg.norm(points[i] - points[j]))


def smoothstep(a):
    a = unit(a)
    return a * a * (3 - 2 * a)
