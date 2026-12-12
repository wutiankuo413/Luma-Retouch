"""Reversible edit history and explicit, portable .luma project files."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from automatic import PROFILES, similar
from scenery import LOOKS, GENERIC, KNOBS
from effects import BRUSHES
from photoio import FORMATS, stamp
from recipe import BACKGROUNDS, RATIOS, REGIONS, Recipe, DR_KEYS


@dataclass(eq=False)
class Photo:
    path: Path
    recipe: Recipe | None = None
    profile: str = "自动推荐"
    rating: int = 0
    flag: int = 0
    past: list = field(default_factory=list)
    future: list = field(default_factory=list)
    auto: object = None
    version: object = None
    exported: bool = False
    error: str = ""
    label: str = "智能自然"
    thumb: object = None
    modified: bool = False
    duplicate: bool = False
    previewed: bool = False

    def start(self, label):
        snapshot = None if self.recipe is None else self.recipe.clone()
        self.past = self.past[-49:] + [(self.label, snapshot, self.profile)]
        self.label = label
        self.modified = True
        self.exported = False
        self.future.clear()

    def revert(self, redo=False, count=1):
        a, b = (self.future, self.past) if redo else (self.past, self.future)
        for _ in range(min(count, len(a))):
            b.append((self.label, self.recipe, self.profile))
            self.label, self.recipe, self.profile = a.pop()
            if self.recipe is None and self.auto:
                self.recipe = self.auto.recipe(self.profile)
            self.modified = True
            self.exported = False

    def automatic(self, profile):
        self.profile = profile
        if self.auto is None and self.recipe is None:
            return
        previous = self.recipe or Recipe()
        new = self.auto.recipe(profile) if self.auto else Recipe()
        new.frame = previous.frame.copy()
        new.params.update({k: previous.params[k] for k in DR_KEYS})
        new.strokes = list(previous.strokes)
        from copy import deepcopy

        new.gradients = deepcopy(previous.gradients)
        new.warp_guard = previous.warp_guard
        new.keep_alpha = previous.keep_alpha
        new.backdrop = previous.backdrop.copy()
        new.repair = previous.repair.copy()
        new.selection_action = previous.selection_action
        new.background = previous.background.copy()
        new.working, new.delivery, new.intent, new.bpc = (
            previous.working,
            previous.delivery,
            previous.intent,
            previous.bpc,
        )
        self.recipe = new

    def relink(self, path):
        self.path = Path(path)
        self.version = None
        self.auto = None
        self.thumb = None
        self.error = ""
        self.exported = False


def pick_best(photos):
    """Group nearby perceptual duplicates; never delete files or change user flags."""
    groups = []
    for doc in photos:
        doc.duplicate = False
        if doc.auto is None:
            continue
        group = next(
            (g for g in reversed(groups[-80:]) if similar(doc.auto.signature, g[0].auto.signature)), None
        )
        if group is None:
            groups.append([doc])
        else:
            group.append(doc)
    best = []
    for group in groups:
        winner = max(group, key=lambda d: (d.auto.score, d.rating))
        for doc in group:
            doc.duplicate = doc != winner
        if winner.auto.score >= 74 and not winner.auto.warnings:
            best.append(winner)
    return best


def local_path(text):
    if not isinstance(text, str) or not text or "\0" in text or text.replace("\\", "/").startswith("//"):
        raise ValueError("请使用本机文件。")
    return Path(text)


def _location(path, root):
    """Prefer a relative path for a photo next to the project, with absolute fallback."""
    absolute = Path(path).absolute()
    try:
        relative = str(absolute.relative_to(root))
    except ValueError:
        relative = None
    return dict(original=str(absolute), relative=relative)


def store_project(path, photos, index=0):
    path = Path(path).absolute()
    if path.suffix.lower() != ".luma":
        raise ValueError("项目名需要以 .luma 结尾")
    data = {"app": "Luma", "version": 4, "index": index, "photos": []}
    for doc in photos:
        data["photos"].append(
            dict(
                **_location(doc.path, path.parent),
                rating=doc.rating,
                flag=doc.flag,
                profile=doc.profile,
                label=doc.label,
                modified=doc.modified,
                exported=doc.exported,
                edit=doc.recipe.to_dict() if doc.recipe is not None else None,
                source_version=doc.version,
            )
        )
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".luma-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf8") as stream:
            json.dump(data, stream, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return path


def _point(p):
    return len(p) == 2 and all(isinstance(t, (int, float)) and 0 <= t <= 1 for t in p)


def validate(recipe):
    import re

    from icc import OUTPUT, WORK
    from recipe import BACKGROUND_STYLES, FILL_ENGINES, MATTE_MODES, background_defaults
    from removal import SHADOW_DIR

    if recipe.working not in WORK or recipe.delivery not in OUTPUT or recipe.intent not in range(4):
        raise ValueError("不支持的色彩配置")
    b = recipe.background
    if (
        b.get("style") not in BACKGROUND_STYLES
        or b["matte"] not in MATTE_MODES
        or b["isolate"] not in ("全图", "人像", "调色选区")
        or not re.fullmatch("#[A-Fa-f0-9]{6}", b["tone"])
    ):
        raise ValueError("背景调色参数无效")
    if b["focus"] is not None and not _point(b["focus"]):
        raise ValueError("对焦点不在画面内")
    for key, d in background_defaults().items():
        if type(d) is int and not -100 <= b[key] <= 100:
            raise ValueError("背景参数超出范围")
    for key in ("depth", "strength", "refineWidth", "flare", "transition", "grade"):
        if b[key] < 0:
            raise ValueError("背景参数不可为负数")
    r = recipe.repair
    if (
        r.get("method") not in FILL_ENGINES
        or r["passes"] not in (1, 2)
        or r["variation"] not in range(4)
        or r["direction"] not in SHADOW_DIR
        or any(not 0 <= r[k] <= 100 for k in ("padding", "shadow", "feather", "texture"))
    ):
        raise ValueError("修补参数无效")
    if any(
        k not in KNOBS or not isinstance(v, (float, int)) or not -100 <= v <= 100
        for k, v in recipe.landscape.items()
    ):
        raise ValueError("风景参数无效")
    if len(recipe.gradients) > 24:
        raise ValueError("渐变数量过多")
    for data in recipe.gradients:
        if (
            data["kind"] not in ("linear", "radial")
            or len(data["points"]) != 2
            or not all(_point(p) for p in data["points"])
            or not isinstance(data["invert"], bool)
            or not 0 <= data["feather"] <= 100
            or any(not -100 <= data[k] <= 100 for k in ("warm", "exposure", "contrast", "sat"))
        ):
            raise ValueError("渐变数据无效")
    f = recipe.frame
    if f["ratio"] not in RATIOS or not isinstance(f["quarter"], int) or not -45 <= f["angle"] <= 45:
        raise ValueError("项目裁剪记录无效。")
    if f["box"] and (len(f["box"]) != 4 or not _point(f["box"][:2]) or not _point(f["box"][2:])):
        raise ValueError("裁剪框坐标错误。")
    if not _point([f["x"], f["y"]]) or not 0.01 <= f["scale"] <= 1:
        raise ValueError("项目画幅范围无效。")
    bg = recipe.backdrop
    if bg["kind"] not in BACKGROUNDS or not _point([bg["x"], bg["y"]]) or not 1 <= bg["scale"] <= 5:
        raise ValueError("背景记录无效。")
    if recipe.lut_file:
        if local_path(recipe.lut_file).suffix.lower() != ".cube":
            raise ValueError("无效的 LUT 名称。")
    if bg["sky"] not in ("保留原天空", "夏日晴空", "暖调暮霞", "蓝调时刻", "自选天空"):
        raise ValueError("天空参数无效。")
    if bg["skyFile"] and local_path(bg["skyFile"]).suffix.lower()[1:] not in FORMATS:
        raise ValueError("无效的天空文件。")
    if bg["file"] and local_path(bg["file"]).suffix.lower()[1:] not in FORMATS:
        raise ValueError("无效的背景文件。")
    if any(k not in REGIONS for k in [recipe.match_source, recipe.match_target]):
        raise ValueError("参考色彩区域无效。")
    if recipe.selection_action not in ("抠出选区", "局部调色", "智能消除"):
        raise ValueError("选区操作无效。")
    if len(recipe.strokes) > 15000:
        raise ValueError("画笔记录过多。")
    for mark in recipe.strokes:
        if (
            mark.get("kind") not in BRUSHES
            or not 0.000001 < mark.get("radius", 0) <= 0.50
            or not 0 <= mark.get("power", 1) <= 1
            or not mark["points"]
            or len(mark["points"]) > 4000
            or not all(_point(p) for p in mark["points"])
            or not _point(mark.get("source", [0, 0]))
        ):
            raise ValueError("画笔记录无效。")
    return recipe


def read_project(path):
    p = Path(path).absolute()
    if p.stat().st_size > 100_000_000:
        raise ValueError("项目文件过大。")
    data = json.loads(p.read_text(encoding="utf-8-sig"))
    if data.get("app") != "Luma" or data.get("version") not in (2, 3, 4) or not data.get("photos"):
        raise ValueError("请选择拾光 2、3 或 4 的项目文件。")
    photos = []
    for item in data["photos"]:
        source = local_path(item["original"])
        if item.get("relative"):
            relative = local_path(item["relative"])
            alt = p.parent / relative
            if not relative.is_absolute() and ".." not in relative.parts and alt.is_file():
                source = alt
        if source.suffix.lower()[1:] not in FORMATS:
            raise ValueError("项目包含不支持的文件。")
        profile = item.get("profile")
        if profile not in (*PROFILES, *LOOKS, *GENERIC, "自动推荐"):
            profile = PROFILES[0]
        photo = Photo(
            source,
            profile=profile,
            rating=max(0, min(5, int(item.get("rating", 0)))),
            flag=max(-1, min(1, int(item.get("flag", 0)))),
            label=str(item.get("label", profile))[:80],
            modified=bool(
                item.get(
                    "modified", bool(item.get("edit")) and item.get("label") not in (None, "原片", profile)
                )
            ),
            exported=bool(item.get("exported", False)),
        )
        if item.get("edit") is not None:
            photo.recipe = validate(Recipe.restore(item["edit"]))
        if item.get("source_version"):
            photo.version = tuple(item["source_version"])
        if not source.is_file():
            photo.error = "找不到原片"
        elif photo.version and photo.version != stamp(source):
            photo.error = "原片已变化"
        photos.append(photo)
    return photos, max(0, min(int(data.get("index", 0)), len(photos) - 1))
