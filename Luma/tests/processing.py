"""Exercise the internal editing API, operated on bundled sample & synthetic data only."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2 as cv
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import engine as e
import tifffile
from colors import apply_cube, grade, reference
from effects import BRUSHES
from geometry import Framing, auto_id
from photoio import Output, load, save
from recipe import DEFAULT, ID_SIZES, STYLES, Recipe


def test_io(tmp):
    rng = np.random.default_rng(44)
    data = rng.integers(0, 65536, (183, 257, 3), np.uint16)
    path = save(data, None, Path("底片.tif"), tmp, Output("tif"))
    src, size = load(path, deep=True)
    assert np.array_equal(src, data)
    scene = e.Scene()
    baseline = Recipe()
    assert np.array_equal(e._pipeline(src, scene, baseline)[0], src)
    cp = e.export(path, tmp, Output("tif"), baseline, scene)
    saved = tifffile.imread(cp)
    assert saved.dtype == np.uint16 and np.array_equal(saved, src)
    for ext in ("png", "jpg", "webp"):
        dest = save(src, None, path, tmp, Output(ext, side=180, stamp_text="测试"))
        with Image.open(dest) as im:
            assert im.size[0] == 180 and im.mode == "RGB" and im.info.get("icc_profile")
    mask = np.uint8(np.arange(257 * 183).reshape(183, 257) % 256)
    dest = save(src, mask, path, tmp, Output("tif"))
    assert tifffile.imread(dest).shape[2] == 4
    path_cube = tmp / "identity.cube"
    path_cube.write_text(
        "LUT_3D_SIZE 2\n" + "\n".join(f"{r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1))
    )
    cp = src.copy()
    apply_cube(cp, path_cube, 1.0)
    assert np.array_equal(src, cp), "Identity LUT changed 16-bit samples"
    for p in (0, 1, 2, 3):
        geo = Framing(
            src.shape,
            Recipe().frame
            | dict(quarter=p, flip=bool(p % 2), angle=8, ratio="3:4", x=0.39, y=0.6, scale=0.7),
        )
        for pos in [(0.12, 0.15), (0.52, 0.58), (0.72, 0.98)]:
            assert np.allclose(pos, geo.project(*geo.point(*pos)), atol=1e-5)
    for key, v in DEFAULT.items():
        if key not in e.COLOUR_KEYS:
            continue
        a = src.copy()
        grade(a, DEFAULT | {key: 62})
        e.detail(a, DEFAULT | {key: 62})
        assert np.any(a != src), key
    print("16-bit, mask, orientation and global colour controls OK", flush=True)


def test_photo(tmp):
    file = e.ASSETS / "portrait.png"
    frame = e.open_frame(file)
    assert len(frame.scene.faces) == 1, frame.scene.notes
    rec = frame.auto.recipe()
    old, out = e.preview(frame, rec)
    assert not frame.scene.notes, frame.scene.notes
    assert old.shape == out.shape
    assert np.mean(cv.absdiff(old, out)) > 1
    for name, style in STYLES.items():
        x = Recipe()
        x.params.update(style)
        _, result = e.preview(frame, x)
        print(name, round(result.mean(), 2), flush=True)
    rec.frame = auto_id(rec.frame, frame.scene, frame.base.shape, "一寸")
    rec.backdrop.update(kind="蓝底", color="#438edb")
    o = e.export(file, tmp, Output(paper="6 英寸"), rec, frame.scene)
    sheet = next(tmp.glob("*_排版.jpg"))
    assert sorted(Image.open(sheet).size) == [1200, 1800]
    assert Image.open(o).size == ID_SIZES["一寸"]
    rec.frame = Recipe().frame
    rec.backdrop.update(kind="透明抠图")
    dest = e.export(file, tmp, Output("png"), rec, frame.scene)
    alpha = np.asarray(Image.open(dest))[:, :, 3]
    assert alpha.min() < 10 and alpha.max() > 230
    rec.backdrop = Recipe().backdrop
    rec.reference = reference(frame.base, frame.scene)
    rec.params.update(match=50)
    rec.match_source, rec.match_target = "hair", "clothes"
    rec.local["back"] = {"exposure": -12, "h_g": 10, "clarity": -31}
    rec.curves = {"rgb": [(0, 0), (130, 141), (255, 255)]}
    rec.strokes = [
        dict(kind=k, points=[(0.44, 0.42), (0.46, 0.44)], radius=0.02, power=0.8, source=[0.64, 0.54])
        for k in BRUSHES
    ]
    rec.params.update(
        slim=40,
        bigger=35,
        eyeTilt=10,
        smile=30,
        waist=25,
        headSize=10,
        backBlur=34,
        clean=15,
        bgLight=10,
        bgSat=20,
        rim=15,
        fill=30,
    )
    rec.persons = {"0": {"eyes": 35}}
    rec.frame.update(quarter=1, flip=True, angle=7)
    _, processed = e.preview(frame, rec)
    assert processed.shape[1] > processed.shape[0]
    assert np.isfinite(processed).all()
    dest = e.export(file, tmp, Output("tif"), rec, frame.scene)
    assert tifffile.imread(dest).shape == processed.shape
    assert rec.to_dict() == Recipe.restore(rec.to_dict()).to_dict()
    print("portrait, ID, transparency, brush, local effects, re-edit OK", e.runtime.status(), flush=True)


if __name__ == "__main__":
    with TemporaryDirectory() as d:
        try:
            test_io(Path(d))
            test_photo(Path(d))
        finally:
            e.close()
