"""Image framing and batch action dialogs."""

from pathlib import Path

from geometry import Framing, auto_id
from photoio import PAPER, Output, print_layout
from pixels import fit
from PySide6.QtCore import QPointF, QRectF, QStandardPaths, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)
from recipe import ID_SIZES, RATIOS, frame_defaults
from theme import (
    Choice,
    Number,
    Row,
    box,
    button,
    image,
    label,
    line,
    option_label,
    scroll,
)


def footer(parent, l, accept):
    row, h = box(False, "", (0, 7, 0, 0), 9)
    h.addStretch()
    h.addWidget(button("取消", style="secondary", on=parent.reject))
    go = button(accept, style="primary", on=parent.accept)
    go.setDefault(True)
    h.addWidget(go)
    l.addWidget(row)
    return go


def pair(l, title, input):
    row, h = box(False, "", (0, 0, 0, 0), 10)
    cap = label(title, "caption")
    cap.setFixedWidth(84)
    h.addWidget(cap)
    h.addWidget(input, 1)
    l.addWidget(row)
    return input


class FramePicker(QWidget):
    edited = Signal(object)

    def __init__(self, im):
        super().__init__()
        self.source = im
        self.frame = frame_defaults()
        self.setMinimumSize(320, 340)
        self.drag = None
        self.setMouseTracking(True)
        self.load(self.frame)

    def load(self, frame):
        self.frame = frame.copy()
        transform = Framing(self.source.shape, self.frame)
        self.transform = transform
        self.photo = image(transform.orient(self.source))
        self.update()

    def layout_boxes(self):
        fr = self.transform
        z = min((self.width() - 34) / fr.w, (self.height() - 34) / fr.h)
        x = (self.width() - z * fr.w) * 0.5
        y = (self.height() - z * fr.h) * 0.5
        return (
            z,
            QRectF(x, y, z * fr.w, z * fr.h),
            QRectF(x + fr.x * z, y + fr.y * z, z * fr.out_w, z * fr.out_h),
        )

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#15161a"))
        z, area, cut = self.layout_boxes()
        p.save()
        p.translate(area.center())
        p.rotate(self.transform.angle)
        p.translate(-area.center())
        p.drawImage(area, self.photo)
        p.restore()
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        shade.addRect(cut)
        p.fillPath(shade, QColor(12, 12, 16, 173))
        p.setPen(QPen(QColor(255, 255, 255, 125), 1))
        for i in [1 / 3, 2 / 3]:
            x = cut.left() + cut.width() * i
            y = cut.top() + cut.height() * i
            p.drawLine(QPointF(x, cut.top()), QPointF(x, cut.bottom()))
            p.drawLine(QPointF(cut.left(), y), QPointF(cut.right(), y))
        p.setPen(QPen(QColor("#f5f1ff"), 1.5))
        p.drawRect(cut)
        p.setPen(QPen(QColor("#ffffff"), 3))
        for pos, sx, sy in self.corners(cut):
            p.drawLine(pos, pos + QPointF(14 * sx, 0))
            p.drawLine(pos, pos + QPointF(0, 14 * sy))
        p.end()

    def corners(self, cut):
        return [
            (cut.topLeft(), 1, 1),
            (cut.topRight(), -1, 1),
            (cut.bottomLeft(), 1, -1),
            (cut.bottomRight(), -1, -1),
        ]

    def begin(self, pt):
        _, _, cut = self.layout_boxes()
        for pos, sx, sy in self.corners(cut):
            if (pt - pos).manhattanLength() < 24:
                return sx, sy
        if cut.contains(pt):
            return 0, 0
        return None

    def mousePressEvent(self, e):
        action = self.begin(e.position())
        if action is not None:
            z, area, cut = self.layout_boxes()
            self.drag = action, e.position(), cut, area, self.frame.copy()

    def mouseReleaseEvent(self, e):
        self.drag = None

    def mouseMoveEvent(self, e):
        p = e.position()
        if self.drag is None:
            a = self.begin(p)
            self.setCursor(
                Qt.OpenHandCursor
                if a == (0, 0)
                else Qt.SizeFDiagCursor
                if a and a[0] == a[1]
                else Qt.SizeBDiagCursor
                if a
                else Qt.ArrowCursor
            )
            return
        (sx, sy), start, cut, area, frame = self.drag
        if sx == 0:
            center = cut.center() + p - start
            width, height = cut.width(), cut.height()
        else:
            opposite = cut.center() + QPointF(cut.width() * 0.5 * sx, cut.height() * 0.5 * sy)
            width = min(area.width(), max(30.0, sx * (opposite.x() - p.x())))
            height = min(area.height(), max(30.0, sy * (opposite.y() - p.y())))
            if frame["ratio"] != "自由":
                factor = min(width / cut.width(), height / cut.height())
                width, height = cut.width() * factor, cut.height() * factor
            center = opposite - QPointF(width * 0.5 * sx, height * 0.5 * sy)
        x = min(1.0, max(0.0, (center.x() - area.x()) / area.width()))
        y = min(1.0, max(0.0, (center.y() - area.y()) / area.height()))
        frame = frame | dict(x=x, y=y)
        if frame["ratio"] == "自由":
            frame.update(box=[0.0, 0.0, width / area.width(), height / area.height()], scale=1.0)
        elif sx:
            frame.update(scale=max(0.06, min(1.0, frame["scale"] * height / cut.height())))
        self.load(frame)
        self.edited.emit(frame)


class CropDialog(QDialog):
    def __init__(self, parent, context, recipe, preview):
        super().__init__(parent)
        self.setWindowTitle("构图与裁剪")
        self.resize(925, 621)
        self.context = context
        self.frame = recipe.frame.copy()
        base = fit(preview, 1400)
        outer = QVBoxLayout(self)
        mid, l = box(False, "", (6, 6, 6, 0), 15)
        outer.addWidget(mid, 1)
        self.picker = FramePicker(base)
        self.picker.edited.connect(self.receive)
        l.addWidget(self.picker, 1)
        pane, w = box(True, "", (0, 0, 0, 0), 9)
        pane.setFixedWidth(242)
        l.addWidget(pane)
        w.addWidget(label("画幅", "heading"))
        self.ratio = Choice(RATIOS, self.choose)
        w.addWidget(self.ratio)
        row, c = box(False, "", (0, 0, 0, 0), 5)
        c.addWidget(button(" 左转", "rotate-ccw", style="slim", on=lambda: self.turn(-1)))
        c.addWidget(button(" 右转", "rotate-cw", style="slim", on=lambda: self.turn(1)))
        c.addWidget(button(" 翻转", "flip-horizontal", style="slim", on=self.flip))
        w.addWidget(row)
        self.rotation = Row("校正角度", -35, 35, 0, width=56)
        self.rotation.changed.connect(self.angle)
        w.addWidget(self.rotation)
        self.area = Row("保留范围", 6, 100, 100, width=56)
        self.area.changed.connect(self.resize_frame)
        w.addWidget(self.area)
        w.addWidget(option_label("拖动裁剪框调整位置，拖动四角改变范围。自由裁剪可以分别调整宽高。"))
        w.addWidget(line())
        self.dimension = label("", "accent")
        w.addWidget(self.dimension)
        self.hint = option_label("")
        w.addWidget(self.hint)
        w.addStretch()
        w.addWidget(
            button(" 重置构图", "rotate-ccw", style="secondary", on=lambda: self.receive(frame_defaults()))
        )
        footer(self, outer, "确认裁剪")
        self.receive(self.frame)

    def receive(self, frame):
        self.frame = frame.copy()
        self.ratio.setCurrentText(self.frame["ratio"])
        self.rotation.set(frame["angle"])
        self.area.set(100 * frame["scale"])
        self.area.setEnabled(frame["ratio"] != "自由")
        self.picker.load(self.frame)
        full = Framing(self.context.size[::-1], self.frame)
        target = ID_SIZES.get(self.frame["ratio"])
        dims = target or (full.out_w, full.out_h)
        self.dimension.setText(f"输出 {dims[0]} × {dims[1]} px")
        self.hint.setText(
            "按 300 dpi 输出指定像素尺寸。请检查发顶和肩线，实际规格以受理方为准。" if target else ""
        )

    def choose(self, i):
        ratio = self.ratio.currentText()
        f = self.frame | dict(ratio=ratio, scale=1.0, x=0.5, y=0.5, box=None)
        if ratio in ID_SIZES:
            f = auto_id(f, self.context.scene, self.context.base.shape, ratio)
        self.receive(f)

    def turn(self, n):
        self.receive(self.frame | dict(quarter=(self.frame["quarter"] + n) % 4, box=None, x=0.5, y=0.5))

    def flip(self):
        self.receive(self.frame | dict(flip=not self.frame["flip"], x=1 - self.frame["x"]))

    def angle(self, n):
        self.receive(self.frame | dict(angle=n))

    def resize_frame(self, n):
        self.receive(self.frame | dict(scale=n * 0.01))


from icc import INTENTS, OUTPUT, read_profile
from icc import info as profile_info
from icc import title as profile_title


class ExportDialog(QDialog):
    def __init__(self, parent, scopes, folder, transparent=False):
        super().__init__(parent)
        self.setWindowTitle("导出成片")
        self.setMinimumWidth(425)
        self.setMaximumWidth(520)
        self.scopes = scopes
        self.folder = folder or QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 15)
        page, w = box(True, "", (3, 3, 8, 4), 9)
        outer.addWidget(scroll(page), 1)
        title, t = box()
        t.addWidget(label("导出设置", "large"))
        t.addStretch()
        t.addWidget(label("嵌入 ICC  ·  本地保存", "accent"))
        w.addWidget(title)
        self.scope = pair(w, "导出范围", Choice(scopes))
        self.fmt = pair(w, "文件格式", Choice(["JPEG", "PNG · 8 位", "TIFF · 16 位", "WebP", "PNG · 16 位"]))
        self.fmt.setCurrentIndex(1 if transparent else 0)
        self.space = pair(w, "输出色域", Choice(["各照片的色彩设置", *OUTPUT.values(), "自定 ICC…"]))
        self.custom_profile = None
        self.profile_button = button("选择 RGB 或 CMYK 配置", style="secondary", on=self.custom_icc)
        w.addWidget(self.profile_button)
        self.icc_note = option_label("")
        w.addWidget(self.icc_note)
        self.intent_panel, settings = box(True, "", (0, 0, 0, 0), 5)
        self.intent = pair(settings, "渲染意图", Choice(INTENTS))
        self.intent.setCurrentIndex(1)
        self.bpc = QCheckBox("相对比色时启用黑点补偿")
        self.bpc.setChecked(True)
        settings.addWidget(self.bpc)
        w.addWidget(self.intent_panel)
        self.quality = Row("画质", 50, 100, 97)
        w.addWidget(self.quality)
        self.size = pair(
            w, "最长边", Choice(["原尺寸", "4096 px", "2560 px", "2048 px", "1600 px", "1080 px", "自定义"])
        )
        self.zoom = pair(w, "AI 放大", Choice(["关闭", "2 倍 · 修复细节", "4 倍 · 适合小图"]))
        self.enhance = Row("细节强度", 0, 100, 68)
        w.addWidget(self.enhance)
        self.sr_note = option_label("显卡分块放大，输出不超过 7000 万像素。会推测细节，证件照保持指定尺寸。")
        w.addWidget(self.sr_note)
        self.side = Number(64, 24000)
        self.side.setButtonSymbols(Number.UpDownArrows)
        self.side.setValue(2400)
        w.addWidget(self.side)
        self.suffix = pair(w, "文件名后缀", QLineEdit("_精修"))
        self.suffix.setMaxLength(48)
        self.meta = QCheckBox("保留相机参数与拍摄日期（不含 GPS）")
        self.transparent = QCheckBox("全部抠出人物，保留透明通道")
        w.addWidget(self.meta)
        w.addWidget(self.transparent)
        self.print_panel, panel = box(True, "", (0, 4, 0, 0), 4)
        self.sheet = pair(panel, "证件排版", Choice(["仅单张"] + [p + " · 附排版图" for p in PAPER]))
        self.gap = Row("间隔像素", 8, 70, 20)
        self.sheet_info = option_label("")
        panel.addWidget(self.gap)
        panel.addWidget(self.sheet_info)
        w.addWidget(self.print_panel)
        self.sheet.currentIndexChanged.connect(self.refresh)
        self.gap.changed.connect(self.refresh)
        self.watermark = QCheckBox("添加文字水印")
        w.addWidget(self.watermark)
        self.stamp, self.stamp_area = box(True, "", (0, 0, 0, 0), 4)
        self.text = pair(self.stamp_area, "水印文字", QLineEdit(""))
        self.text.setMaxLength(60)
        self.place = pair(self.stamp_area, "位置", Choice(["左上", "右上", "左下", "右下"]))
        self.place.setCurrentIndex(3)
        self.opacity = Row("不透明度", 10, 100, 65)
        self.stamp_area.addWidget(self.opacity)
        w.addWidget(self.stamp)
        w.addWidget(line())
        dest, d = box(False, "", (0, 3, 0, 0), 6)
        self.where = QLineEdit(self.folder)
        self.where.setReadOnly(True)
        d.addWidget(self.where, 1)
        d.addWidget(button("选择目录", style="secondary", on=self.browse))
        w.addWidget(dest)
        self.note = option_label("导出不覆盖原片。证件照使用指定像素尺寸。")
        w.addWidget(self.note)
        w.addStretch()
        footer(self, outer, "开始导出")
        for obj in (self.scope, self.fmt, self.size, self.zoom, self.space, self.intent):
            obj.currentIndexChanged.connect(self.refresh)
        self.watermark.toggled.connect(self.refresh)
        self.resize(450, min(630, self.screen().availableGeometry().height() - 70))
        self.refresh()

    def browse(self):
        chosen = QFileDialog.getExistingDirectory(self, "选择导出目录", self.folder)
        if chosen:
            self.folder = chosen
            self.where.setText(chosen)

    def custom_icc(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择输出 ICC", "", "颜色配置 (*.icc *.icm)")
        if not path:
            return
        try:
            data = read_profile(path)
        except Exception as e:
            return QMessageBox.warning(self, "ICC 无法使用", str(e))
        self.custom_profile = data
        name = profile_title(data)
        self.profile_button.setText("更换 ICC · " + name[:19])
        self.profile_button.setToolTip(name)
        self.refresh()

    def refresh(self, *_):
        idx = self.fmt.currentIndex()
        custom = self.space.currentIndex() == self.space.count() - 1
        self.profile_button.setVisible(custom)
        cmyk = custom and self.custom_profile and profile_info(self.custom_profile)["colorspace"] == "cmyk"
        self.fmt.setEnabled(not cmyk)
        if cmyk and idx != 2:
            self.fmt.setCurrentIndex(2)
            return
        per_image = self.space.currentIndex() == 0
        self.intent_panel.setVisible(not per_image)
        self.bpc.setEnabled(self.intent.currentIndex() == 1)
        profiles = {d.recipe.delivery if d.recipe else "srgb" for d in self.selected()}
        note = (
            (OUTPUT[next(iter(profiles))] if len(profiles) == 1 else "多种输出空间")
            if per_image
            else self.space.currentText()
        )
        self.icc_note.setText(
            "将按 "
            + note
            + " 保存。"
            + (
                "仅排版附图固定使用 sRGB。"
                if any(d.recipe and d.recipe.frame["ratio"] in ID_SIZES for d in self.selected())
                else ""
            )
        )
        id_items = [
            d.recipe.frame["ratio"]
            for d in self.selected()
            if d.recipe and d.recipe.frame["ratio"] in ID_SIZES
        ]
        self.print_panel.setVisible(bool(id_items))
        self.zoom.setEnabled(len(id_items) < len(self.selected()))
        if not self.zoom.isEnabled():
            self.zoom.setCurrentIndex(0)
        show_sheet = bool(id_items) and self.sheet.currentIndex() > 0
        self.sheet_info.setVisible(show_sheet)
        self.gap.setVisible(show_sheet)
        if show_sheet:
            paper = list(PAPER)[self.sheet.currentIndex() - 1]
            n, sw, sh, cols, rows = print_layout(ID_SIZES[id_items[0]], paper, self.gap.number.value())
            self.sheet_info.setText(
                f"首张证件照  ·  {cols} 列 × {rows} 行，共 {n} 张。另存 300 dpi 白底 JPEG 排版图，保留裁切标记。"
            )
        enlarged = self.zoom.currentIndex() > 0
        self.enhance.setVisible(enlarged)
        self.sr_note.setVisible(enlarged)
        self.size.setEnabled(not enlarged)
        if enlarged:
            self.size.setCurrentIndex(0)
        self.quality.setVisible(idx in (0, 3))
        self.side.setVisible(self.size.currentIndex() == 6)
        self.transparent.setEnabled(idx in (1, 2, 4) and not cmyk)
        self.watermark.setEnabled(not cmyk)
        if cmyk:
            self.watermark.setChecked(False)
            self.icc_note.setText("CMYK 印刷 · 16 位 TIFF，嵌入所选 ICC。请关闭透明抠图。")
        elif custom:
            self.icc_note.setText("仅本次导出使用自选 RGB 或 CMYK 配置。")
        self.meta.setEnabled(idx not in (2, 4))
        self.stamp.setVisible(self.watermark.isChecked())
        if idx not in (1, 2, 4) and any(
            d.recipe and d.recipe.backdrop["kind"] == "透明抠图" for d in self.selected()
        ):
            self.note.setText("有照片使用透明抠图，请选择 PNG 或 TIFF。")
        else:
            self.note.setText("重名自动编号，保留原片。证件照按指定像素尺寸导出。")

    def selected(self):
        return list(self.scopes[self.scope.currentText()])

    def accept(self):
        idx = self.fmt.currentIndex()
        if idx not in (1, 2, 4) and any(
            d.recipe and d.recipe.backdrop["kind"] == "透明抠图" for d in self.selected()
        ):
            self.fmt.setCurrentIndex(1)
            QMessageBox.information(self, "透明背景", "已切换为 PNG，再点一次「开始导出」即可。")
            return
        if self.watermark.isChecked() and not self.text.text().strip():
            self.text.setFocus()
            return QMessageBox.warning(self, "水印", "请填写水印文字。")
        if not self.folder or not Path(self.folder).is_dir():
            self.browse()
            if not self.folder or not Path(self.folder).is_dir():
                return
        custom = self.space.currentIndex() == self.space.count() - 1
        if custom and not self.custom_profile:
            self.custom_icc()
            return
        if (
            custom
            and profile_info(self.custom_profile)["colorspace"] == "cmyk"
            and any(d.recipe and d.recipe.backdrop["kind"] == "透明抠图" for d in self.selected())
        ):
            return QMessageBox.warning(self, "透明背景", "CMYK 输出不包含透明通道，请切换到 RGB 或更换背景。")
        self.opts = Output(
            ext=["jpg", "png", "tif", "webp", "png"][idx],
            custom_profile=self.custom_profile if custom else None,
            space="custom" if custom else (["recipe"] + list(OUTPUT))[self.space.currentIndex()],
            bpc=self.bpc.isChecked(),
            intent=self.intent.currentIndex(),
            png16=idx == 4,
            quality=self.quality.number.value(),
            side=[0, 4096, 2560, 2048, 1600, 1080, self.side.value()][self.size.currentIndex()],
            suffix=self.suffix.text(),
            transparent=self.transparent.isEnabled() and self.transparent.isChecked(),
            keep_camera=self.meta.isEnabled() and self.meta.isChecked(),
            location=self.place.currentIndex(),
            opacity=self.opacity.number.value(),
            stamp_text=self.text.text() if self.watermark.isChecked() else "",
            zoom=[1, 2, 4][self.zoom.currentIndex()],
            enhance=self.enhance.number.value(),
            paper=([""] + list(PAPER))[self.sheet.currentIndex()],
            gap=self.gap.number.value(),
        )
        super().accept()


class SyncDialog(QDialog):
    def __init__(self, parent, scopes, automatic=False):
        super().__init__(parent)
        self.setWindowTitle("整组智修" if automatic else "同步参数")
        self.setMinimumWidth(366)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        self.scope = Choice(scopes)
        layout.addWidget(label("应用范围", "heading"))
        layout.addWidget(self.scope)
        if automatic:
            from automatic import PROFILES
            from scenery import LOOKS

            self.mode = pair(layout, "智修方案", Choice(["自动推荐", *PROFILES, *LOOKS]))
        self.parts = {}
        if not automatic:
            for name, title in [
                ("face", "肤质、五官与妆容"),
                ("body", "头发、身体与体态"),
                ("color", "全局调色、曲线与追色"),
                ("local", "分区调色与布光"),
                ("back", "背景设置"),
                ("frame", "构图比例与旋转"),
                ("harmony", "按这张成片统一光色（替换追色）"),
            ]:
                item = QCheckBox(title)
                item.setChecked(name not in ("frame", "back", "harmony"))
                self.parts[name] = item
                layout.addWidget(item)
            self.parts["harmony"].toggled.connect(self.harmony)
        layout.addWidget(
            option_label(
                "每张照片会独立分析并调整曝光、光线和人像参数，保留画笔、替换背景与构图。"
                if automatic
                else "仅同步通用参数。每张照片保留点修、手绘选区，不传递单人专属设置。"
            )
        )
        layout.addWidget(option_label("所选范围内的相关调整将被替换，可以在各张照片上撤销。"))
        footer(self, layout, "开始智修" if automatic else "确认同步")

    def harmony(self, on):
        if on:
            self.parts["color"].setChecked(False)
        self.parts["color"].setEnabled(not on)

    def accept(self):
        if self.parts and not any(b.isChecked() for b in self.parts.values()):
            return QMessageBox.warning(self, "同步参数", "请至少选择一组参数。")
        super().accept()


class ProofDialog(QDialog):
    """Inspect an output or an isolated portrait comparison without saving it."""

    def __init__(self, ui, face_only=False):
        super().__init__(ui)
        from canvas import Canvas

        self.face_only = face_only
        self.setWindowTitle("原尺寸细节对比 · 拖动平移，滚轮缩放")
        self.resize(900 if face_only else 1100, 750)
        if face_only:
            self.setWindowTitle("脸部对比 · 两侧使用同一套调色、背景和脸型")
        layout = QVBoxLayout(self)
        bar, z = box(False, "", (0, 0, 0, 0), 6)
        layout.addWidget(bar)
        view = Canvas()
        if face_only:
            view.captions = ("修肤前", "修肤后")
        self.view = view
        layout.addWidget(view, 1)
        self.text = label("从原片渲染，首次可能需要几秒…", "accent")
        z.addWidget(self.text, 1)
        scene = ui.frame.scene
        self.focus = (0.5, 0.5)
        if scene.faces and not face_only:
            f = scene.faces[ui.inspector.person or 0]
            coords = Framing(ui.frame.base.shape, ui.doc.recipe.frame).project(*f[1])
            if all(0 <= v <= 1 for v in coords):
                self.focus = coords
        z.addWidget(
            button(
                "1 : 1",
                tip="一个图像像素对应一个屏幕像素",
                style="secondary",
                on=lambda: view.native(*self.focus),
            )
        )
        z.addWidget(button("适应画布", style="secondary", on=view.fit))
        b = button(" 对比", "columns-2", style="flat")
        b.setCheckable(True)
        b.toggled.connect(view.set_compare)
        b.setChecked(True)
        z.addWidget(b)
        z.addWidget(button("关闭", style="secondary", on=self.accept))
        self.done_reading = False
        self.finished.connect(self.deactivate)

        def zoom(n):
            if self.done_reading:
                self.text.setText(
                    ("仅对比修肤与眼周" if face_only else "原尺寸细节")
                    + f"  ·  {round(n * view.devicePixelRatioF())}%"
                )

        view.zoomChanged.connect(zoom)
        self.active = True
        from functools import partial

        from engine import full_proof, face_proof

        if face_only:
            i = ui.inspector.person
            if i is None:
                i = max(
                    range(len(scene.faces)),
                    key=lambda k: float(scene.faces[k][:, 0].max() - scene.faces[k][:, 0].min()),
                )
            self.text.setText("正在生成相同调色下的脸部对比…")
            ui.job(partial(face_proof, ui.frame, ui.doc.recipe.clone(), i), self.loaded, 3)
        else:
            ui.job(
                partial(full_proof, ui.doc.path, ui.doc.recipe.clone(), scene, ui.doc.version), self.loaded, 3
            )

    def deactivate(self, *args):
        self.active = False
        self.view.set_images(QImage(), QImage())

    def loaded(self, result, err):
        if not self.active:
            return
        if err:
            self.text.setText(str(err)[:70])
            return
        old, out = result
        self.done_reading = True
        self.view.set_images(image(old), image(out), True)
        if self.face_only:
            ratio = min(
                (self.view.width() - 40) / max(1, out.shape[1]),
                (self.view.height() - 40) / max(1, out.shape[0]),
            )
            if ratio > 1:
                self.view.zoom_by(min(ratio, 4))
        else:
            self.view.native(*self.focus)
