"""A guided starting point, image-specific style previews, presets and edit history."""

import json
from functools import partial
from pathlib import Path

from automatic import PROFILES
from prism_styles import FILMS, translate
from theme import image
from commands import SAMPLES, execute
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QGridLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from recipe import DEFAULT, STYLES, Recipe
from theme import (
    ACC,
    Choice,
    Row,
    box,
    button,
    clear,
    icon,
    label,
    line,
    menu,
    option_label,
    scroll,
    tile,
)
from workspace import validate


class Sidebar(QWidget):
    def __init__(self, studio):
        super().__init__()
        self.ui = studio
        self.setObjectName("pane")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setFixedWidth(247)
        m = QVBoxLayout(self)
        m.setContentsMargins(0, 0, 0, 0)
        m.setSpacing(0)
        card, root = box(True, "pane", (13, 14, 13, 8))
        smart, g = box(True, "smart", (12, 11, 12, 9), 7)
        title, t = box(False, "", (0, 0, 0, 0), 5)
        spark = label("")
        spark.setPixmap(icon("sparkles", ACC, 17).pixmap(17, 17))
        t.addWidget(spark)
        t.addWidget(label("智能精修", "heading"))
        t.addStretch()
        self.scene = label("分析中", "accent")
        t.addWidget(self.scene)
        g.addWidget(title)
        self.observation = label("正在读取照片…", "explain")
        self.observation.setWordWrap(True)
        g.addWidget(self.observation)
        row, l = box(False, "", (0, 0, 0, 0), 4)
        self.profile = Choice(PROFILES, lambda i: studio.auto_one())
        self.profile.setObjectName("quiet")
        self.profile.setToolTip("切换风格时，将按当前照片重新生成自动参数。")
        l.addWidget(self.profile, 1)
        self.enhance_btn = button(
            "智修",
            "wand-sparkles",
            "在现有调色上单独精修皮肤、眼周与光影。重复点按可查看脸部对比。",
            "note",
            studio.smart_face,
        )
        l.addWidget(self.enhance_btn)
        g.addWidget(row)
        self.intensity = Row(
            "强度", 0, 125, 100, width=29, tip="影响人像、妆容和调色，保留构图、塑形、画笔和换背景。"
        )
        self.intensity.changed.connect(
            lambda v: studio.edit("精修强度", lambda r: setattr(r, "intensity", v), continuous="intensity")
        )
        g.addWidget(self.intensity)
        self.fix_exposure = button(
            " 一键光比修复",
            "sun",
            "根据照片平衡高光与暗部，按 Ctrl + Z 撤销",
            "note",
            lambda: studio.inspector.recover_light("自动"),
        )
        g.addWidget(self.fix_exposure)
        self.proof_face = button(
            " 脸部对比", "scan-face", "同样的全局调色，放大检查人脸的局部变化", "secondary", studio.face_proof
        )
        g.addWidget(self.proof_face)
        self.proof_face.hide()
        root.addWidget(smart)
        m.addWidget(card)
        tabs, t = box(False, "", (13, 3, 13, 10), 3)
        self.buttons = QButtonGroup(self)
        for i, n in [(3, "推荐"), (0, "风格"), (1, "我的"), (2, "历史")]:
            b = button(n, style="flat")
            b.setCheckable(True)
            b.setStyleSheet("padding: 5px 3px")
            t.addWidget(b, 1)
            self.buttons.addButton(b, i)
        self.buttons.button(0).setChecked(True)
        t.addWidget(button("", "bookmark-plus", "保存为我的预设   Ctrl + Shift + S", on=self.store))
        m.addWidget(tabs)
        self.stack = QStackedWidget()
        self.buttons.idClicked.connect(self.switch)
        page, w = box(True, "", (11, 1, 11, 11), 6)
        grid = QGridLayout()
        grid.setHorizontalSpacing(7)
        grid.setVerticalSpacing(11)
        self.presets = {}
        for i, key in enumerate(STYLES):
            card, c = box(True, "", (0, 0, 0, 0), 3)
            b = button(tip=key, style="tile", on=partial(self.use, key))
            b.setCheckable(True)
            b.setAccessibleName(key)
            b.setFixedSize(101, 89)
            self.presets[key] = b
            c.addWidget(b, 0, Qt.AlignHCenter)
            caption = label(key, "caption")
            caption.setAlignment(Qt.AlignCenter)
            c.addWidget(caption)
            grid.addWidget(card, i // 2, i % 2)
        w.addLayout(grid)
        w.addWidget(line())
        w.addWidget(label("棱光 · 经典色调", "heading"))
        self.films = Choice(FILMS, lambda _: self.apply_film())
        w.addWidget(self.films)
        w.addWidget(button("应用棱光色调", style="secondary", on=self.apply_film))
        w.addWidget(option_label("这里是参数转换版。原始滤镜可在上方「棱光精修」中使用。"))
        w.addStretch()
        self.stack.addWidget(scroll(page))
        page, self.mine = box(True, "", (14, 6, 14, 14), 5)
        self.stack.addWidget(scroll(page))
        page, self.logs = box(True, "", (14, 6, 14, 14), 4)
        self.stack.addWidget(scroll(page))
        page, self.guided = box(True, "", (12, 0, 12, 9), 7)
        self.stack.addWidget(scroll(page))
        self.picks = {}
        self.switch(3)
        m.addWidget(self.stack, 1)
        m.addWidget(line())
        bottom, f = box(True, "", (12, 8, 12, 11), 5)
        row, r = box(False, "", (0, 0, 0, 0), 2)
        r.addWidget(label("本地指令", "caption"))
        r.addStretch()
        r.addWidget(button("常用指令", "chevron-down", style="hint", on=self.examples))
        f.addWidget(row)
        row, r = box(False, "", (0, 0, 0, 0), 4)
        self.query = QLineEdit()
        self.query.setPlaceholderText("试试「背景虚化 35」")
        self.query.setMaxLength(150)
        self.query.returnPressed.connect(self.run_command)
        r.addWidget(self.query, 1)
        r.addWidget(button("", "send-horizontal", "应用指令", on=self.run_command))
        f.addWidget(row)
        m.addWidget(bottom)
        try:
            saved = studio.settings.value("looks2", "")
            if saved:
                self.personal = json.loads(saved)
            else:
                old = json.loads(studio.settings.value("looks", "{}"))
                self.personal = {k: dict(params=data[0], reference=data[1]) for k, data in old.items()}
        except (ValueError, TypeError, IndexError):
            self.personal = {}
        self.fill_personal()

    def apply_film(self):
        name = self.films.currentText()
        values = translate({"style": {"film": name}})
        self.ui.edit(
            "棱光 · " + name,
            lambda r: r.params.update({k: v for k, v in values["params"].items() if v != DEFAULT[k]}),
        )

    def import_prism(self, entries):
        if not isinstance(entries, list) or len(entries) > 5000:
            raise ValueError("配方数量无效")
        batch = {}
        for entry in entries:
            base = "棱光·" + str(entry.get("title", "配方")).strip()[:12]
            name = base
            n = 1
            while name in self.personal or name in batch or name in STYLES:
                n += 1
                name = base + str(n)
            batch[name] = translate(entry)
        self.personal.update(batch)
        self.persist()
        return len(batch)

    def reset_photo(self):
        self.query.clear()
        self.scene.setText("")
        self.observation.setText("")
        self.profile.clear()
        self.picks.clear()
        clear(self.guided)
        clear(self.logs)
        for b in self.presets.values():
            b.setIcon(QIcon())
            b.setChecked(False)
        self.switch(3)

    def set_scene(self, frame):
        auto = frame.auto
        self.profile.clear()
        self.profile.addItems(auto.choices)
        self.picks = {}
        g = self.guided
        clear(g)
        g.addWidget(label("建议试试  ·  " + auto.best, "heading"))
        grid = QGridLayout()
        grid.setSpacing(6)
        for idx, name in enumerate(auto.choices):
            card, c = box(True, "", (0, 0, 0, 0), 2)
            b = button(
                tip="应用" + name + " · 缩略图预览色调，细节以主图为准",
                style="tile",
                on=partial(self.choose, name),
            )
            b.setCheckable(True)
            b.setAccessibleName(name)
            b.setFixedSize(101, 82)
            self.picks[name] = b
            tile(b, image(auto.proofs[name]), 101, 82)
            c.addWidget(b, 0, Qt.AlignHCenter)
            caption = label(
                name + "  " + str(auto.scores[name]), "accent" if name == auto.best else "caption"
            )
            caption.setAlignment(Qt.AlignCenter)
            c.addWidget(caption)
            grid.addWidget(card, idx // 2, idx % 2)
        g.addLayout(grid)
        g.addWidget(option_label("分数参考明暗、色彩与细节损失。点小图看完整效果，按住空格比较原片。"))
        g.addWidget(button(" 记住这种风格", "star", "同类照片下次优先推荐此方案", "secondary", self.remember))
        g.addWidget(button("清除风格偏好", style="flat", on=self.forget))
        if self.ui.doc.path in self.ui.demos:
            other = next(p for p in self.ui.demos if p != self.ui.doc.path)
            title = "切换到" + ("人像样片" if not frame.scene.faces else "风景样片")
            g.addWidget(button(title, "images", style="note", on=lambda: self.ui.demo(other)))
        g.addStretch()
        self.query.setPlaceholderText("试试「天空层次 45」" if auto.terrain else "试试「背景虚化 35」")

    def choose(self, name):
        if not self.ui.frame:
            return
        if self.profile.findText(name) < 0:
            self.profile.addItem(name)
        self.profile.setCurrentText(name)
        self.ui.auto_one()

    def remember(self):
        auto = self.ui.frame.auto
        name = self.ui.doc.profile
        if name not in auto.choices or self.ui.doc.label in ("原片", "棱光成片"):
            return self.ui.toast("请先点一张推荐小图")
        self.ui.taste.prefer(auto, name)
        self.set_scene(self.ui.frame)
        self.refresh(False)
        self.ui.toast("已记住 " + auto.category + " · " + name + "，仅保存在本机")

    def forget(self):
        if (
            QMessageBox.question(self, "清除偏好", "清除本机所有类型的推荐偏好？已编辑的照片不会改变。")
            != QMessageBox.Yes
        ):
            return
        self.ui.taste.entries.clear()
        self.ui.taste.commit(self.ui.frame.auto)
        self.set_scene(self.ui.frame)
        self.refresh(False)
        self.ui.toast("已清除推荐偏好")

    def switch(self, i):
        self.stack.setCurrentIndex(i)
        self.buttons.button(i).setChecked(True)
        if i == 2:
            self.history()

    def fill_styles(self, result):
        for name, img in result.items():
            if name.startswith("suggest/") and name[8:] in self.picks:
                tile(self.picks[name[8:]], img, 101, 82)
            elif name in self.presets:
                tile(self.presets[name], img, 101, 89)
            elif name in self.ui.inspector.scenes:
                tile(self.ui.inspector.scenes[name], img, 73, 55)

    def use(self, name):
        if not self.ui.frame:
            return
        data = {"params": STYLES[name]} if name in STYLES else self.personal[name]
        self.ui.set_mask(None, False)
        self.ui.edit(name, lambda r: r.apply(data))

    def refresh(self, history=True):
        doc = self.ui.doc
        if not self.ui.frame or not doc or not doc.recipe:
            return
        self.proof_face.setVisible(bool(self.ui.frame.scene.faces))
        self.enhance_btn.setToolTip(
            "只修人像，保留全局色彩和脸型。重复点按可查看脸部对比。"
            if self.ui.frame.scene.faces
            else "按当前方案重新智修"
        )
        self.scene.setText(doc.auto.scene)
        self.observation.setText(doc.auto.summary)
        self.observation.setToolTip("自动分析建议 · " + doc.auto.summary)
        if self.profile.findText(doc.profile) < 0:
            self.profile.addItem(doc.profile)
        self.profile.setCurrentText(doc.profile)
        for name, b in self.picks.items():
            b.setChecked(name == doc.profile and doc.label not in ("原片", "棱光成片"))
        self.intensity.set(doc.recipe.intensity)
        for k, b in self.presets.items():
            b.setChecked(doc.recipe.params == DEFAULT | STYLES[k])
        if history and self.stack.currentIndex() == 2:
            self.history()

    def history(self):
        clear(self.logs)
        d = self.ui.doc
        if not d:
            return
        self.logs.addWidget(label("当前编辑", "muted"))
        self.logs.addWidget(button("  " + d.label, "check", style="selected"))
        for n, (text, rec, profile) in enumerate(reversed(d.past), 1):
            self.logs.addWidget(
                button(text, "history", "回到这一步", "left", partial(self.ui.history, False, n))
            )
        if not d.past:
            self.logs.addWidget(option_label("调整滑杆、应用预设或点修后，可在这里回到之前的步骤。"))
        self.logs.addStretch()

    def store(self):
        if self.ui.frame is None:
            return
        name, ok = QInputDialog.getText(self, "保存个人预设", "输入预设名称（最多 12 个字）")
        name = name.strip()
        if not ok or not name:
            return
        if len(name) > 12 or name in STYLES or name in self.personal:
            return self.ui.warn("名称太长或已经存在，请换一个名称。")
        self.personal[name] = self.ui.doc.recipe.preset()
        self.persist()
        self.switch(1)

    def persist(self):
        self.ui.settings.setValue("looks2", json.dumps(self.personal, ensure_ascii=False))
        self.fill_personal()

    def delete(self, name):
        if QMessageBox.question(self, "删除预设", f"删除「{name}」？") == QMessageBox.Yes:
            del self.personal[name]
            self.persist()

    def fill_personal(self):
        l = self.mine
        clear(l)
        l.addWidget(button(" 保存当前参数", "bookmark-plus", style="secondary", on=self.store))
        row, b = box(False, "", (0, 3, 0, 4), 6)
        b.addWidget(button("导入预设", style="slim", on=self.read_presets), 1)
        b.addWidget(button("导出预设", style="slim", on=self.write_presets), 1)
        l.addWidget(row)
        if not self.personal:
            l.addWidget(option_label("保存后可在其他照片中复用人像参数、追色、曲线、LUT 路径和分区调色。"))
        for name in self.personal:
            row, r = box()
            b = button(name, tip=name, style="left", on=partial(self.use, name))
            b.setMaximumWidth(170)
            r.addWidget(b, 1)
            r.addWidget(button("", "trash-2", "删除预设", on=partial(self.delete, name)))
            l.addWidget(row)
        l.addStretch()

    def write_presets(self):
        if not self.personal:
            return self.ui.toast("先保存一个个人预设")
        name, _ = QFileDialog.getSaveFileName(
            self, "导出我的预设", "拾光预设.lumastyle", "拾光预设 (*.lumastyle)"
        )
        if not name:
            return
        if Path(name).suffix.lower() != ".lumastyle":
            return self.ui.warn("请使用 .lumastyle 扩展名。")
        try:
            Path(name).write_text(json.dumps(self.personal, ensure_ascii=False), encoding="utf8")
        except OSError as ex:
            self.ui.warn(str(ex))

    def read_presets(self):
        name, _ = QFileDialog.getOpenFileName(self, "导入预设", "", "拾光或棱光预设 (*.lumastyle *.json)")
        if not name:
            return
        try:
            if Path(name).stat().st_size > 8_000_000:
                raise ValueError("预设文件太大。")
            data = json.loads(Path(name).read_text("utf-8-sig"))
            if data.get("application") == "Prism" and data.get("version") == 1:
                n = self.import_prism(data.get("recipes"))
                return self.ui.toast(f"已转换 {n} 个棱光预设 · 精确还原请在棱光内导入")
            batch = {}
            for k, v in data.items():
                if len(k) > 20 or k in STYLES or k in self.personal:
                    continue
                batch[k] = validate(Recipe.restore(v)).preset()
            self.personal.update(batch)
            self.persist()
            self.ui.toast(f"已导入 {len(batch)} 个，重名跳过")
        except Exception as ex:
            self.ui.warn("预设格式不正确\n" + str(ex))

    def run_command(self):
        text = self.query.text().strip()
        if not text or not self.ui.frame:
            return
        result, done, skipped = execute(text, self.ui.frame, self.ui.doc.recipe, self.ui.inspector.person)
        if done:
            self.ui.edit("指令 · " + text[:11], lambda r: r.__dict__.update(result.__dict__))
            self.query.clear()
        if skipped:
            self.ui.toast("未应用 · " + "、".join(skipped)[:22])
        elif done:
            self.ui.toast("、".join(done)[:22])

    def examples(self):
        def apply(text):
            self.query.setText(text)
            self.run_command()

        menu(self, [(name, partial(apply, name)) for name in SAMPLES]).exec(
            self.query.mapToGlobal(self.query.rect().topLeft())
        )
