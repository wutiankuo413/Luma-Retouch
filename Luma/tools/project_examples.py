"""Export editable examples from the bundled AI-generated sample, with portable paths."""

import sys
import json
from pathlib import Path
import shutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import open_frame, close
from accelerator import ASSETS
from workspace import read_project
from recipe import Recipe


def create(root):
    root.mkdir(parents=True, exist_ok=True)
    source = "午后庭院原片.png"
    shutil.copyfile(ASSETS / "courtyard.png", root / source)
    context = open_frame(root / source)

    def save(name, recipe):
        dest = root / (name + ".luma")
        data = {
            "app": "Luma",
            "version": 4,
            "index": 0,
            "photos": [
                dict(original=source, relative=source, profile=profile, label=name, edit=recipe.to_dict())
            ],
        }
        dest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
        docs, i = read_project(dest)
        assert docs[i].recipe.to_dict() == recipe.to_dict() and not docs[i].error
        print("OK", name)

    profile = "智能自然"
    removed = Recipe()
    removed.strokes = [dict(kind="erasePick", points=[[0.2, 0.65]], radius=0.02, power=1.0)]
    removed.repair.update(active=True, direction="左下", shadow=55, autoPick=True)
    save("02 去掉行李箱", removed)
    portrait = context.auto.recipe()
    save("03 眼镜与肤质", portrait)
    matte = Recipe()
    matte.background.update(matte="复杂遮挡")
    matte.backdrop.update(kind="灰蓝", color="#acbfd3")
    matte.params.update(decontaminate=48)
    save("04 发丝与换底", matte)
    lens = Recipe()
    lens.background.update(matte="复杂遮挡", style="青橙电影", strength=68, depth=59, flare=65)
    save("05 景深与光斑", lens)
    mono = Recipe()
    mono.background.update(matte="复杂遮挡", style="人物留彩", strength=100)
    save("06 只让背景变黑白", mono)
    combined = portrait.clone()
    combined.strokes = removed.strokes
    combined.repair = removed.repair
    combined.background.update(
        matte="复杂遮挡", style="奶油柔焦", strength=36, depth=37, flare=53, falloff=20
    )
    save("01 综合成片", combined)
    # Presets intentionally exclude clicks, strokes, custom file paths and coordinates.
    styles = {"庭院柔焦": combined.preset(), "庭院青橙": lens.preset(), "庭院留彩": mono.preset()}
    (root / "三款背景预设.lumastyle").write_text(json.dumps(styles, ensure_ascii=False), encoding="utf8")
    source = "雪山湖畔原片.png"
    shutil.copyfile(ASSETS / "lake.png", root / source)
    context = open_frame(root / source)
    for n, profile in enumerate(("晴空湖蓝", "金色日落", "山野胶片"), 7):
        save(f"{n:02} " + profile, context.auto.recipe(profile))
    r = context.auto.recipe("山野胶片")
    r.gradients = [
        dict(
            kind="linear",
            points=[[0.55, 0.04], [0.55, 0.51]],
            contrast=10,
            exposure=-15,
            warm=9,
            sat=4,
            invert=False,
            feather=85,
        )
    ]
    save("10 渐变压暗天空", r)


if __name__ == "__main__":
    try:
        create(Path("dist/拾光4样片/可编辑项目"))
    finally:
        close()
