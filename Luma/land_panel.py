"""One-click looks and optional masks shared with the native full precision pipeline."""

from functools import partial
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout
from scenery import LOOKS, GROUPS, KNOBS
from theme import Choice, Row, box, button, label, option_label
from recipe import DEFAULT, COLOUR_KEYS

SIMPLE = {
    "exposure": "整体明暗",
    "high": "亮部细节",
    "low": "暗部提亮",
    "warm": "冷暖",
    "vibrance": "色彩鲜活",
}
SIMPLE_LOCAL = {"exposure": "亮度", "contrast": "对比", "warm": "冷暖", "sat": "饱和", "feather": "羽化"}


def landscape_look(r, auto, name):
    look = auto.recipe(name)
    r.params.update({k: look.params[k] for k in COLOUR_KEYS})
    r.landscape = look.landscape.copy()


class LandPanel:
    def land_page(self):
        v = self.page()
        self.land_index = 0
        self.land_hint = option_label("自动检测天空、水面、植被、山体、建筑与地面")
        v.addWidget(self.land_hint)
        w, b = box(False, "", (0, 3, 0, 4), 6)
        b.addWidget(
            button(" 一键风景", "sparkles", "以当前照片的光线和场景为起点", "primary", self.one_land), 1
        )
        b.addWidget(button("裁切拉直", "crop", "旋转和画幅", "secondary", self.ui.crop))
        v.addWidget(w)
        self.scenes = {}
        grid = QGridLayout()
        grid.setSpacing(3)
        for i, k in enumerate(LOOKS):
            item, t = box(True, "", (0, 0, 0, 0), 0)
            btn = button(style="tile", tip=k, on=partial(self.land, k))
            btn.setFixedSize(73, 55)
            btn.setCheckable(True)
            btn.setAccessibleName(k)
            t.addWidget(btn, 0, Qt.AlignCenter)
            caption = label(k, "caption")
            caption.setAlignment(Qt.AlignCenter)
            t.addWidget(caption)
            self.scenes[k] = btn
            grid.addWidget(item, i // 4, i % 4)
        v.addLayout(grid)
        self.simple = {}
        self.eyes = {}
        for name, keys in (("轻松调色", SIMPLE), ("智能分区", KNOBS)):
            l = self.group(v, name, partial(self.reset_land, keys))
            if keys == KNOBS:
                l.addWidget(option_label("点眼睛查看范围，灰色项目表示未识别。去雾向左可增加柔雾。"))
            for k, text in keys.items():
                row, w = box(False, "", (0, 0, 0, 0), 4)
                slider = Row(text, -100, 100, 0, width=65)
                slider.changed.connect(partial(self.land_adjust, k))
                self.simple[k] = slider
                w.addWidget(slider, 1)
                if k in GROUPS:
                    eye = button("", "eye", "查看" + text[:2] + "区域", on=partial(self.peek, k))
                    eye.setCheckable(True)
                    self.eyes[k] = eye
                    w.addWidget(eye)
                l.addWidget(row)
        l = self.group(v, "局部渐变")
        l.addWidget(option_label("从想提亮的位置拖到效果消失的位置。也可降低亮度压暗天空。"))
        row, b = box(False, "", (0, 0, 0, 0), 6)
        for k, title in (("linear", "线性渐变"), ("radial", "径向渐变")):
            b.addWidget(button(title, style="secondary", on=partial(self.ui.use_tool, k)), 1)
        l.addWidget(row)
        self.gradient_box, g = box(True, "", (0, 3, 0, 0), 4)
        l.addWidget(self.gradient_box)
        bar, b = box(False, "", (0, 0, 0, 0), 4)
        self.gradient_list = Choice([], self.select_gradient)
        b.addWidget(self.gradient_list, 1)
        self.gradient_invert = button("反选", style="slim", on=self.invert_gradient)
        self.gradient_invert.setCheckable(True)
        b.addWidget(self.gradient_invert)
        self.g_eye = button("", "eye", "显示范围", on=self.gradient_mask)
        self.g_eye.setCheckable(True)
        b.addWidget(self.g_eye)
        b.addWidget(button("", "trash-2", "删除渐变", on=self.remove_gradient))
        g.addWidget(bar)
        self.gradient_rows = {}
        for k, title in SIMPLE_LOCAL.items():
            row = Row(title, 0 if k == "feather" else -100, 100, 80 if k == "feather" else 0, width=65)
            row.changed.connect(partial(self.gradient_edit, k))
            self.gradient_rows[k] = row
            g.addWidget(row)
        v.addWidget(
            button(
                "棱光 · 手绘与移动选区", "paintbrush", style="flat", on=lambda: self.ui.open_prism("局部调节")
            )
        )
        v.addStretch()

    def load_land(self, frame):
        if frame.scene.parsed:
            self.land_done(frame, frame.scene.terrain, None)
        elif not getattr(frame.scene, "land_pending", False):
            import scenery

            self.land_hint.setText("正在识别画面中的风景区域…")
            frame.scene.land_pending = True
            self.ui.job(partial(scenery.identify, frame.base, frame.scene), partial(self.land_done, frame), 2)

    def land_done(self, frame, obj, err):
        frame.scene.land_pending = False
        if self.ui.frame is not frame:
            return
        names = "、".join(KNOBS[k][:2] for k in GROUPS if obj and k in obj.masks)
        self.land_hint.setText(
            ("已识别  ·  " + names) if names else "未检测到明显风景区域，可手动调色或绘制渐变。"
        )
        self.refresh_land(self.ui.doc.recipe)

    def land(self, name):
        if not self.ui.frame:
            return
        self.ui.set_mask(None, False)

        def apply(r):
            landscape_look(r, self.ui.frame.auto, name)
            self.ui.doc.profile = name

        self.ui.edit(name, apply)

    def one_land(self):
        auto = self.ui.frame.auto
        self.land(auto.best if auto.best in LOOKS else "自然通透")

    def land_adjust(self, k, value):
        def apply(r):
            table = r.params if k in SIMPLE else r.landscape
            table[k] = value

        self.ui.edit((SIMPLE | KNOBS)[k], apply, continuous="terrain_" + k)

    def reset_land(self, keys):
        def reset(r):
            if keys == SIMPLE:
                r.params.update({k: DEFAULT[k] for k in SIMPLE})
            else:
                r.landscape.clear()

        self.ui.edit("重置风景调整", reset)

    def peek(self, k):
        self.ui.set_mask(None if self.ui.mask == k else k)

    def select_gradient(self, i):
        self.land_index = i
        if str(self.ui.mask).startswith("gradient"):
            self.ui.set_mask("gradient" + str(i))
        self.refresh_land(self.ui.doc.recipe)

    def gradient_mask(self):
        self.peek("gradient" + str(self.land_index))

    def gradient_edit(self, k, v):
        i = self.land_index
        self.ui.edit(
            "渐变 · " + SIMPLE_LOCAL[k],
            lambda r: r.gradients[i].update({k: v}),
            continuous="grad" + str(i) + k,
        )

    def invert_gradient(self):
        def apply(r):
            data = r.gradients[self.land_index]
            data["invert"] = not data["invert"]

        self.ui.edit("反选渐变", apply)

    def remove_gradient(self):
        self.ui.set_mask(None, False)
        self.ui.edit("删除渐变", lambda r: r.gradients.pop(self.land_index))

    def refresh_land(self, r):
        frame = self.ui.frame
        if frame is None:
            return
        for name, b in self.scenes.items():
            b.setChecked(name == self.ui.doc.profile and self.ui.doc.label not in ("原片", "棱光成片"))
        for k, row in self.simple.items():
            row.set(r.params[k] if k in SIMPLE else r.landscape.get(k, 0))
            if k in GROUPS:
                ok = bool(frame.scene.terrain and k in frame.scene.terrain.masks)
                row.setEnabled(ok)
                self.eyes[k].setEnabled(ok)
                self.eyes[k].setChecked(self.ui.mask == k)
        self.gradient_box.setVisible(bool(r.gradients))
        if not r.gradients:
            return
        self.land_index = max(0, min(self.land_index, len(r.gradients) - 1))
        names = [
            str(i + 1) + "  ·  " + ("线性" if x["kind"] == "linear" else "径向")
            for i, x in enumerate(r.gradients)
        ]
        if [self.gradient_list.itemText(i) for i in range(self.gradient_list.count())] != names:
            self.gradient_list.clear()
            self.gradient_list.addItems(names)
        self.gradient_list.setCurrentIndex(self.land_index)
        data = r.gradients[self.land_index]
        self.gradient_invert.setChecked(data["invert"])
        self.g_eye.setChecked(str(self.ui.mask).startswith("gradient"))
        for k, row in self.gradient_rows.items():
            row.set(data[k])
