"""Small deterministic processing regressions for the fixes shipped in v4."""

import sys
from pathlib import Path
import tempfile
from unittest.mock import patch
import numpy as np
import cv2 as cv
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recipe import Recipe
import engine
from effects import hand_repair
from vision import Scene
from photoio import Output, native, stamp
from workspace import Photo, read_project, store_project
from batch import Batch
from prism_styles import translate
from scenery import gradient_mask
from commands import execute


def check(root):
    y, x = np.mgrid[:155, :231]
    data = np.uint8(np.stack((x, y, x + y, x * 0.98), axis=-1))
    src = root / "初始透明.png"
    Image.fromarray(data).save(src)
    doc = Photo(src, recipe=Recipe())
    doc.modified = True
    doc.exported = True
    model = Scene()
    path = store_project(root / "项目.luma", [doc])
    read = read_project(path)[0][0]
    assert read.modified and read.exported
    assert Batch.scopes(type("Empty", (), {"in_grid": True, "selected": lambda self: []})(), "导出") == {}
    recovered = engine.export(src, root, Output("png"), Recipe(), model)
    assert np.array_equal(data, np.asarray(Image.open(recovered)))
    deep = data.astype(np.uint16) * 257
    deep[:, :, 3] += x.astype(np.uint16) % 33
    original = root / "16.png"
    cv.imencode(".png", cv.cvtColor(deep, cv.COLOR_RGBA2BGRA))[1].tofile(str(original))
    for opts in (Output("png", png16=True), Output("tif")):
        target = engine.export(original, root, opts, Recipe(), model)
        back = native(target)[0]
        assert back.bits == 16 and np.array_equal(back.alpha, deep[:, :, 3])
        assert np.array_equal(back.data, deep[:, :, :3])
    print("8 & 16-bit RGBA PNG/TIFF exact, project flags & empty grid OK")
    r = Recipe()
    r.background.update(isolate="全图", matte="快速")
    r.repair.update(protect=True)
    s = Scene(parts={"subject": np.uint8(x < 95) * 255})
    rgb = data[:, :, :3].copy()
    assert engine._protected(s, rgb, r)[60, 35] > 0.9
    assert engine._matte(s, rgb, r, cutout=True)[60, 35] > 0.9
    assert not engine._matte(s, rgb, r).any()
    r.background.update(isolate="人像")
    engine._matte(s, rgb[:65], r)
    assert engine._matte(s, rgb, r).shape == rgb.shape[:2]
    with patch("matting.full_detail", side_effect=lambda a, *_: a) as confirm:
        r.backdrop.update(kind="透明抠图")
        engine.full_proof(src, r, s, stamp(src))
        assert confirm.called
    test = Scene(notes=["人脸识别失败 · 单元测试"])
    r = Recipe()
    r.params["smooth"] = 25
    try:
        engine.export(src, root, Output("png"), r, test)
    except RuntimeError:
        pass
    else:
        raise AssertionError("detection error must not be silently exported")
    report = engine.export(src, root, Output("png"), r, model, report=True)
    assert report.notes
    r = Recipe()
    r.repair.update(method="纹理延展", texture=0, feather=6)
    pic = np.full((202, 404, 3), 192, np.uint8)
    strokes = []
    for factor, pos in ((0.05, 0.25), (0.90, 0.75)):
        cv.circle(pic, (round(404 * pos), 101), 13, (0, 0, 0), -1)
        strokes.append(dict(kind="remove", power=factor, points=[[pos, 0.5]], radius=0.056))
    hand_repair(pic, strokes, Scene(), r)
    print("repair strengths", pic[101, 101, 0], pic[101, 303, 0])
    assert 0 < pic[101, 101, 0] < 25 and pic[101, 303, 0] > 130
    parsed, done, miss = execute("只把背景变成黑白，背景暗角 25，天空层次 48", None, r)
    assert (
        not miss
        and parsed.params["sat"] == 0
        and parsed.background["style"] == "人物留彩"
        and parsed.background["falloff"] == 25
    )
    assert parsed.landscape["terrain_sky"] == 48
    assert (
        translate({"style": {"film": "日落", "amount": 50, "curves": {"all": [[0, 5], [255, 220]]}}})[
            "curves"
        ]["rgb"][0][1]
        == 5
    )
    a = dict(points=[[0.5, 0.5], [0.8, 0.5]], kind="radial", invert=False, feather=80)
    mask = gradient_mask(rgb.shape, a)
    assert mask[77, 115] > 0.99 and mask[77, 212] < 0.01
    print(
        "protected people, independent foreground, full proof, cache, failed models, removal and commands OK"
    )


with tempfile.TemporaryDirectory() as folder:
    check(Path(folder))
