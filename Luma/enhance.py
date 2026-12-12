"""Compact local scene-adaptive colour and tiled photographic super-resolution."""

from functools import lru_cache

import cv2 as cv
import numpy as np
from accelerator import MODELS, runtime
from colors import apply_table
from pixels import cast, fit, maxval, rgb8


@lru_cache(maxsize=1)
def _basis():
    return np.load(MODELS / "looks.npy", allow_pickle=False)


def predict_table(im):
    small = cv.resize(rgb8(fit(im, 900)), (256, 256), interpolation=cv.INTER_LINEAR)
    x = small.transpose(2, 0, 1)[None].astype(np.float32) / 255
    weights = runtime.run("look", x).reshape(3)
    table = np.einsum("i,izyxc->zyxc", weights, _basis())
    return table


def apply_look(im, table, strength):
    apply_table(im, table, 0.0, 1.0, strength)


def upscale(im, scale=2, strength=0.70, cancelled=None):
    """Export at 2x or 4x. Discard overlapping context so tile boundaries are invisible."""
    if scale not in (2, 4):
        return im
    h, w = im.shape[:2]
    if h * w * scale * scale > 70_000_000:
        raise ValueError("放大后超过 7000 万像素。请降低放大倍数或先裁剪。")
    tile = 192
    pad = 34
    body = tile - pad * 2
    cap = maxval(im)
    output = np.empty((h * scale, w * scale, 3), im.dtype)
    for y in range(0, h, body):
        for x in range(0, w, body):
            if cancelled and cancelled():
                raise InterruptedError("已暂停 AI 放大，未写入本张")
            y0 = max(0, y - pad)
            x0 = max(0, x - pad)
            chunk = im[y0 : y - pad + tile, x0 : x - pad + tile]
            py = pad - y + y0
            px = pad - x + x0
            full = cv.copyMakeBorder(
                chunk, py, tile - py - len(chunk), px, tile - px - chunk.shape[1], cv.BORDER_REFLECT_101
            )
            tensor = full.astype(np.float32).transpose(2, 0, 1)[None] / cap
            estimate = runtime.run("upscale", tensor)[0].transpose(1, 2, 0)
            if scale != 4:
                estimate = cv.resize(estimate, (tile * scale, tile * scale), interpolation=cv.INTER_AREA)
            bh = min(body, h - y) * scale
            bw = min(body, w - x) * scale
            k = pad * scale
            sr = estimate[k : k + bh, k : k + bw] * cap
            if strength < 1.0:
                base = cv.resize(full, (tile * scale, tile * scale), interpolation=cv.INTER_CUBIC)[
                    k : k + bh, k : k + bw
                ]
                sr = base + strength * (sr - base)
            output[y * scale : y * scale + bh, x * scale : x * scale + bw] = cast(sr, im)
    return output
