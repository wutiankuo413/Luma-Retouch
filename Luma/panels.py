"""Background, cutout and restoration tools for the main inspector."""

from functools import partial

import background
from colors import grade
from dialogs import pair
from pixels import fit
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QGridLayout,
    QStackedWidget,
)
from recipe import (
    BACKGROUND_STYLES,
    BG_GROUPS,
    DEFAULT,
    FILL_ENGINES,
    MATTE_MODES,
    REGIONS,
    background_defaults,
    repair_defaults,
)
from removal import SHADOW_DIR
from theme import (
    Choice,
    Row,
    box,
    button,
    image,
    label,
    option_label,
    scroll,
    tile,
)


def block(w, choices):
    """Small, persistent sub-navigation above a scrollable inspector."""
    wrap, l = box(True)
    top, r = box(False, "tools", (11, 8, 11, 8), 3)
    buttons = QButtonGroup(w)
    views = QStackedWidget()
    layouts = []
    for i, name in enumerate(choices):
        b = button(name, style="flat")
        b.setCheckable(True)
        buttons.addButton(b, i)
        b.setChecked(i == 0)
        r.addWidget(b, 1)
        page, v = box(True, "", (15, 12, 15, 17), 5)
        views.addWidget(scroll(page))
        layouts.append(v)
    buttons.idClicked.connect(views.setCurrentIndex)
    l.addWidget(top)
    l.addWidget(views, 1)
    w.stack.addWidget(wrap)
    return buttons, views, layouts


def add_buttons(l, entries):
    strip, b = box(False, "", (0, 2, 0, 2), 5)
    for title, fn in entries:
        b.addWidget(button(title, style="slim", on=fn), 1)
    l.addWidget(strip)


def check_widget(w, text, fn):
    cb = QCheckBox(text)
    cb.clicked.connect(fn)
    w.addWidget(cb)
    return cb


class EditingPanels:
    def subpanel(self, n):
        self.bg_buttons_top.button(n).setChecked(True)
        self.bg_pages.setCurrentIndex(n)

    def background_page(self):
        self.bg_buttons_top, self.bg_pages, pages = block(self, ["美化调色", "景深", "抠图修边", "换底天空"])
        self.bg_sliders = {}
        self.use_styles = {}
        main, depth, cut, change = pages
        top, bar = box(False, "", (0, 0, 0, 5), 4)
        self.smart_bg = button(" 一键美化背景", "sparkles", style="note", on=self.auto_background)
        bar.addWidget(self.smart_bg, 1)
        self.view_back = button("看选区", "scan", style="flat", on=lambda: self.toggle_area("back"))
        self.view_back.setCheckable(True)
        bar.addWidget(self.view_back)
        bar.addWidget(button("", "rotate-ccw", "重置背景美化", on=self.reset_background))
        main.addWidget(top)
        self.bg_scope = pair(
            main, "调色范围", Choice(["人像之外", "全图", "调色选区之外"], self.choose_scope)
        )
        self.hold_subject = check_widget(
            main, "保护人物与发丝边缘", partial(self.bg_value, "protect", "保护人物")
        )
        self.bg_notice = option_label("风格不改变人物肤色。需要更换底图时请选「换底天空」。")
        main.addWidget(self.bg_notice)
        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(7)
        for i, name in enumerate(BACKGROUND_STYLES):
            pane, v = box(True, "", (0, 0, 0, 0), 2)
            b = button(tip=name, style="tile", on=partial(self.set_style, name))
            b.setCheckable(True)
            b.setFixedSize(71, 58)
            b.setAccessibleName("背景 " + name)
            v.addWidget(b, 0, Qt.AlignCenter)
            v.addWidget(label(name, "caption"), 0, Qt.AlignHCenter)
            self.use_styles[name] = b
            grid.addWidget(pane, i // 4, i % 4)
        main.addLayout(grid)
        self.bg_slider(main, "strength", "风格强度", lo=0)
        self.bg_slider(main, "brightness", "曝光")
        self.bg_slider(main, "temperature", "色温")
        self.bg_slider(main, "contrast", "对比度")
        self.bg_slider(main, "saturation", "饱和度")
        self.bg_slider(main, "tint", "色调")
        add_buttons(main, [("更多 HSL 调色", self.advanced_colour), ("调整虚化", partial(self.subpanel, 1))])
        extra = self.group(main, "质感与色彩", expanded=False)
        for k, t in [
            ("highlights", "高光"),
            ("shadows", "阴影"),
            ("clarity", "清晰度"),
            ("dehaze", "去雾 / 柔雾"),
            ("falloff", "边缘压暗"),
            ("grade", "氛围染色"),
        ]:
            self.bg_slider(extra, k, t, lo=0 if k == "grade" else -100)
        self.tint_color = button("选择氛围色", style="secondary", on=self.choose_tint)
        extra.addWidget(self.tint_color)
        main.addStretch()

        row, z = box(False, "", (0, 0, 0, 4), 5)
        z.addWidget(label("镜头虚化", "heading"))
        z.addStretch()
        self.show_depth = button("查看深度图", "layers-2", style="flat", on=lambda: self.toggle_area("depth"))
        self.show_depth.setCheckable(True)
        z.addWidget(self.show_depth)
        depth.addWidget(row)
        depth.addWidget(
            option_label("近处在深度图中偏白，远处偏黑。镜头虚化保留前景，按与焦点的距离改变背景模糊程度。")
        )
        add_buttons(
            depth,
            [
                ("轻柔", lambda: self.lens(24, 18)),
                ("人像", lambda: self.lens(48, 42)),
                ("梦幻光斑", lambda: self.lens(78, 85)),
            ],
        )
        for k, n in [("depth", "景深虚化"), ("transition", "清晰范围"), ("flare", "光斑亮度")]:
            self.bg_slider(depth, k, n, lo=0)
        add_buttons(
            depth, [("点选对焦", lambda: self.ui.use_tool("focusPoint")), ("恢复自动", self.auto_focus)]
        )
        self.focus_note = option_label("自动对焦")
        depth.addWidget(self.focus_note)
        self.groups(depth, BG_GROUPS[:2])
        depth.addStretch()

        cut.addWidget(label("前景蒙版", "heading"))
        self.matting_mode = pair(cut, "处理精度", Choice(MATTE_MODES, self.set_quality))
        self.bg_slider(cut, "refineWidth", "判边宽度", lo=0)
        self.alpha_view = button(" 查看前景蒙版", "scan", style="flat", on=lambda: self.toggle_area("alpha"))
        self.alpha_view.setCheckable(True)
        cut.addWidget(self.alpha_view)
        add_buttons(
            cut,
            [
                ("保留前景", partial(self.ui.use_tool, "foreground")),
                ("擦除背景", partial(self.ui.use_tool, "background")),
            ],
        )
        cut.addWidget(
            button(" 重新判边", "paintbrush", style="secondary", on=partial(self.ui.use_tool, "edgeBrush"))
        )
        cut.addWidget(
            option_label(
                "发丝、透光纱或手指缝选「复杂遮挡」。先标记明确的前景和背景，再用重新判边沿交界处刷一遍。"
            )
        )
        self.groups(cut, [BG_GROUPS[2]])
        self.occlusion = check_widget(
            cut, "修肤时避开眼镜、发丝和遮挡物", partial(self.bg_value, "occlusion", "面部遮挡保护")
        )
        cut.addWidget(
            button(" 查看面部保护范围", "scan-face", style="flat", on=lambda: self.toggle_area("occlusion"))
        )
        add_buttons(
            cut, [("换成透明底", lambda: self.set_background("透明抠图")), ("清除修边", self.clear_edges)]
        )
        cut.addStretch()
        self.change_page(change)

    def bg_slider(self, l, k, name, lo=-100):
        row = Row(name, lo, 100, background_defaults()[k])
        row.changed.connect(lambda n: self.bg_value(k, "背景 · " + name, n, True))
        self.bg_sliders[k] = row
        l.addWidget(row)
        return row

    def bg_value(self, k, label_text, v, drag=False):
        self.ui.edit(
            label_text, lambda r: r.background.update({k: v}), continuous="background." + k if drag else None
        )

    def choose_scope(self, i):
        if i == 2 and not any(m["kind"] in ("paint", "pick") for m in self.ui.doc.recipe.strokes):
            self.refresh()
            return self.ui.toast("先用点选或画笔选中前景。")
        self.bg_value("isolate", "切换背景范围", ["人像", "全图", "调色选区"][i])

    def reset_background(self):
        def apply(r):
            keep = {k: r.background[k] for k in ("occlusion", "matte", "refineWidth", "isolate", "protect")}
            r.background = background_defaults() | keep
            r.local.pop("back", None)
            for k in BG_GROUPS[1][1]:
                r.params[k] = 0

        self.ui.edit("重置背景美化", apply)

    def set_style(self, name):
        self.ui.set_mask(None, False)
        self.ui.edit(
            "背景 · " + name,
            lambda r: r.background.update(style=name, strength=100 if name == "人物留彩" else 85),
        )

    def toggle_area(self, area):
        self.ui.set_mask(None if self.ui.mask == area else area)

    def choose_tint(self):
        c = QColorDialog.getColor(QColor(self.ui.doc.recipe.background["tone"]), self, "选择背景氛围色")
        if c.isValid():
            self.ui.edit(
                "背景氛围色", lambda r: r.background.update(tone=c.name(), grade=r.background["grade"] or 23)
            )

    def set_quality(self, i):
        self.bg_value("matte", "抠图 · " + MATTE_MODES[i], MATTE_MODES[i])
        if (
            self.ui.mask not in ("alpha", "back")
            and self.ui.doc.recipe.backdrop["kind"] == "原背景"
            and not background.active(self.ui.doc.recipe)
        ):
            self.ui.set_mask("alpha")

    def auto_background(self):
        from engine import _matte

        ui = self.ui
        if not ui.frame or ui.busy:
            return
        token = ui.load_id
        frame = ui.frame
        r = ui.doc.recipe.clone()
        self.smart_bg.setEnabled(False)
        self.smart_bg.setText("正在分析背景…")

        def run():
            frame.scene.ensure(frame.base, masks=True)
            mask = _matte(frame.scene, frame.base, r)
            return background.suggest(frame.base, mask)

        def done(result, error):
            self.smart_bg.setEnabled(True)
            self.smart_bg.setText(" 一键美化背景")
            if token != ui.load_id:
                return
            if error:
                return ui.warn(error)
            ui.set_mask(None, False)
            ui.edit("一键美化 · " + result["style"], lambda recipe: recipe.background.update(result))

        ui.job(run, done, 3)

    def style_tiles(self, frame):
        a = fit(frame.base, 250)
        # Preview the actual upper corner with fewer face pixels, not an unrelated stock tile.
        h, w = a.shape[:2]
        x0 = 0 if not frame.scene.faces or frame.scene.faces[0][1, 0] > 0.46 else int(w * 0.49)
        sample = a[: max(2, int(h * 0.56)), x0 : x0 + max(2, int(w * 0.51))]
        for name, b in self.use_styles.items():
            data = sample.copy()
            grade(data, DEFAULT | BACKGROUND_STYLES[name])
            tile(b, image(data), 71, 58)

    def clear_edges(self):
        self.ui.edit(
            "重置手动边缘",
            lambda r: setattr(
                r,
                "strokes",
                [m for m in r.strokes if m["kind"] not in ("foreground", "background", "edgeBrush")],
            ),
        )

    def lens(self, depth, flare):
        self.ui.set_mask(None, False)
        self.ui.edit("景深虚化", lambda r: r.background.update(depth=depth, flare=flare))

    def auto_focus(self):
        self.ui.use_tool("")
        self.bg_value("focus", "恢复自动对焦", None)

    def advanced_colour(self):
        self.switch(3)
        self.pick_region(list(REGIONS).index("back"))

    def repair_page(self):
        w = self.page()
        top, g = box(False, "", (0, 0, 0, 0), 5)
        g.addWidget(label("智能消除", "heading"))
        g.addStretch()
        self.erase_mask = button("看选区", "scan", style="flat", on=lambda: self.toggle_area("erase"))
        self.erase_mask.setCheckable(True)
        g.addWidget(self.erase_mask)
        w.addWidget(top)
        w.addWidget(option_label("点击或涂抹要移除的物体，补齐漏选的部分，再执行消除。可同时处理多块区域。"))
        add_buttons(
            w,
            [
                ("AI 点选", partial(self.ui.use_tool, "erasePick")),
                ("减去物体", partial(self.ui.use_tool, "eraseReject")),
            ],
        )
        add_buttons(
            w,
            [
                ("涂选消除", partial(self.ui.use_tool, "removeAdd")),
                ("擦除选区", partial(self.ui.use_tool, "removeSub")),
            ],
        )
        self.fill_method = pair(
            w, "修补方式", Choice(FILL_ENGINES, lambda i: self.fix("method", "修补方式", FILL_ENGINES[i]))
        )
        self.erase_go = button("  执行消除", "wand-sparkles", style="primary", on=self.erase_now)
        w.addWidget(self.erase_go)
        add_buttons(w, [("换一种结果", self.next_result), ("清空选区", self.clear_removal)])
        self.removal_note = option_label("自动判断会根据选区面积和环境选择修补模型。")
        w.addWidget(self.removal_note)
        self.fix_rows = {}
        tune = self.group(w, "范围与融合", self.reset_repair)
        for k, title in [
            ("padding", "扩大选区"),
            ("feather", "融合边缘"),
            ("texture", "纹理补偿"),
            ("shadow", "消除投影"),
        ]:
            a = Row(title, 0, 100, repair_defaults()[k])
            a.changed.connect(partial(self.fix, k, title))
            tune.addWidget(a)
            self.fix_rows[k] = a
        self.direction = pair(
            tune, "投影方向", Choice(SHADOW_DIR, lambda i: self.fix("direction", "投影方向", SHADOW_DIR[i]))
        )
        self.autopick = check_widget(
            tune, "大范围修复时比较三种接缝（较慢）", partial(self.fix, "autoPick", "接缝比选")
        )
        self.pass_mode = check_widget(
            tune, "二次修复选区内部", lambda v: self.fix("passes", "二次修复", 2 if v else 1)
        )
        z = self.group(w, "保护与手动修复")
        self.protect_people = check_widget(z, "消除时保护前景人物", partial(self.fix, "protect", "保护前景"))
        add_buttons(
            z,
            [
                ("涂抹保护区", partial(self.ui.use_tool, "safeZone")),
                ("减去保护区", partial(self.ui.use_tool, "safeOff")),
            ],
        )
        add_buttons(
            z,
            [
                ("点修", partial(self.ui.use_tool, "heal")),
                ("仿制图章", partial(self.ui.use_tool, "clone")),
                ("液化推移", partial(self.ui.use_tool, "push")),
            ],
        )
        z.addWidget(option_label("补出的内容是模型推测。大片遮挡、细线或重复结构请按 D 检查。"))
        w.addStretch()

    def fix(self, k, title, value):
        self.ui.edit(
            title,
            lambda r: r.repair.update({k: value}),
            continuous="repair." + k if k in self.fix_rows else None,
        )

    def reset_repair(self):
        def reset(r):
            r.repair = repair_defaults() | {"active": r.repair.get("active", False)}

        self.ui.edit("重置消除参数", reset)

    def erase_now(self):
        recipe = self.ui.doc.recipe
        if not any(m["kind"] in ("erasePick", "removeAdd") for m in recipe.strokes):
            return self.ui.toast("先点选或涂抹要移除的物体")
        self.ui.use_tool("")
        self.ui.set_mask(None, False)

        def apply(r):
            r.repair.update(active=True)

        self.ui.edit("智能消除", apply)

    def next_result(self):
        r = self.ui.doc.recipe
        if not (
            r.repair.get("active")
            or r.selection_action == "智能消除"
            or any(m["kind"] == "remove" for m in r.strokes)
        ):
            return self.ui.toast("先执行一次消除")
        self.ui.set_mask(None, False)
        self.ui.edit("切换修补方案", lambda x: x.repair.update(variation=(x.repair["variation"] + 1) % 4))

    def clear_removal(self):
        self.ui.use_tool("")
        self.ui.set_mask(None, False)

        def clear(r):
            r.strokes = [
                m
                for m in r.strokes
                if m["kind"] not in ("remove", "removeAdd", "removeSub", "erasePick", "eraseReject")
            ]
            r.repair["active"] = False
            if r.selection_action == "智能消除":
                r.selection_action = "局部调色"

        self.ui.edit("清除消除区域", clear)

    def refresh_extras(self, r):
        b = r.background
        self.bg_scope.setCurrentIndex(["人像", "全图", "调色选区"].index(b["isolate"]))
        self.matting_mode.setCurrentText(b["matte"])
        for k, item in self.bg_sliders.items():
            item.set(b[k])
        for k, thumb in self.use_styles.items():
            thumb.setChecked(b["style"] == k)
        self.hold_subject.setChecked(b["protect"])
        self.occlusion.setChecked(b["occlusion"])
        self.face_guard.setChecked(b["occlusion"])
        self.show_depth.setChecked(self.ui.mask == "depth")
        self.view_back.setChecked(self.ui.mask == "back")
        if b["isolate"] == "全图":
            self.bg_notice.setText("当前作用于全图，人物也会一起调色。")
        elif r.backdrop["kind"] == "透明抠图":
            self.bg_notice.setText("透明抠图已启用。切回原背景或自选底图后可见背景调色。")
        else:
            self.bg_notice.setText("可单独调整人物以外的区域。换底后同样生效。")
        pos = b.get("focus")
        self.focus_note.setText(
            f"手动焦点  {round(pos[0] * 100)}% × {round(pos[1] * 100)}%" if pos else "自动对焦 · 按前景距离"
        )
        self.tint_color.setText("氛围色  " + b["tone"].upper())
        pm = QPixmap(18, 18)
        pm.fill(QColor(b["tone"]))
        self.tint_color.setIcon(QIcon(pm))
        for k, item in self.fix_rows.items():
            item.set(r.repair[k])
        self.fill_method.setCurrentText(r.repair["method"])
        self.direction.setCurrentText(r.repair["direction"])
        self.protect_people.setChecked(r.repair["protect"])
        self.autopick.setChecked(r.repair.get("autoPick", False))
        self.pass_mode.setChecked(r.repair["passes"] == 2)
        on = (
            r.repair.get("active")
            or r.selection_action == "智能消除"
            or any(m["kind"] == "remove" for m in r.strokes)
        )
        self.erase_go.setText("  重新消除" if on else "  执行消除")
        self.erase_mask.setChecked(self.ui.mask == "erase")
        self.removal_note.setText(
            f"方案 {r.repair['variation'] + 1} / 4  ·  可用「换一种结果」比较。"
            if on
            else "自动判断根据选区和周围画面选用修补方式。"
        )
