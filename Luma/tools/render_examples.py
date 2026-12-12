"""Render all proof photos in the built-in gallery with the production engine."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from accelerator import ASSETS, runtime
from engine import close, open_frame, preview
from PIL import Image
from recipe import Recipe

destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("build/v4/proofs")
destination.mkdir(parents=True, exist_ok=True)


def save(img, name):
    Image.fromarray(img).save(destination / (name + ".jpg"), quality=96, subsampling=0)


def run():
    f = open_frame(ASSETS / "lake.png")
    save(f.base, "lake")
    for name, style in (("blue", "晴空湖蓝"), ("sunset", "金色日落"), ("forest", "山野胶片")):
        _, land = preview(f, f.auto.recipe(style))
        save(land, name)
    print("land", f.auto.category, f.auto.scores, flush=True)
    f = open_frame(ASSETS / "courtyard.png")
    save(f.base, "original")

    def render(r, name):
        t = time.perf_counter()
        _, im = preview(f, r)
        print(name, round(time.perf_counter() - t, 2), "s", f.scene.notes, flush=True)
        if f.scene.notes:
            raise RuntimeError(f.scene.notes)
        save(im, name)
        return im

    render(f.auto.recipe(), "skin")
    r = Recipe()
    r.strokes = [dict(kind="erasePick", points=[[0.2, 0.65]], radius=0.02, power=1.0)]
    r.repair.update(active=True, direction="左下", shadow=55, autoPick=True)
    filled = render(r, "removed")
    assert np.array_equal(f.base[:, 710:], filled[:, 710:])
    q = Recipe()
    q.background.update(matte="复杂遮挡", style="人物留彩", strength=100)
    mono = render(q, "mono")
    assert np.array_equal(f.base[220:500, 890:1170], mono[220:500, 890:1170])
    q.background.update(style="青橙电影", strength=68, depth=59, flare=65)
    render(q, "lens")
    q.background.update(style="原色", depth=0)
    q.backdrop.update(kind="灰蓝", color="#acbfd3")
    q.params.update(decontaminate=48)
    render(q, "matte")
    x = f.auto.recipe()
    x.strokes = r.strokes
    x.repair = r.repair
    x.background.update(matte="复杂遮挡", style="奶油柔焦", strength=36, depth=37, flare=53, falloff=20)
    after = render(x, "complete")
    save(np.hstack([f.base, after]), "comparison")
    print(runtime.providers, flush=True)


try:
    run()
finally:
    close()
