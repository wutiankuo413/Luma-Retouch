"""Non-destructive preview of RGB output and local print/display profiles."""

from __future__ import annotations

from functools import partial

from canvas import Canvas
from dialogs import footer, pair
from engine import _pipeline
from icc import (
    INTENTS,
    OUTPUT,
    SRGB,
    WORK,
    Proof,
    convert,
    export_profile,
    read_profile,
    title,
    work_profile,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QVBoxLayout
from theme import Choice, box, button, image, label, line, option_label, scroll


def simulate(frame, recipe, working, proof, cache):
    if cache.get("profile") != working:
        data, profile = frame.source.working(working)
        out, _ = _pipeline(data, frame.scene, recipe, preview=True, work=profile, proxy=frame.base)
        cache.update(profile=working, pixels=out, working=profile)
    out, space = cache["pixels"], cache["working"]
    base = convert(out, space, proof.display or SRGB, "uint8")
    result, pct = proof.view(out, space)
    return image(base), image(result), pct


class ColorDialog(QDialog):
    def __init__(self, ui):
        super().__init__(ui)
        self.setWindowTitle("色彩管理与软打样")
        self.setMinimumSize(880, 575)
        self.resize(1140, 766)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.ui = ui
        self.frame = ui.frame
        self.recipe = ui.doc.recipe.clone()
        self.active = True
        self.tag = 0
        self.running = False
        self.cache = {}
        self.custom = None
        self.monitor = None
        self.finished.connect(self.cleanup)
        layout = QVBoxLayout(self)
        mid, l = box(False, "", (0, 0, 0, 0), 12)
        layout.addWidget(mid, 1)
        view, col = box(True, "", (0, 0, 0, 0), 7)
        self.view = Canvas()
        self.view.captions = ("成片", "打样")
        col.addWidget(self.view, 1)
        row, z = box(False, "", (0, 0, 0, 0), 6)
        self.status = label("正在计算…", "accent")
        z.addWidget(self.status, 1)
        self.split = button(" 分屏", "columns-2", style="flat")
        self.split.setCheckable(True)
        self.split.toggled.connect(self.view.set_compare)
        self.split.setChecked(True)
        z.addWidget(self.split)
        z.addWidget(button("适应", style="slim", on=self.view.fit))
        col.addWidget(row)
        l.addWidget(view, 1)
        panel, p = box(True, "", (6, 5, 13, 8), 8)
        pane = scroll(panel)
        pane.setFixedWidth(338)
        l.addWidget(pane)
        p.addWidget(label("原片信息", "heading"))
        source = self.frame.source
        self.information = option_label(
            f"{title(source.profile)}  ·  {source.bits} 位 / 通道\n{source.note or '已读取内嵌 ICC'}"
        )
        p.addWidget(self.information)
        self.work = pair(p, "工作空间", Choice(WORK.values()))
        self.work.setCurrentIndex(list(WORK).index(self.recipe.working))
        self.work_caption = option_label("")
        p.addWidget(self.work_caption)
        self.output = pair(p, "输出空间", Choice(OUTPUT.values()))
        self.output.setCurrentIndex(list(OUTPUT).index(self.recipe.delivery))
        self.intent = pair(p, "渲染意图", Choice(INTENTS))
        self.intent.setCurrentIndex(self.recipe.intent)
        self.bpc = QCheckBox("相对比色时启用黑点补偿")
        self.bpc.setChecked(self.recipe.bpc)
        p.addWidget(self.bpc)
        p.addWidget(line())
        p.addWidget(label("软打样", "heading"))
        self.sim_name = option_label("模拟输出空间")
        p.addWidget(self.sim_name)
        row, b = box(False, "", (0, 0, 0, 0), 5)
        b.addWidget(button("加载打样 ICC", style="secondary", on=lambda: self.choose(False)))
        b.addWidget(button("跟随输出", style="slim", on=self.clear_custom))
        p.addWidget(row)
        self.gamut = QCheckBox("标出可能变色的区域")
        p.addWidget(self.gamut)
        p.addWidget(
            option_label(
                "粉色标记工作色与模拟输出的色差 ΔE76 超过 2.3 的位置，包括色域和转换误差。标记不会导出。"
            )
        )
        p.addWidget(line())
        self.monitor_label = option_label("显示参考 · sRGB")
        p.addWidget(self.monitor_label)
        row, b = box(False, "", (0, 0, 0, 0), 5)
        b.addWidget(button("加载显示器 ICC", style="secondary", on=lambda: self.choose(True)))
        b.addWidget(button("恢复 sRGB", style="slim", on=self.clear_monitor))
        p.addWidget(row)
        p.addWidget(
            option_label(
                "左侧为当前成片，右侧为输出模拟。自选显示器或印刷 ICC 只用于此窗口，不修改系统。成片按选定的 RGB 输出空间保存。"
            )
        )
        p.addStretch()
        self.go = footer(self, layout, "保存色彩设置")
        for choice in (self.work, self.output, self.intent):
            choice.currentIndexChanged.connect(self.request)
        for check in (self.gamut, self.bpc):
            check.toggled.connect(self.request)
        self.request()

    def cleanup(self, *_):
        self.active = False
        self.view.set_images(QImage(), QImage())
        self.cache = {}

    def clear_custom(self):
        self.custom = None
        self.request()

    def clear_monitor(self):
        self.monitor = None
        self.request()

    def choose(self, monitor):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择显示器 ICC" if monitor else "选择打样 ICC", "", "ICC 配置 (*.icc *.icm)"
        )
        if path:
            try:
                p = read_profile(path, monitor)
            except Exception as ex:
                return self.ui.warn(str(ex))
            if monitor:
                self.monitor = p
            else:
                self.custom = p
            self.request()

    def request(self, *args):
        self.tag += 1
        self.status.setText("正在模拟输出…")
        self.go.setEnabled(False)
        self.bpc.setEnabled(self.intent.currentIndex() == 1)
        if not self.running:
            self.start()

    def start(self):
        self.working = list(WORK)[self.work.currentIndex()]
        self.delivery = list(OUTPUT)[self.output.currentIndex()]
        source = self.frame.source.profile
        wc = work_profile(source, self.working)
        target = self.custom or export_profile(self.delivery, source, wc)
        self.work_caption.setText("实际工作空间 · " + title(wc))
        self.sim_name.setText(("打样 · " if self.custom else "输出 · ") + title(target))
        self.monitor_label.setText("显示参考 · " + title(self.monitor or SRGB))
        proof = Proof(
            target, self.intent.currentIndex(), self.bpc.isChecked(), self.gamut.isChecked(), self.monitor
        )
        self.running = True
        self.ui.job(
            partial(simulate, self.frame, self.recipe, self.working, proof, self.cache),
            partial(self.done_render, self.tag),
            3,
        )

    def done_render(self, tag, res, err):
        self.running = False
        if not self.active:
            return
        if tag != self.tag:
            return self.start()
        if err:
            self.status.setText("打样失败，检查配置文件")
            self.status.setToolTip(err)
            return
        before, proof, pct = res
        self.view.set_images(before, proof)
        self.status.setText(f"超阈值区域 {pct:.2f}%" if self.gamut.isChecked() else "左侧成片  ·  右侧软打样")
        self.go.setEnabled(True)

    def accept(self):
        if self.running:
            return

        def update(r):
            r.working = self.working
            r.delivery = self.delivery
            r.intent = self.intent.currentIndex()
            r.bpc = self.bpc.isChecked()

        self.ui.edit("色彩管理", update)
        super().accept()
