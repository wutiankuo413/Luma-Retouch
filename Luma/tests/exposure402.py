"""Local checks for the 4.0.2 exposure tools, using synthetic steps and existing RAW fixtures."""

import tempfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import engine
import light_recovery as dr
from recipe import Recipe, DR_KEYS
from photoio import native, Output, stamp
from workspace import Photo, read_project, store_project
from batch import transfer


def grey(y):
    return np.repeat(y[:, :, None], 3, axis=2)


def check(dest):
    values = np.arange(256, dtype=np.uint8)
    ramp = grey(np.tile(values, (96, 1)))
    read = dr.measure(ramp)
    for mode in ("自动", "高光", "暗部", "关闭"):
        a = ramp.copy()
        dr.recover(a, read.preset(mode))
        v = a[48, :, 0]
        print(mode, v[[0, 10, 26, 66, 128, 196, 230, 245, 255]])
        assert v[0] == 0 and v[-1] == 255 and np.array_equal(a[..., 0], a[..., 2])
        assert np.min(np.diff(v.astype(int))) >= 0
        if mode == "关闭":
            assert np.array_equal(a, ramp)
        if mode == "高光":
            assert np.array_equal(a[:, :128], ramp[:, :128])
        if mode == "暗部":
            assert np.array_equal(a[:, 128:], ramp[:, 128:])
        if mode == "自动":
            assert v[26] > 36 and v[230] < 220
    for shift, flag in ((0, 1), (180, -1)):
        src = grey(np.tile(np.arange(75, dtype=np.uint8) + shift, (84, 1)))
        before = src.mean()
        dr.recover(src, dr.measure(src).preset("自动"))
        print("exposure mean", round(before, 1), round(src.mean(), 1))
        assert flag * (src.mean() - before) > 18
    for value, mode in ((35, "暗部"), (225, "高光")):
        a = np.full((98, 256, 3), value, np.uint8)
        a[44:49] = ramp[:5]
        reading = dr.measure(a)
        params = reading.preset(mode)
        assert reading.mid and not params["drMid"]
        dr.recover(a, params)
        side = slice(128, None) if mode == "暗部" else slice(0, 128)
        assert np.array_equal(a[44:49, side], ramp[:5, side])
    limited = grey(np.full((60, 90), 255, np.uint8))
    limited[:30] = 0
    before = limited.copy()
    dr.recover(limited, read.preset("自动"))
    assert np.array_equal(before, limited)
    warning = dr.warning_pixels(limited)
    assert warning[1, 1, 2] == 255 and warning[42, 1, 0] == 255
    assert not np.array_equal(warning, limited)
    r = Recipe()
    r.params.update(read.preset("自动"))
    copy = transfer(Recipe(), r, {"color"}, None)
    assert all(copy.params[k] == r.params[k] for k in DR_KEYS)
    new = Recipe.restore(r.to_dict())
    assert new.params == r.params and Recipe.restore(r.preset()).params == r.params
    wide = grey(np.tile(np.linspace(0, 65535, 3500, dtype=np.uint16), (97, 1)))
    result, _ = engine._pipeline(wide, engine.Scene(), r)
    print("16-bit ramp distinct values", len(np.unique(result[0, :, 0])))
    assert len(np.unique(result[0, :, 0])) > 3000
    from PIL import Image

    png = dest / "明暗.png"
    Image.fromarray(ramp).save(png)
    proj = store_project(dest / "测试.luma", [Photo(png, recipe=r)])
    assert read_project(proj)[0][0].recipe.params == r.params
    f = engine.Frame(ramp, (256, 96), engine.Scene(), None, source=native(png)[0])
    old, preview = engine.preview(f, r)
    assert np.array_equal(old, ramp)
    _, warn = engine.preview(f, r, "exposureLimits")
    saved = engine.export(png, dest, Output("png"), r, f.scene, stamp(png))
    assert np.array_equal(native(saved)[0].data, preview) and not np.array_equal(warn, preview)
    print("Project, preset, sync, alert and export OK")
    raw = Path("build/v2/fixtures/RAW_CANON_40D_SRAW_V103.CR2")
    if raw.exists():
        saved = engine.export(raw, dest, Output("tif", space="prophoto"), r, engine.Scene(), stamp(raw))
        full = native(saved)[0]
        assert full.bits == 16 and full.data.shape == (1296, 1944, 3)
        print("RAW full image", full.data.shape, full.bits)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
