"""Unicode-safe imports and non-overwriting exports. Retain source profiles and native precision."""

from __future__ import annotations

import io
import os
import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

import cv2 as cv
import numpy as np
import pillow_heif
import tifffile
from icc import PROFILES, PROPHOTO, SRGB, Source, convert, info, romm_curve
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pixels import fit, maxval, rgb8

pillow_heif.register_heif_opener()
RAW = set("cr2 cr3 nef nrw arw raf dng orf rw2 pef srw raw rwl 3fr iiQ".lower().split())
FORMATS = RAW | set("jpg jpeg jfif png bmp tif tiff webp heic heif avif".split())
FILTER = "照片 (" + " ".join("*." + x for x in sorted(FORMATS)) + ")"
_raw_lock = RLock()
MAX_PIXELS = 130_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def stamp(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def _orient(data, tag):
    if tag in [2, 3, 4]:
        if tag in [3, 4]:
            data = data[::-1]
        if tag in [2, 3]:
            data = data[:, ::-1]
    elif tag in [5, 6, 7, 8]:
        data = data.swapaxes(0, 1)
        if tag in [6, 7]:
            data = data[:, ::-1]
        if tag in [7, 8]:
            data = data[::-1]
    return np.ascontiguousarray(data)


def _flat(data):
    if data.ndim == 2:
        return cv.cvtColor(data, cv.COLOR_GRAY2RGB)
    if data.shape[2] == 4:
        mx = maxval(data)
        out = data[:, :, :3].copy()
        for i in range(0, len(data), 512):
            alpha = data[i : i + 512, :, 3:4].astype(np.float32) / mx
            out[i : i + 512] = out[i : i + 512] * alpha + mx * (1 - alpha) + 0.49
        return out
    return data


def _rgba(data, profile, side, note=""):
    if data.ndim != 3 or data.shape[2] != 4:
        return _source(_flat(data), profile, side, note)
    rgb = _source(np.ascontiguousarray(data[:, :, :3]), profile, side, note)
    a = data[:, :, 3]
    if np.min(a) < maxval(data):
        rgb.alpha = np.ascontiguousarray(fit(a, side) if side else a)
    return rgb


def _source(data, profile, side, note="", bits=None):
    if not data.size:
        raise ValueError("照片不含有效像素")
    if data.dtype not in (np.uint8, np.uint16):
        raise ValueError("暂不支持浮点或有符号样本")
    if data.ndim != 3 or data.shape[2] != 3:
        raise ValueError("需要 RGB 图像")
    if profile:
        try:
            icc = info(profile)
            if icc["colorspace"] != "rgb":
                raise ValueError("不是 RGB 色彩空间")
        except Exception:
            note = "原片 ICC 无效，按 sRGB 解码"
            profile = SRGB
    return Source(
        fit(data, side) if side else data,
        bytes(profile) if profile else SRGB,
        note,
        bits or data.dtype.itemsize * 8,
    )


def _raw_source(path, side, *, recover=False):
    import rawpy

    with _raw_lock:
        with rawpy.imread(io.BytesIO(path.read_bytes())) as raw:
            if raw.sizes.width * raw.sizes.height > MAX_PIXELS:
                raise ValueError("RAW 超过本版单张处理上限")
            if side and side <= 330 and not recover:
                try:
                    thumb = raw.extract_thumb()
                    if thumb.format == rawpy.ThumbFormat.JPEG:
                        image = ImageOps.exif_transpose(Image.open(io.BytesIO(thumb.data))).convert("RGB")
                        image.thumbnail((side, side))
                        return Source(np.array(image)), (raw.sizes.width, raw.sizes.height)
                except (rawpy.LibRawError, OSError, ValueError):
                    pass
            data = raw.postprocess(
                use_camera_wb=True,
                output_bps=16,
                output_color=rawpy.ColorSpace.ProPhoto,
                gamma=(1.0, 1.0),
                no_auto_bright=recover,
                bright=0.5 if recover else 1.0,
                highlight_mode=rawpy.HighlightMode.Blend if recover else rawpy.HighlightMode.Clip,
            )
    size = data.shape[1], data.shape[0]
    if side:
        data = fit(data, side)
    for i in range(0, data.shape[0], 500):
        data[i : i + 500] = romm_curve()[data[i : i + 500]]
    return Source(data, PROPHOTO, "相机白平衡 · RAW 显影", 16), size


def _read_tiff(path, side):
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        if page.imagewidth * page.imagelength > MAX_PIXELS:
            raise ValueError("照片超过 1.3 亿像素")
        if int(page.photometric) not in (2, 5) or page.bitspersample not in (8, 16):
            return None

        def tag(code, default=None):
            attr = page.tags.get(code, None)
            return default if attr is None else attr.value

        icc = tag(34675)
        orient = tag(274, 1)
        if int(page.photometric) == 5:
            if icc and info(icc)["colorspace"] == "cmyk" and page.samplesperpixel == 4:
                data = page.asarray()
                if int(page.planarconfig) == 2:
                    data = data.transpose(1, 2, 0)
                data = _orient(data, orient)
                size = (data.shape[1], data.shape[0])
                if side:
                    data = fit(data, side)
                rgb = convert(data, icc, PROPHOTO, np.uint16)
                return Source(rgb, PROPHOTO, "已从 CMYK TIFF 转换为 RGB", page.bitspersample), size
            if page.bitspersample == 16:
                raise ValueError("16 位 CMYK TIFF 需要内嵌有效的印刷 ICC。")
            return None
        if page.samplesperpixel not in (3, 4):
            raise ValueError("TIFF 包含暂不支持的额外通道")
        try:
            data = page.asarray()
            if int(page.planarconfig) == 2:
                data = data.transpose(1, 2, 0)
            data = _orient(data, orient)
        except (ValueError, ImportError, RuntimeError):
            # cv.imdecode honours TIFF orientation. Do not apply the tag twice.
            data = cv.imdecode(np.fromfile(str(path), np.uint8), cv.IMREAD_UNCHANGED)
            if data is None or data.dtype.itemsize * 8 != page.bitspersample:
                raise ValueError("无法在不降低精度的情况下解码这张 TIFF")
            data = cv.cvtColor(data, cv.COLOR_BGRA2RGBA if data.shape[2] == 4 else cv.COLOR_BGR2RGB)
        if data.shape[2] == 4 and page.extrasamples and int(page.extrasamples[0]) == 1:
            data = data.copy()
            for i in range(0, len(data), 512):
                band = data[i : i + 512]
                band[:, :, :3] = np.minimum(
                    maxval(data),
                    np.rint(
                        band[:, :, :3].astype(np.float32) * maxval(data) / np.maximum(1, band[:, :, 3:4])
                    ),
                ).astype(data.dtype)
        if data.shape[2] == 4 and page.extrasamples and int(page.extrasamples[0]) == 0:
            data = data[:, :, :3]
        return _rgba(data, icc, side), (data.shape[1], data.shape[0])


def _heif(path, side):
    doc = pillow_heif.open_heif(path, convert_hdr_to_8bit=False, hdr_to_16bit=True)
    meta = doc.info
    data = np.asarray(doc)
    if data.shape[1] * data.shape[0] > MAX_PIXELS:
        raise ValueError("照片超过 1.3 亿像素")
    if data.ndim == 3 and data.shape[2] in (3, 4):
        data = _flat(data)
        colour = meta.get("icc_profile")
        nclx = meta.get("nclx_profile") or {}
        code = int(nclx.get("color_primaries", 0))
        trc = int(nclx.get("transfer_characteristics", 0))
        note = ""
        if not colour:
            if trc in (16, 18):
                return None
            if code == 12:
                colour = PROFILES["displayp3"]
            if code == 9:
                colour = PROFILES["rec2020"]
            if colour:
                note = "依据 HEIF NCLX 标记"
        if meta.get("exif"):
            try:
                exif = Image.Exif()
                exif.load(meta["exif"])
                data = _orient(data, exif.get(274, 1))
            except (ValueError, OSError):
                pass
        return _source(data, colour, side, note, bits=meta.get("bit_depth")), (data.shape[1], data.shape[0])
    return None


def native(path, side=None):
    """Decode one oriented RGB image without forcing a narrow working gamut."""
    path = Path(path)
    suffix = path.suffix.lower()[1:]
    if suffix not in FORMATS or not path.is_file():
        raise ValueError(f"找不到可读取的照片 · {path.name}")
    if suffix in RAW:
        return _raw_source(path, side)
    if suffix in ("tif", "tiff"):
        direct = _read_tiff(path, side)
        if direct:
            return direct
    note = ""
    if suffix in ("heic", "heif"):
        try:
            direct = _heif(path, side)
        except (ValueError, OSError, RuntimeError, TypeError):
            direct = None
        if direct:
            return direct
        note = "HEIF 兼容解码 · 8 位 SDR"
    with Image.open(path) as src:
        if src.width * src.height > MAX_PIXELS:
            raise ValueError("照片超过 1.3 亿像素")
        tag = src.getexif().get(274, 1)
        size = src.size[::-1] if tag in (5, 6, 7, 8) else src.size
        profile = src.info.get("icc_profile")
        if suffix == "png":
            with path.open("rb") as f:
                high_depth = f.read(25)[24:25] == b"\x10"
            if high_depth:
                data = cv.imdecode(np.fromfile(str(path), np.uint8), cv.IMREAD_UNCHANGED)
                if data is None or data.dtype != np.uint16:
                    raise ValueError("无法解码 16 位 PNG")
                if data.ndim == 3:
                    data = cv.cvtColor(data, cv.COLOR_BGRA2RGBA if data.shape[2] == 4 else cv.COLOR_BGR2RGB)
                return _rgba(_orient(data, tag), profile, side), size
        if side:
            src.draft("RGB", (side, side))
        img = ImageOps.exif_transpose(src)
        if side:
            img.thumbnail((side, side), Image.Resampling.LANCZOS)
        if "A" in img.getbands() or "transparency" in img.info:
            return _rgba(np.asarray(img.convert("RGBA")), profile, None, note), size
        if img.mode == "CMYK" and profile and info(profile)["colorspace"] == "cmyk":
            data = convert(np.array(img), profile, PROPHOTO, np.uint16)
            return _source(data, PROPHOTO, None, "已从 CMYK 转换为 RGB", 8), size
        if img.mode == "CMYK":
            note = "未标记的 CMYK，按兼容模式转换"
        if not profile:
            try:
                cs = img.getexif().get_ifd(34665).get(40961)
                if cs == 2:
                    profile = PROFILES["adobergb"]
                    note = "依据 EXIF 色彩空间"
            except Exception:
                pass
        if not profile and not note:
            note = "未嵌入 ICC · 按 sRGB 处理"
        return _source(np.array(img.convert("RGB")), profile, None, note), size


def load(path, side=None, deep=False):
    """Compatibility interface for inference and thumbnails."""
    src, size = native(path, side)
    if deep and src.data.dtype == np.uint16:
        return convert(src.data, src.profile, SRGB, np.uint16), size
    return src.proxy(), size


def _png16(file, data, profile):
    """Encode 16-bit RGB(A) and embed iCCP and print density before IDAT."""
    bgr = cv.cvtColor(data, cv.COLOR_RGBA2BGRA if data.shape[2] == 4 else cv.COLOR_RGB2BGR)
    ok, raw = cv.imencode(".png", bgr, [cv.IMWRITE_PNG_COMPRESSION, 4])
    if not ok:
        raise ValueError("PNG 编码失败")

    def chunk(k, b):
        return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xFFFFFFFF)

    file.write(raw[:33])
    file.write(chunk(b"iCCP", b"Luma ICC\x00\x00" + zlib.compress(profile)))
    file.write(chunk(b"pHYs", struct.pack(">IIB", 11811, 11811, 1)))
    file.write(raw[33:])


@dataclass
class Output:
    ext: str = "jpg"
    quality: int = 97
    side: int = 0
    transparent: bool = False
    suffix: str = "_精修"
    keep_camera: bool = False
    stamp_text: str = ""
    opacity: int = 65
    location: int = 3
    zoom: int = 1
    enhance: int = 68
    space: str = "srgb"
    intent: int = 1
    bpc: bool = True
    custom_profile: bytes | None = None
    png16: bool = False
    paper: str = ""
    gap: int = 20


def camera_info(path):
    """Retain a small, fixed set of non-location camera tags only."""
    keep = Image.Exif()
    try:
        with Image.open(path) as img:
            src = img.getexif()
            for k in (271, 272, 306):
                if k in src:
                    keep[k] = src[k]
            other = src.get_ifd(34665)
            info = {
                k: v
                for k, v in other.items()
                if k in (33434, 33437, 34855, 36867, 37380, 37385, 37386, 41989, 42035, 42036)
            }
            if info:
                keep[34665] = info
            return keep.tobytes()
    except Exception:
        return b""


def watermark(data, opts):
    if not opts.stamp_text.strip():
        return
    h, w = data.shape[:2]
    side = min(w, h)
    path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "msyh.ttc"
    size = min(max(10, round(side * 0.026)), 140)
    text = opts.stamp_text.strip()[:60]
    font = ImageFont.truetype(str(path), size) if path.is_file() else ImageFont.load_default(size)
    pad = max(2, int(side * 0.024))
    width = min(w - 2 * pad, max(1, round(font.getlength(text)) + 8))
    height = min(h - 2 * pad, round(size * 1.8))
    if width < 1 or height < 1:
        return
    m = Image.new("L", (width, height))
    ImageDraw.Draw(m).text((2, 1), text, fill=255, font=font)
    a = np.asarray(m, np.float32)[:, :, None] / 255 * (opts.opacity * 0.01)
    x = pad if opts.location % 2 == 0 else w - width - pad
    y = pad if opts.location < 2 else h - height - pad
    region = data[y : y + height, x : x + width]
    # A 1-pixel outline improves readability against both light and dark areas.
    dark = cv.dilate(a[:, :, 0], np.ones((3, 3), np.uint8))[..., None]
    region[:] = region * (1 - 0.47 * dark) * (1 - a) + maxval(data) * a + 0.45


def save(data, alpha, path, folder, opts, target=None, profile=SRGB):
    """Never overwrite an existing original, including a concurrent export."""
    ext = opts.ext
    if ext not in ("jpg", "png", "tif", "webp"):
        raise ValueError("不支持的输出格式")
    if alpha is not None and ext not in ("png", "tif"):
        raise ValueError("透明抠图请选择 PNG 或 TIFF")
    cmyk = info(profile)["colorspace"] == "cmyk"
    if cmyk and (ext != "tif" or alpha is not None):
        raise ValueError("印刷 CMYK 输出只支持不透明的 TIFF。")
    if cmyk and opts.stamp_text:
        raise ValueError("CMYK 输出请关闭文字水印，以免改变油墨通道。")
    deep = ext == "tif" or (ext == "png" and opts.png16)
    if not deep:
        data = rgb8(data)
    if target:
        data = cv.resize(
            data, target, interpolation=cv.INTER_AREA if max(target) < max(data.shape[:2]) else cv.INTER_CUBIC
        )
    elif opts.side and max(data.shape[:2]) > opts.side:
        data = fit(data, opts.side)
    if opts.stamp_text:
        watermark(data, opts)
    if deep and data.dtype == np.uint8:
        data = data.astype(np.uint16) * 257
    if alpha is not None:
        if alpha.shape[:2] != data.shape[:2]:
            alpha = cv.resize(alpha, (data.shape[1], data.shape[0]))
        if alpha.dtype == np.uint16 and data.dtype == np.uint8:
            alpha = rgb8(alpha)
        elif alpha.dtype == np.uint8 and data.dtype == np.uint16:
            alpha = alpha.astype(np.uint16) * 257
        data = np.dstack([data, alpha])
    suffix = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", opts.suffix)[:48].strip()
    base = Path(path).stem + suffix
    folder = Path(folder)
    for n in range(100000):
        dest = folder / (base + (f"_{n}" if n else "") + "." + ext)
        try:
            f = dest.open("xb")
        except FileExistsError:
            continue
        try:
            with f:
                if ext == "png" and deep:
                    _png16(f, data, profile)
                elif ext == "tif":
                    tifffile.imwrite(
                        f,
                        data,
                        photometric="separated" if cmyk else "rgb",
                        iccprofile=profile,
                        metadata=None,
                        resolution=(300, 300),
                        resolutionunit="INCH",
                        extrasamples=["unassalpha"] if alpha is not None else None,
                    )
                else:
                    options = {"icc_profile": profile, "dpi": (300, 300)}
                    if opts.keep_camera:
                        options["exif"] = camera_info(path)
                    if ext in ("jpg", "webp"):
                        options.update(quality=opts.quality, subsampling=0)
                    Image.fromarray(data).save(
                        f, format={"jpg": "JPEG", "png": "PNG", "webp": "WEBP"}[ext], **options
                    )
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        return dest
    raise RuntimeError("同名文件过多")


# Paper at 300 dpi, without printer-specific scaling or automatic cropping.
PAPER = {"6 英寸": (1800, 1200), "5 英寸": (1500, 1050), "A4": (3508, 2480)}


def print_layout(target, paper, gap):
    w, h = target
    best = None
    for width, height in (PAPER[paper], PAPER[paper][::-1]):
        cols = (width - 2 * 32 + gap) // (w + gap)
        rows = (height - 2 * 32 + gap) // (h + gap)
        key = cols * rows
        if best is None or key > best[0]:
            best = key, width, height, cols, rows
    return best


def make_sheet(data, target, paper, gap):
    n, width, height, cols, rows = print_layout(target, paper, gap)
    if not n:
        raise ValueError("相纸尺寸太小。")
    w, h = target
    sheet = np.full((height, width, 3), 255, np.uint8)
    image = cv.resize(rgb8(data), target, interpolation=cv.INTER_AREA)
    left = (width - cols * w - (cols - 1) * gap) // 2
    top = (height - rows * h - (rows - 1) * gap) // 2
    trim = min(13, max(3, gap // 2 - 1))
    for row in range(rows):
        for col in range(cols):
            x, y = left + (w + gap) * col, top + (h + gap) * row
            sheet[y : y + h, x : x + w] = image
            for x1, sx in [(x, -1), (x + w - 1, 1)]:
                for y1, sy in [(y, -1), (y + h - 1, 1)]:
                    cv.line(sheet, (x1 + sx * 2, y1), (x1 + sx * trim, y1), (128, 128, 128))
                    cv.line(sheet, (x1, y1 + sy * 2), (x1, y1 + sy * trim), (128, 128, 128))
    return sheet
