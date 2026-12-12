"""16-bit RGB working spaces and display/print proofing with Little CMS 2.

Colour transforms operate on samples, not just on profile metadata. The inference
models get a separate sRGB proxy. No monitor profile is set system-wide.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from accelerator import ASSETS
from imagecodecs import _cms as cms
from pixels import rgb8, stripes

NAMES = {
    "srgb": "sRGB",
    "displayp3": "Display P3",
    "adobergb": "Adobe RGB (1998)",
    "prophoto": "ProPhoto RGB",
    "rec2020": "Rec. 2020",
}
WORK = {"auto": "自动保留原色域", **NAMES}
OUTPUT = {
    "srgb": "sRGB · 分享",
    "source": "与原片 ICC 一致",
    "work": "与工作空间一致",
    **{k: v for k, v in NAMES.items() if k != "srgb"},
}
PROFILES = {k: (ASSETS / "profiles" / (k + ".icc")).read_bytes() for k in NAMES}
SRGB = PROFILES["srgb"]
PROPHOTO = PROFILES["prophoto"]
LAB = cms.cms_profile("lab4")
FLAGS = int(cms.CMS.FLAGS.NOOPTIMIZE)
BPC = int(cms.CMS.FLAGS.BLACKPOINTCOMPENSATION)
INTENTS = ["感知", "相对比色", "饱和度", "绝对比色"]


@lru_cache(maxsize=48)
def info(profile):
    if len(profile) > 16 * 1024 * 1024:
        raise ValueError("ICC 文件超过 16 MB。")
    try:
        fields = cms.cms_info(profile)
    except Exception as ex:
        raise ValueError("无效的 ICC 配置文件。") from ex
    if fields["deviceclass"] not in ("display", "input", "output", "colorspace"):
        raise ValueError("仅支持设备或颜色空间配置文件。")
    return fields


def title(profile):
    return str(info(profile).get("description") or "嵌入的 RGB 配置")[:100]


def named(profile):
    for name, data in PROFILES.items():
        if profile == data:
            return name
    # Do not infer a space from a file extension or ignore an embedded TRC.
    return None


def read_profile(path, for_monitor=False):
    path = Path(path)
    if path.suffix.lower() not in (".icc", ".icm") or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("请选用小于 16 MB 的 .icc 或 .icm 文件。")
    data = path.read_bytes()
    allowed = ("rgb",) if for_monitor else ("rgb", "cmyk")
    if info(data)["colorspace"] not in allowed:
        raise ValueError("当前文件的颜色空间不适用。")
    # Exercise both directions before accepting an output proof profile.
    roundtrip(np.array([[[52, 105, 72], [98, 199, 120]]], np.uint8), SRGB, data, 1, True)
    return data


def _cast(a, dtype):
    dtype = np.dtype(dtype)
    if a.dtype == dtype:
        return a
    if dtype == np.uint8 and a.dtype == np.uint16:
        return rgb8(a)
    if dtype == np.uint16 and a.dtype == np.uint8:
        return a.astype(np.uint16) * 257
    raise ValueError("仅支持 8 位和 16 位无符号 RGB。")


def convert(a, src, dst, dtype=None, intent=1, bpc=False):
    dtype = np.dtype(dtype or a.dtype)
    if src == dst:
        return _cast(a, dtype)
    sc = info(src)["colorspace"]
    dc = info(dst)["colorspace"]
    if sc not in ("rgb", "cmyk", "gray") or dc not in ("rgb", "cmyk"):
        raise ValueError(f"不支持此颜色转换 · {sc} → {dc}")
    channels = 4 if dc == "cmyk" else 3
    output = np.empty((*a.shape[:2], channels), dtype)
    try:
        # Explicit packed data layout also disambiguates images 3 or 4 rows high.
        for i, j in stripes(a.shape, 3000000):
            cms.cms_transform(
                np.ascontiguousarray(a[i:j]),
                src,
                dst,
                colorspace=sc,
                outcolorspace=dc,
                planar=False,
                outplanar=False,
                outdtype=dtype,
                intent=int(intent),
                flags=FLAGS | (BPC if bpc and int(intent) == 1 else 0),
                out=output[i:j],
            )
    except (ValueError, cms.CmsError) as ex:
        raise ValueError(f"无法转换色彩配置 · {title(src)} → {title(dst)}") from ex
    return output


def to_lab(samples, profile):
    return cms.cms_transform(
        np.ascontiguousarray(samples),
        profile,
        LAB,
        colorspace="rgb",
        outcolorspace="lab",
        planar=False,
        outplanar=False,
        outdtype=np.float32,
        intent=1,
        flags=FLAGS,
    )


def work_profile(source, choice):
    if choice not in WORK:
        raise ValueError("工作空间参数无效。")
    if choice != "auto":
        return PROFILES[choice]
    if named(source) or (info(source).get("ismatrixshaper") and info(source)["colorspace"] == "rgb"):
        return source
    return PROPHOTO


def export_profile(choice, source, work):
    if choice == "work":
        return work
    if choice == "source":
        return source
    if choice not in PROFILES:
        raise ValueError("导出颜色空间参数无效。")
    return PROFILES[choice]


def roundtrip(samples, work, target, intent=1, bpc=True):
    dst = convert(samples, work, target, np.uint16, intent, bpc)
    return convert(dst, target, work, np.uint16, 1, False)


@dataclass
class Proof:
    target: object = None
    intent: int = 1
    bpc: bool = True
    warn: bool = False
    display: object = None

    def view(self, samples, work):
        monitor = self.display or SRGB
        if not self.target or self.target == work:
            return convert(samples, work, monitor, np.uint8), 0.0
        # Soft-proof in PCS. For CMYK the second leg simulates the print on the display.
        target = convert(samples, work, self.target, np.uint16, self.intent, self.bpc)
        display = convert(target, self.target, monitor, np.uint8, 3 if self.intent == 3 else 1).copy()
        if not self.warn:
            return display, 0.0
        count = 0
        for y, end in stripes(samples.shape, 340000):
            # Use device-independent Lab in both directions; never clip the comparison
            # to the screen gamut before checking the selected output gamut.
            lab_in = to_lab(samples[y:end], work)
            lab_out = cms.cms_transform(
                np.ascontiguousarray(target[y:end]),
                self.target,
                LAB,
                colorspace=info(self.target)["colorspace"],
                outcolorspace="lab",
                planar=False,
                outplanar=False,
                outdtype=np.float32,
                intent=1,
                flags=FLAGS,
            )
            err = np.sum((lab_in - lab_out) ** 2, axis=2)
            flag = err > 2.3**2
            count += int(np.count_nonzero(flag))
            display[y:end][flag] = [255, 36, 161]
        return display, 100 * count / max(1, samples.shape[0] * samples.shape[1])


@dataclass
class Source:
    data: np.ndarray
    profile: bytes = SRGB
    note: str = ""
    bits: int = 8
    alpha: np.ndarray | None = None

    def working(self, choice):
        space = work_profile(self.profile, choice)
        dtype = np.uint16 if space != SRGB or self.data.dtype == np.uint16 else np.uint8
        return convert(self.data, self.profile, space, dtype), space

    def proxy(self):
        return convert(self.data, self.profile, SRGB, np.uint8)


def apply_proxy_change(original, before, after, workspace):
    """Reintroduce only the retouch delta, never discard original out-of-sRGB colours."""
    if workspace == SRGB:
        return after
    result = original.copy()
    for i, j in stripes(original.shape, 1200000):
        b = before[i:j]
        a = after[i:j]
        if np.array_equal(a, b):
            continue
        first = convert(b, SRGB, workspace, np.uint16)
        second = convert(a, SRGB, workspace, np.uint16)
        v = result[i:j].astype(np.int32)
        v += second
        v -= first
        result[i:j] = np.clip(v, 0, 65535).astype(np.uint16)
    return result


@lru_cache(maxsize=1)
def romm_curve():
    v = np.arange(65536, dtype=np.float64) / 65535
    return np.rint(np.where(v < 1.0 / 512, v * 16, v ** (1.0 / 1.8)) * 65535).astype(np.uint16)
