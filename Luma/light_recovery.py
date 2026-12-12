"""Offline recovery of recorded tones. No fabricated detail or generative fill."""

from dataclasses import dataclass
import cv2 as cv
import numpy as np
from pixels import fit, sample, cast, stripes, maxval, rgb8, unit


@dataclass(frozen=True)
class Reading:
    shadows: int
    highlights: int
    mid: int
    dark: float
    bright: float
    name: str

    def preset(self, mode):
        lo, hi, mid = self.shadows, self.highlights, self.mid
        if mode == "暗部":
            lo, hi, mid = max(58, lo), 0, 0
        if mode == "高光":
            lo, hi, mid = 0, max(58, hi), 0
        if mode == "关闭":
            lo = hi = mid = 0
        return {"drLift": lo, "drRoll": hi, "drMid": mid}


def luma(rgb):
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def measure(rgb, alpha=None):
    """Analyse the unedited display proxy, ignoring fully transparent pixels."""
    s = rgb8(fit(rgb, 600)).reshape(-1, 3)
    if alpha is not None:
        active = fit(alpha, 600).ravel() > maxval(alpha) * 0.5
        if active.size == len(s):
            s = s[active]
    if not len(s):
        return Reading(0, 0, 0, 0, 0, "无可见区域")
    y = luma(s.astype(np.float32))
    p2, p10, p50, p90, p98 = np.percentile(y, [2, 10, 50, 90, 98])
    dark = float((np.max(s, axis=1) <= 2).mean())
    bright = float((np.min(s, axis=1) >= 253).mean())
    # Scale from both the fraction and the depth of each tail. Ignore isolated hot pixels.
    pos = lambda v: max(0.0, float(v))
    lo = pos(73 - p10) * 0.64 + pos(28 - p2) * 0.46 + float((y < 64).mean()) * 26
    hi = pos(p90 - 180) * 0.64 + pos(p98 - 224) * 0.51 + float((y > 193).mean()) * 26
    wide = p90 - p10 >= 164 or (p2 < 36 and p98 > 218)
    if wide:
        lo *= 1.10
        hi *= 1.10
    mid = pos(98 - p50) * 0.65 - pos(p50 - 158) * 0.65
    if wide:
        mid *= 0.48
    if p98 - p2 < 3 and (dark + bright) > 0.94:
        lo = hi = mid = 0.0
    name = "大光比" if wide else "整体偏暗" if p50 < 90 else "整体偏亮" if p50 > 166 else "明暗适中"
    if dark + bright > 0.94:
        name = "可用细节很少"
    return Reading(
        round(min(85, lo)), round(min(85, hi)), int(round(np.clip(mid, -56, 56))), dark, bright, name
    )


def _curve(y, lift, roll, gain):
    p = y * gain / (1 + (gain - 1) * y)
    low = p < 0.5
    u = 2 * np.minimum(p, 1 - p)
    a = np.where(low, lift, roll).astype(np.float32) * u
    return p + np.where(low, 0.5, -0.5).astype(np.float32) * a * (1 - u) ** 2 / (1 + a) - y


def recover(im, params):
    """A monotonic shoulder/toe plus edge-aware local detail in working RGB."""
    lift = params.get("drLift", 0) * 0.037
    roll = params.get("drRoll", 0) * 0.037
    mid = params.get("drMid", 0)
    if not (lift or roll or mid):
        return
    gain = 2.0 ** (mid / 62)
    h, w = im.shape[:2]
    peak = maxval(im)
    small = fit(im, 1152).astype(np.float32) / peak
    y = luma(small)
    radius = max(2, round(0.016 * min(y.shape)))
    box = (2 * radius + 1,) * 2
    mean = cv.blur(y, box, borderType=cv.BORDER_REPLICATE)
    var = np.maximum(0, cv.blur(y * y, box, borderType=cv.BORDER_REPLICATE) - mean**2)
    influence = 0.0016 / (var + 0.0016)
    # Estimate illumination on a bounded grid. Reconstruct the edge using each
    # full-resolution pixel, so a bright window does not brighten its frame.
    for i, j in stripes(im.shape, 350000):
        strip = im[i:j]
        rgb = strip.astype(np.float32) / peak
        value = luma(rgb)
        err = sample(mean, w, h, i, j) - value
        base = value + err * sample(influence, w, h, i, j) / (1 + 320 * err * err)
        delta = _curve(value, lift, roll, gain)
        adjust = np.clip(_curve(base, lift, roll, gain) - delta, -0.018, 0.018)
        # Protect the two endpoints and the opposite half in one-sided modes.
        delta += 0.68 * adjust * unit(np.abs(delta) * 70) * unit(np.minimum(value, 1 - value) * 24)
        target = unit(value + delta)
        # Maintain hue while adapting saturation to available channel headroom.
        chroma = rgb - value[..., None]
        color_gain = np.minimum(
            1 + 1.5 * np.abs(delta),
            np.minimum(
                target / np.maximum(1e-7, -np.min(chroma, axis=2)),
                (1 - target) / np.maximum(1e-7, np.max(chroma, axis=2)),
            ),
        )
        strip[:] = cast((target[..., None] + chroma * color_gain[..., None]) * peak, im)


def warning_pixels(display):
    output = display.copy()
    output[np.min(display, axis=2) >= 253] = [255, 65, 97]
    output[np.max(display, axis=2) <= 2] = [44, 145, 255]
    return output


def raw_shoulder(source, alt):
    """Roll off auto-development clipping using a second linear RAW development.

    Both arrays use the same ProPhoto transfer curve. Match unsaturated midtones
    before forming the shoulder. If the second pass gives no headroom, do nothing.
    """
    if alt.shape != source.shape or source.dtype != np.uint16:
        return None
    a = fit(source, 1100).max(axis=2) / 65535.0
    b = fit(alt, 1100).max(axis=2) / 65535.0
    valid = (a > 0.28) & (a < 0.79) & (b > 0.06) & (b < 0.92)
    if valid.sum() < 48:
        return None
    factor = float(np.median(a[valid] / b[valid]))
    if not 1.02 < factor < 8:
        return None
    limit = float(np.percentile(b, 99.99)) * factor
    if limit < 1.025:
        return None
    knee = 0.72
    compressed = 0.995 - knee
    bend = 1 / compressed - 1 / (limit - knee)
    result = source.copy()
    for i, j in stripes(source.shape, 300000):
        orig = source[i:j].astype(np.float32) / 65535.0
        high = orig.max(axis=2)
        if high.max() <= knee:
            continue
        x = alt[i:j].astype(np.float32) * (factor / 65535.0)
        level = x.max(axis=2)
        d = np.maximum(level - knee, 0)
        new_max = knee + d / (1 + bend * d)
        mapped = x * (new_max / np.maximum(0.01, level))[..., None]
        # Do not mix pixels whose corresponding recovered exposure is inconsistent.
        weight = unit((high - knee) / 0.16) * unit((level - knee) / 0.12)
        weight *= unit((level - high + 0.09) / 0.08)
        result[i:j] = cast(65535.0 * (orig + (mapped - orig) * weight[..., None]), source)
    return result
