"""Parameter inspector. Every control resolves against the active photo and region."""

from functools import partial
from pathlib import Path

import cv2 as cv
from colors import read_cube
from commands import makeup
from dialogs import pair
from geometry import auto_id
from land_panel import LandPanel
import scenery
from photoio import FILTER
from pixels import bounds
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QFileDialog,
    QGridLayout,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from recipe import (
    BACKGROUNDS,
    BANDS,
    BG_GROUPS,
    BODY_GROUPS,
    BODY_WARP,
    COLOR_GROUPS,
    COLOUR_KEYS,
    DEFAULT,
    DR_KEYS,
    FACE_KEYS,
    FEATURE_GROUPS,
    HSL_GROUPS,
    ID_SIZES,
    LABELS,
    LOCAL_KEYS,
    MAKEUP,
    REGIONS,
    SIGNED,
    SKIN_GROUPS,
    backdrop_defaults,
    frame_defaults,
)
from skies import SKIES
from theme import (
    ACC,
    Choice,
    Curve,
    Histogram,
    Row,
    box,
    button,
    icon,
    image,
    label,
    line,
    option_label,
    scroll,
)
from vision import face_box

TIPS = {
    "keepMarks": "降低修肤对细小、偏暗且没有明显泛红的皮肤特征的影响。需要保留特定位置时请用保留原貌画笔。",
    "ai": "用神经网络分析脸部明暗。保留人脸结构，不生成新的五官。",
    "aiColor": "按画面内容预测三维查找表。建议从 15 至 35 开始。强度高时可能加深暗部，注意检查肤色。",
    "blemish": "检测并修补局部瑕疵。需要保留痣或雀斑时，可调低或使用「保留原貌」画笔。",
    "texture": "增加细小纹理或柔化毛孔，配合质感磨皮使用。",
    "even": "减弱面部小范围的明暗不均，尽量保留鼻梁与轮廓。",
    "neck": "根据脸部与身体皮肤的颜色差别，缓和脸颈色差。",
    "clean": "作用于较平整的背景。复杂背景更适合用虚化或消除笔。",
    "edge": "向左收缩选区，向右扩大选区。细小发丝建议少量调整。",
    "decontaminate": "用人物边缘内侧的颜色减轻原背景的色彩溢出。",
}


from icc import OUTPUT, title, work_profile
from panels import EditingPanels, check_widget
from softproof import ColorDialog


class Inspector(QWidget, EditingPanels, LandPanel):
    def __init__(self, studio):
        super().__init__()
        self.ui = studio
        self.setObjectName("pane")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setFixedWidth(352)
        self.person = None
        self.region = "all"
        self.rows = {}
        self.member_rows = {}
        self.refs = {}
        self.band = 0
        self.channel = "rgb"
        self.layout_main = QVBoxLayout(self)
        self.layout_main.setContentsMargins(0, 0, 0, 0)
        self.layout_main.setSpacing(0)
        strip, l = box(False, "bar", (5, 0, 5, 0), 2)
        strip.setFixedHeight(63)
        self.tabs = QButtonGroup(self)
        self.stack = QStackedWidget()
        for i, (title, symbol) in enumerate(
            [
                ("人像", "scan-face"),
                ("五官", "smile"),
                ("形体", "person-standing"),
                ("调色", "sliders-horizontal"),
                ("背景", "image"),
                ("构图", "crop"),
                ("消除", "eraser"),
                ("风景", "sun"),
            ]
        ):
            b = QToolButton()
            b.setText(title)
            b.setIcon(icon(symbol, "#d5d4df", 19))
            b.setIconSize(QSize(19, 19))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCursor(Qt.PointingHandCursor)
            b.setCheckable(True)
            b.setFixedHeight(60)
            self.tabs.addButton(b, i)
            l.addWidget(b, 1)
        self.tabs.idClicked.connect(self.switch)
        self.tabs.button(0).setChecked(True)
        self.layout_main.addWidget(strip)
        self.layout_main.addWidget(line())
        self.facebar, top = box(False, "", (15, 11, 15, 6), 6)
        self.people = Choice([], self.person_select)
        self.people.setObjectName("quiet")
        self.people.setIconSize(QSize(30, 30))
        self.people.setToolTip("合照可单独调整每张脸。按住 Ctrl 并单击照片上的脸也可选择。")
        top.addWidget(self.people, 1)
        top.addWidget(
            button("保留原貌", "paintbrush", "涂抹以局部恢复原片", "flat", lambda: studio.use_tool("protect"))
        )
        self.layout_main.addWidget(self.facebar)
        self.layout_main.addWidget(self.stack, 1)
        self.layout_main.addWidget(line())
        bottom, z = box(False, "", (15, 5, 15, 5), 5)
        self.status = button("本机处理", "cpu", "选择计算设备", "device", studio.device_menu)
        z.addWidget(self.status)
        z.addStretch()
        z.addWidget(label("双击滑杆复位", "muted"))
        self.layout_main.addWidget(bottom)
        self.faces_page()
        self.feature_page()
        self.body_page()
        self.color_page()
        self.background_page()
        self.frame_page()
        self.repair_page()
        self.land_page()

    def page(self):
        page, v = box(True, "", (17, 10, 17, 20), 4)
        self.stack.addWidget(scroll(page))
        return v

    def switch(self, i):
        if self.ui.tool and i != self.stack.currentIndex():
            valid_tools = {
                0: ("protect", "unprotect"),
                7: ("linear", "radial"),
                3: ("pick", "reject", "paint", "unpaint"),
                4: ("foreground", "background", "edgeBrush", "focusPoint", "skyAdd", "skySub"),
                6: ("removeAdd", "removeSub", "safeZone", "safeOff", "erasePick", "eraseReject"),
            }
            if self.ui.tool not in valid_tools.get(i, ()):
                self.ui.use_tool("")
        self.stack.setCurrentIndex(i)
        self.tabs.button(i).setChecked(True)
        self.facebar.setVisible(i in (0, 1))
        if i == 7 and self.ui.frame:
            self.load_land(self.ui.frame)
        if self.ui.mask and self.ui.mask not in {
            7: (*scenery.GROUPS, *("gradient" + str(idx) for idx in range(24))),
            0: ("occlusion", "protect"),
            3: ("paint", self.region, "exposureLimits"),
            4: ("alpha", "depth", "back", "sky"),
            6: ("erase", "safe"),
        }.get(i, ()):
            self.ui.set_mask(None)
        self.refresh()

    def set_faces(self, frame):
        self.person = None
        self.region = "all"
        self.style_tiles(frame)
        self.people.clear()
        n = len(frame.scene.faces)
        self.people.addItem(icon("users", ACC), f"全部人物  ·  {n} 张脸" if n else "没有定位到人脸")
        self.people.setEnabled(n > 0)
        for idx, f in enumerate(frame.scene.faces):
            h, w = frame.base.shape[:2]
            x, y, u, v = bounds(face_box(f, frame.base.shape, 1.14), w, h)
            face = frame.base[y:v, x:u]
            pix = image(cv.resize(face, (60, 60), interpolation=cv.INTER_AREA))
            self.people.addItem(QIcon(QPixmap.fromImage(pix)), f"人物 {idx + 1}  ·  单独调整")
        self.people.setCurrentIndex(0)
        self.region_choice.setCurrentIndex(0)
        self.land_index = 0
        if frame.auto.terrain:
            self.switch(7)
        elif self.stack.currentIndex() == 7:
            self.switch(0 if n else 3)
        else:
            self.refresh()

    def person_select(self, i):
        self.person = i - 1 if i else None
        self.people.setCurrentIndex(i)
        self.refresh()

    def group(self, w, title, reset=None, expanded=True):
        w.addSpacing(5)
        w.addWidget(line())
        row, r = box(False, "", (0, 1, 0, 1), 2)
        b = button(" " + title, "chevron-down" if expanded else "chevron-right", style="section")
        r.addWidget(b, 1)
        if reset:
            r.addWidget(button("", "rotate-ccw", "重置「" + title + "」", on=reset))
        w.addWidget(row)
        area, p = box(True, "", (0, 0, 0, 0), 2)
        area.setVisible(expanded)

        def toggle():
            show = area.isHidden()
            area.setVisible(show)
            b.setIcon(icon("chevron-down" if show else "chevron-right"))

        b.clicked.connect(toggle)
        w.addWidget(area)
        return p

    def add(self, v, k):
        a = Row(LABELS[k], -100 if k in SIGNED else 0, 100, DEFAULT[k], TIPS.get(k, ""))
        a.changed.connect(partial(self.adjust, k))
        v.addWidget(a)
        self.rows[k] = a
        return a

    def groups(self, w, groups, collapsed=()):
        for title, kk in groups:
            v = self.group(w, title, partial(self.reset_group, title, kk), title not in collapsed)
            self.member_rows[title] = v.parentWidget()
            for k in kk:
                self.add(v, k)

    def faces_page(self):
        w = self.page()
        self.scope_hint = option_label("先祛瑕，再调整肤质与面部光线。")
        w.addWidget(self.scope_hint)
        self.face_guard = check_widget(
            w, "智能避开眼镜和遮挡物", partial(self.bg_value, "occlusion", "面部遮挡保护")
        )
        row, z = box(False, "", (0, 3, 0, 1), 6)
        z.addWidget(button("查看保护范围", style="slim", on=lambda: self.toggle_area("occlusion")), 1)
        z.addWidget(button(" 美化背景", "image", style="note", on=lambda: self.switch_bg(0)), 1)
        w.addWidget(row)
        self.groups(w, SKIN_GROUPS)
        w.addStretch()

    def feature_page(self):
        w = self.page()
        w.addWidget(label("妆容预设", "heading"))
        grid = QGridLayout()
        grid.setSpacing(5)
        for i, title in enumerate(MAKEUP):
            grid.addWidget(button(title, style="slim", on=partial(self.add_makeup, title)), i // 3, i % 3)
        w.addLayout(grid)
        self.groups(w, FEATURE_GROUPS, ("轻妆",))
        w.addStretch()

    def add_makeup(self, name):
        if not self.ui.frame or not self.ui.frame.scene.faces:
            return self.ui.toast("没有可用的人脸")
        self.ui.edit(name, lambda r: makeup(r, name, self.person))

    def body_page(self):
        w = self.page()
        self.guard = button(
            " 防止背景变形",
            "badge-check",
            "限制自动塑形在人物轮廓附近",
            style="note",
            on=lambda: self.ui.edit("背景形变保护", lambda r: setattr(r, "warp_guard", not r.warp_guard)),
        )
        self.guard.setCheckable(True)
        w.addWidget(self.guard)
        w.addWidget(
            button(
                "棱光 · 局部推拉与保护笔",
                "paintbrush",
                style="secondary",
                on=lambda: self.ui.open_prism("瘦脸瘦身"),
            )
        )
        self.pose_note = option_label("体态调整会定位肩、胯和四肢。请检查轮廓与背景直线。")
        w.addWidget(self.pose_note)
        self.groups(w, BODY_GROUPS)
        w.addStretch()

    def switch_bg(self, n):
        self.switch(4)
        self.subpanel(n)

    def colorspace(self):
        if not self.ui.frame or self.ui.busy:
            return
        dlg = ColorDialog(self.ui)
        dlg.exec()
        dlg.deleteLater()

    def recover_light(self, mode):
        if not self.ui.frame or self.ui.busy:
            return
        self.ui.use_tool("")
        self.ui.set_mask(None, False)
        if self.region != "all":
            self.pick_region(0)
        self.switch(3)
        self.stack.widget(3).verticalScrollBar().setValue(0)
        reading = self.ui.frame.reading
        if reading is None:
            from light_recovery import measure

            reading = measure(self.ui.frame.base)
        levels = reading.preset(mode)
        if mode == "自动" and not any(levels.values()):
            return self.ui.toast("没有明显可补偿的明暗区域，可手动调整")
        if all(self.ui.doc.recipe.params[k] == v for k, v in levels.items()):
            return self.ui.toast("当前已经是这组光比参数")
        title = {"自动": "自动平衡", "高光": "只压高光", "暗部": "只提暗部", "关闭": "重置"}[mode]
        self.ui.edit("光比修复 · " + title, lambda r: r.params.update(levels))
        if mode != "关闭" and (reading.bright > 0.01 or reading.dark > 0.01):
            self.ui.toast("有区域接近纯白或纯黑 · 可打开预警检查")

    def recovery_panel(self, w):
        row, r = box(False, "", (0, 4, 0, 1), 6)
        r.addWidget(label("光比修复", "heading"))
        r.addStretch()
        self.light_type = label("", "accent")
        r.addWidget(self.light_type)
        r.addWidget(button("", "rotate-ccw", "清除这三项修复", on=lambda: self.recover_light("关闭")))
        w.addWidget(row)
        row, r = box(False, "", (0, 2, 0, 2), 5)
        for k, text in (("自动", "自动平衡"), ("高光", "只压高光"), ("暗部", "只提暗部")):
            r.addWidget(
                button(text, style="note" if k == "自动" else "slim", on=partial(self.recover_light, k)), 1
            )
        w.addWidget(row)
        for k in DR_KEYS:
            self.add(w, k)
        self.light_warning = button(
            " 红蓝预警   ·   红近白，蓝近黑",
            "eye",
            "查看当前预览接近纯白或纯黑的位置，标记不会导出",
            "secondary",
            lambda: self.toggle_area("exposureLimits"),
        )
        self.light_warning.setCheckable(True)
        w.addWidget(self.light_warning)
        self.light_note = option_label("原片读数")
        self.light_note.setWordWrap(True)
        w.addWidget(self.light_note)
        w.addWidget(line())

    def color_page(self):
        w = self.page()
        self.hist = Histogram()
        w.addWidget(self.hist)
        self.recovery_panel(w)
        self.color_button = button(
            "色彩管理与软打样",
            "palette",
            "工作空间、导出 ICC、显示器和打样模拟",
            "secondary",
            self.colorspace,
        )
        w.addWidget(self.color_button)
        row, r = box(False, "", (0, 5, 0, 4), 6)
        self.region_choice = Choice(REGIONS.values(), self.pick_region)
        self.region_choice.setObjectName("quiet")
        r.addWidget(label("调色区域", "caption"))
        r.addWidget(self.region_choice, 1)
        self.mask_view = button("看选区", "scan", "高亮当前分区", "flat", self.toggle_region)
        self.mask_view.setCheckable(True)
        r.addWidget(self.mask_view)
        w.addWidget(row)
        self.paint_bar, pb = box(False, "", (0, 4, 0, 5), 7)
        for k, n in [("pick", "AI 点选"), ("reject", "点选减去"), ("paint", "涂选"), ("unpaint", "擦除")]:
            pb.addWidget(button(n, style="slim", on=partial(self.ui.use_tool, k)), 1)
        w.addWidget(self.paint_bar)
        self.paint_actions, toolset = box(False, "", (0, 0, 0, 5), 6)
        self.purpose = Choice(["局部调色", "抠出选区", "智能消除"], self.use_selection)
        toolset.addWidget(label("选区用途", "caption"))
        toolset.addWidget(self.purpose, 1)
        toolset.addWidget(button("结束涂抹", style="hint", on=lambda: self.ui.use_tool("")))
        w.addWidget(self.paint_actions)
        self.global_group, gg = box(True, "", (0, 0, 0, 0), 4)
        self.add(gg, "aiColor")
        row, rb = box(False, "", (0, 0, 0, 0), 5)
        rb.addWidget(button(" 参考图追色", "pipette", style="secondary", on=self.ui.match), 1)
        rb.addWidget(button("清除追色", style="hint", on=self.remove_match))
        gg.addWidget(row)
        self.refpanel, rl = box(True, "", (0, 2, 0, 2), 3)
        self.match_from = Choice([], self.pick_match)
        self.match_to = Choice(list(REGIONS.values()), self.pick_match)
        pair(rl, "参考图区域", self.match_from)
        pair(rl, "应用到", self.match_to)
        for k in ("match", "matchLum", "matchColor"):
            self.add(rl, k)
        gg.addWidget(self.refpanel)
        w.addWidget(self.global_group)
        self.groups(w, COLOR_GROUPS, ("细节", "色调分离"))
        p = self.group(w, "HSL 混色", self.reset_hsl, False)
        row, c = box(False, "", (0, 4, 0, 6), 2)
        self.bands = QButtonGroup(self)
        for i, clr in enumerate(
            ["#e26c75", "#eda05e", "#e5cd60", "#7bc287", "#62c7c4", "#649ee8", "#a58aef", "#d17db5"]
        ):
            b = button(" ", tip=BANDS[i][1] + "色")
            b.setFixedSize(23, 23)
            b.setCheckable(True)
            b.setStyleSheet(
                f"QPushButton{{background:{clr};border:3px solid #202125;border-radius:11px;padding:0}} QPushButton:checked{{border:2px solid #fff}}"
            )
            self.bands.addButton(b, i)
            c.addWidget(b)
        self.bands.idClicked.connect(self.select_band)
        p.addWidget(row)
        self.band_stack = QStackedWidget()
        for label_, group in HSL_GROUPS:
            page, col = box(True)
            for k in group:
                self.add(col, k)
            self.band_stack.addWidget(page)
        self.band_stack.setFixedHeight(105)
        p.addWidget(self.band_stack)
        self.select_band(0)
        self.finishing, fx = box(True)
        p = self.group(fx, "曲线", self.reset_curve, False)
        self.curve_channel = Choice(["RGB 总曲线", "红色", "绿色", "蓝色"], self.change_curve)
        p.addWidget(self.curve_channel)
        self.curve = Curve()
        self.curve.edited.connect(self.edit_curve)
        p.addWidget(self.curve)
        p.addWidget(option_label("单击添加，拖动调整，右击移除，双击复位。"))
        p = self.group(fx, "3D LUT", self.clear_lut, False)
        self.lut_button = button("导入 .cube", style="secondary", on=self.pick_lut)
        p.addWidget(self.lut_button)
        self.add(p, "lut")
        w.addWidget(self.finishing)
        w.addStretch()

    def pick_region(self, idx):
        self.region = list(REGIONS)[idx]
        self.region_choice.setCurrentIndex(idx)
        self.refresh()
        if self.ui.mask is not None:
            self.ui.set_mask(None if idx == 0 else self.region)
        if self.region == "paint":
            self.ui.use_tool("paint")
        elif self.ui.tool in ("paint", "unpaint", "pick", "reject"):
            self.ui.use_tool("")

    def use_selection(self, idx):
        action = self.purpose.currentText()
        selected = any(mark["kind"] in ("pick", "paint") for mark in self.ui.doc.recipe.strokes)
        if not selected and action != "局部调色":
            self.refresh()
            return self.ui.toast("先点击或涂抹要调整的物体")

        def fn(r):
            if action == "抠出选区":
                r.backdrop = backdrop_defaults() | dict(kind="透明抠图")
            elif r.selection_action == "抠出选区":
                r.backdrop = backdrop_defaults()
            r.selection_action = action

        self.ui.use_tool("")
        self.ui.set_mask(None, False)
        self.ui.edit(action, fn)

    def toggle_region(self):
        self.ui.set_mask(self.region if self.mask_view.isChecked() else None)

    def select_band(self, i):
        self.band = i
        self.band_stack.setCurrentIndex(i)
        self.bands.button(i).setChecked(True)

    def pick_match(self, *args):
        if not self.ui.doc or not self.ui.doc.recipe:
            return

        def fn(r):
            r.match_source = self.match_from.currentData() or "all"
            r.match_target = list(REGIONS)[self.match_to.currentIndex()]

        self.ui.edit("追色区域", fn)

    def remove_match(self):
        def fn(r):
            r.reference = None
            r.params.update(match=0, matchColor=100, matchLum=85)
            r.match_target = r.match_source = "all"

        self.ui.edit("清除追色", fn)

    def reset_hsl(self):
        self.reset_group("HSL 混色", [k for _, group in HSL_GROUPS for k in group])

    def change_curve(self, i):
        self.channel = ["rgb", "r", "g", "b"][i]
        self.refresh()

    def edit_curve(self, points):
        self.ui.edit("曲线", lambda r: r.curves.update({self.channel: points}), continuous="curve")

    def reset_curve(self):
        self.ui.edit("重置曲线", lambda r: r.curves.pop(self.channel, None))

    def clear_lut(self):
        def fn(r):
            r.lut_file = ""
            r.params["lut"] = 100

        self.ui.edit("移除 LUT", fn)

    def pick_lut(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入调色文件", "", "3D LUT (*.cube)")
        if not path:
            return
        try:
            read_cube(path)
        except Exception as ex:
            return self.ui.warn(str(ex))
        self.ui.edit("应用 LUT", lambda r: setattr(r, "lut_file", path))

    def change_page(self, w):
        w.addWidget(label("背景替换", "heading"))
        self.bg_buttons = {}
        grid = QGridLayout()
        grid.setSpacing(5)
        for i, (name, clr) in enumerate(BACKGROUNDS.items()):
            b = button(name, style="slim", on=partial(self.set_background, name))
            if clr and name != "自定颜色":
                pm = QPixmap(12, 12)
                pm.fill(QColor(clr))
                b.setIcon(QIcon(pm))
                b.setIconSize(QSize(12, 12))
            b.setCheckable(True)
            grid.addWidget(b, i // 3, i % 3)
            self.bg_buttons[name] = b
        w.addLayout(grid)
        self.custom, self.bg_layout = box(True)
        self.bg_scale = Row("背景缩放", 100, 300, 100)
        self.bg_x = Row("横向位置", 0, 100, 50)
        self.bg_y = Row("纵向位置", 0, 100, 50)
        for k, x in zip(("scale", "x", "y"), (self.bg_scale, self.bg_x, self.bg_y)):
            x.changed.connect(partial(self.bg_change, k))
            self.bg_layout.addWidget(x)
        w.addWidget(self.custom)
        row, l = box(False, "", (0, 7, 0, 4), 6)
        for k, t in [("foreground", "保留人物"), ("background", "擦除背景")]:
            l.addWidget(
                button(
                    t,
                    "paintbrush" if k == "foreground" else "eraser",
                    style="slim",
                    on=partial(self.ui.use_tool, k),
                ),
                1,
            )
        w.addWidget(row)
        w.addWidget(button("精细修边与蒙版", style="note", on=partial(self.subpanel, 2)))
        w.addSpacing(6)
        w.addWidget(line())
        skyrow, bar = box(False, "", (0, 4, 0, 4), 5)
        bar.addWidget(label("智能换天空", "heading"))
        bar.addStretch()
        bar.addWidget(
            button(
                "看选区",
                "scan",
                style="hint",
                on=lambda: self.ui.set_mask(None if self.ui.mask == "sky" else "sky"),
            )
        )
        w.addWidget(skyrow)
        self.sky_choice = Choice(SKIES, self.sky_choose)
        w.addWidget(self.sky_choice)
        self.sky_box, col = box(True)
        controls, row = box(False, "", (0, 5, 0, 5), 5)
        row.addWidget(button("添加天空", style="slim", on=lambda: self.ui.use_tool("skyAdd")))
        row.addWidget(button("擦除天空", style="slim", on=lambda: self.ui.use_tool("skySub")))
        row.addWidget(
            button(
                "翻转",
                style="slim",
                on=lambda: self.ui.edit(
                    "翻转天空", lambda r: r.backdrop.update(skyFlip=not r.backdrop["skyFlip"])
                ),
            )
        )
        col.addWidget(controls)
        for k in BG_GROUPS[3][1]:
            self.add(col, k)
        col.addWidget(option_label("倒影会投射在天空下方的区域，适合水边场景。"))
        w.addWidget(self.sky_box)
        w.addStretch()

    def sky_choose(self, index):
        kind = SKIES[index]
        path = ""
        if kind == "自选天空":
            path, _ = QFileDialog.getOpenFileName(self, "选择一张纯天空照片", "", FILTER)
            if not path:
                return self.refresh()
        self.ui.set_mask(None, False)

        def fn(r):
            r.backdrop.update(sky=kind, skyFile=path)
            if index:
                r.backdrop.update(kind="原背景")

        self.ui.edit(kind, fn)

    def toggle_alpha(self):
        self.ui.set_mask("alpha" if self.alpha_view.isChecked() else None)

    def bg_change(self, k, n):
        self.ui.edit("背景位置", lambda r: r.backdrop.update({k: n / 100}), continuous="bg_" + k)

    def set_background(self, name):
        bg = backdrop_defaults()
        bg.update(kind=name, color=BACKGROUNDS[name] or "#ffffff")
        if name == "自定颜色":
            c = QColorDialog.getColor(QColor(self.ui.doc.recipe.backdrop["color"]), self, "选择背景色")
            if not c.isValid():
                return self.refresh()
            bg["color"] = c.name()
        if name == "自选图片":
            file, _ = QFileDialog.getOpenFileName(self, "选择背景照片", "", FILTER)
            if not file:
                return self.refresh()
            bg["file"] = file
        self.ui.set_mask(None, False)

        def fn(r):
            r.backdrop = bg
            if name != "原背景" and r.background["isolate"] == "全图":
                r.background["isolate"] = "人像"
            if name != "原背景" and r.params["decontaminate"] == 0:
                r.params["decontaminate"] = 55
            if name == "原背景" and r.selection_action == "抠出选区":
                r.selection_action = "局部调色"

        self.ui.edit(name, fn)

    def frame_page(self):
        w = self.page()
        w.addWidget(button("  裁剪与校正", "crop", style="secondary", on=self.ui.crop))
        w.addSpacing(6)
        self.dim = label("", "accent")
        w.addWidget(self.dim)
        row, r = box(False, "", (0, 4, 0, 5), 5)
        for tip, sym, fn in [
            ("左转", "rotate-ccw", lambda: self.turn(-1)),
            ("右转", "rotate-cw", lambda: self.turn(1)),
            ("翻转", "flip-horizontal", self.flip),
        ]:
            r.addWidget(button(" " + tip, sym, style="slim", on=fn), 1)
        w.addWidget(row)
        w.addWidget(line())
        w.addWidget(label("快速画幅", "heading"))
        w.addSpacing(4)
        grid = QGridLayout()
        self.ratios = {}
        for i, name in enumerate(["原始", "1:1", "4:5", "3:4", "2:3", "9:16", "16:9", "3:2", "4:3"]):
            b = button(name, style="slim", on=partial(self.set_ratio, name))
            b.setCheckable(True)
            grid.addWidget(b, i // 3, i % 3)
            self.ratios[name] = b
        w.addLayout(grid)
        w.addSpacing(12)
        w.addWidget(line())
        w.addWidget(label("证件照", "heading"))
        w.addWidget(option_label("自动取景以最大的人脸为准，可进入裁剪窗口微调。"))
        self.id_size = Choice([f"{k}  ·  {x} × {y} px" for k, (x, y) in ID_SIZES.items()])
        w.addWidget(self.id_size)
        self.id_color = Choice(["白底", "蓝底", "红底", "浅灰", "原背景"])
        w.addWidget(self.id_color)
        w.addWidget(button("一键制作证件照", style="note", on=self.id_photo))
        w.addWidget(
            option_label("导出时可附 5 英寸、6 英寸或 A4 排版图。按 300 dpi 输出，具体规格以受理方要求为准。")
        )
        w.addSpacing(8)
        w.addWidget(
            button(
                "重置构图",
                style="hint",
                on=lambda: self.ui.edit("重置构图", lambda r: setattr(r, "frame", frame_defaults())),
            )
        )
        w.addStretch()

    def turn(self, delta):
        self.ui.edit(
            "旋转", lambda r: r.frame.update(quarter=(r.frame["quarter"] + delta) % 4, x=0.5, y=0.5, box=None)
        )

    def flip(self):
        self.ui.edit("水平翻转", lambda r: r.frame.update(flip=not r.frame["flip"], x=1 - r.frame["x"]))

    def set_ratio(self, name):
        self.ui.edit("裁剪 " + name, lambda r: r.frame.update(ratio=name, box=None, x=0.5, y=0.5, scale=1.0))

    def id_photo(self):
        def fn(r):
            name = list(ID_SIZES)[self.id_size.currentIndex()]
            kind = self.id_color.currentText()
            r.frame = auto_id(frame_defaults(), self.ui.frame.scene, self.ui.frame.base.shape, name)
            from recipe import background_defaults

            r.background = background_defaults() | dict(matte="复杂遮挡")
            r.local.pop("back", None)
            r.selection_action = "局部调色"
            for k in BG_GROUPS[1][1]:
                r.params[k] = 0
            r.frame["ratio"] = name
            r.backdrop = backdrop_defaults() | dict(kind=kind, color=BACKGROUNDS[kind] or "#ffffff")
            r.params.update(decontaminate=48)

        self.ui.edit("制作证件照", fn)

    def reset_group(self, name, keys):
        def fn(r):
            for key in keys:
                if self.region != "all" and key in COLOUR_KEYS and key not in LOCAL_KEYS:
                    continue
                r.set(key, DEFAULT[key], self.person, self.region)

        self.ui.edit("重置" + name, fn)

    def adjust(self, k, v):
        self.ui.edit(LABELS[k], lambda r: r.set(k, v, self.person, self.region), continuous=k)

    def refresh(self):
        if self.ui.frame is None or not self.ui.doc.recipe:
            return
        doc = self.ui.doc
        frame = self.ui.frame
        recipe = doc.recipe
        n = len(frame.scene.faces)
        self.refresh_extras(recipe)
        self.refresh_land(recipe)
        self.guard.setChecked(recipe.warp_guard)
        self.light_warning.setChecked(self.ui.mask == "exposureLimits")
        reading = frame.reading
        if reading is not None:
            from photoio import RAW

            self.light_type.setText(reading.name + " · 全图")
            tip = f"原片预览  ·  近白 {reading.bright:.1%}   近黑 {reading.dark:.1%}"
            if frame.original_path and frame.original_path.suffix[1:].lower() in RAW:
                tip += "\n压低高光时尝试从 RAW 重新显影亮部。"
            elif reading.bright > 0.005 or reading.dark > 0.005:
                tip += "\n已完全丢失的纹理无法恢复。"
            self.light_note.setText(tip)
        if frame.source:
            profile = work_profile(frame.source.profile, recipe.working)
            self.color_button.setText(" 色彩管理与打样   ·   " + title(profile)[:17])
            self.color_button.setToolTip(
                f"工作空间 {title(profile)}\n导出 {OUTPUT[recipe.delivery]}\nCtrl + Shift + P"
            )
        self.scope_hint.setText(
            "未定位到人脸，可用调色、构图和手动工具。"
            if n == 0
            else (
                "按住 Ctrl 单击人脸可单独调整。"
                if n > 1 and self.person is None
                else "当前只调整这个人的面部。"
                if self.person is not None
                else "保护眼眉与唇部，按住空格看原片。"
            )
        )
        local = self.region != "all"
        for key, row in self.rows.items():
            row.set(recipe.get(key, self.person, self.region))
            row.setEnabled(
                not (
                    (key in FACE_KEYS and n == 0)
                    or (key == "lut" and not recipe.lut_file)
                    or (local and key in COLOUR_KEYS and key not in LOCAL_KEYS)
                    or (key in BODY_WARP and frame.scene.poses == [])
                )
            )
        self.pose_note.setText(
            "未定位到可靠的身体关节，可尝试手动液化。"
            if frame.scene.poses == []
            else "体态调整会定位肩、胯和四肢。请检查轮廓与背景直线。"
        )
        self.global_group.setVisible(not local)
        self.finishing.setVisible(not local)
        self.mask_view.setEnabled(local)
        self.mask_view.setChecked(self.ui.mask == self.region)
        self.alpha_view.setChecked(self.ui.mask == "alpha")
        self.paint_bar.setVisible(self.region == "paint")
        self.paint_actions.setVisible(self.region == "paint")
        self.purpose.setCurrentText(recipe.selection_action)
        self.refpanel.setVisible(bool(recipe.reference))
        if recipe.reference:
            self.match_from.clear()
            for k in recipe.reference.keys() if isinstance(recipe.reference, dict) else ["all"]:
                if k in REGIONS:
                    self.match_from.addItem(REGIONS[k], k)
            self.match_from.setCurrentIndex(max(0, self.match_from.findData(recipe.match_source)))
            self.match_to.setCurrentIndex(list(REGIONS).index(recipe.match_target))
        self.curve.change(self.channel, recipe.curves.get(self.channel, [(0, 0), (255, 255)]))
        filename = Path(recipe.lut_file).name
        self.lut_button.setText((filename[:23] + "…" if len(filename) > 24 else filename) or "导入 .cube")
        for k, b in self.bg_buttons.items():
            b.setChecked(k == recipe.backdrop["kind"])
        self.sky_choice.setCurrentText(recipe.backdrop["sky"])
        self.sky_box.setVisible(recipe.backdrop["sky"] != "保留原天空")
        self.custom.setVisible(recipe.backdrop["kind"] == "自选图片")
        for k, c in zip(("scale", "x", "y"), (self.bg_scale, self.bg_x, self.bg_y)):
            c.set(round(recipe.backdrop[k] * 100))
        for k, b in self.ratios.items():
            b.setChecked(k == recipe.frame["ratio"])
        self.dim.setText("当前画幅   " + recipe.frame["ratio"])
        self.set_status()

    def set_status(self):
        from accelerator import runtime

        self.status.setText(" " + runtime.status())
        lines = [f"{k} · {v.replace('ExecutionProvider', '')}" for k, v in runtime.providers.copy().items()]
        if self.ui.frame:
            lines.extend(self.ui.frame.scene.notes)
        self.status.setToolTip("本机处理，点击切换设备\n" + "\n".join(lines))
