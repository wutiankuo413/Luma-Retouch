"""Luma 4. Windows portrait and landscape editor with local neural inference and reversible edits."""

from __future__ import annotations

import sys
import traceback
from collections import OrderedDict
from functools import partial
from pathlib import Path

import engine as en
import numpy as np
from accelerator import ASSETS, adapters, available, runtime
from batch import Batch
from integration import Desktop
from canvas import Canvas
from dialogs import CropDialog, ProofDialog
from effects import BRUSHES
from geometry import Framing
from inspector import Inspector
from library import Library, Thumbs
from photoio import FILTER, FORMATS, stamp
from pixels import fit
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRunnable,
    QSettings,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QDesktopServices,
    QIcon,
    QImage,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
)
from recipe import REGIONS, Recipe
from sidebar import Sidebar
from theme import (
    ACC,
    Choice,
    Row,
    box,
    button,
    icon,
    image,
    install_style,
    label,
    line,
    menu,
    menu_button,
)
from workspace import Photo, read_project, store_project

DEMO = ASSETS / "courtyard.png"
LAKE = ASSETS / "lake.png"
DEMOS = {DEMO: "午后庭院", LAKE: "雪山湖畔"}
TITLE = "Luma 4.0.3  ·  拾光双端版"


class Bus(QObject):
    done = Signal(object, object, object)


class Job(QRunnable):
    def __init__(self, bus, fn, callback):
        super().__init__()
        self.bus, self.fn, self.callback = bus, fn, callback

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:
            if sys.stderr:
                traceback.print_exc()
            self.bus.done.emit(self.callback, None, str(exc) or type(exc).__name__)
        else:
            self.bus.done.emit(self.callback, result, None)


class Studio(QMainWindow, Batch, Desktop):
    demos = DEMOS

    def __init__(self, paths=(), settings=None):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(ASSETS / "logo.ico")))
        self.setAcceptDrops(True)
        self.setMinimumSize(1000, 588)
        self.resize(1500, 930)
        self.settings = settings or QSettings("LumaStudio", "Portrait")
        self.init_local()
        self.phone_panel = None
        runtime.configure(str(self.settings.value("device", "auto")))
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.bus = Bus()
        self.bus.done.connect(self.finished, Qt.QueuedConnection)
        self.photos = []
        self.doc = self.frame = self.project = None
        self.history_key = self.mask = None
        self.tool = ""
        self.load_id = self.revision = self.list_id = 0
        self.running = self.busy = self.closing = self.in_grid = False
        self.is_dragging = False
        self.dirty = False
        self.sample_view = None
        self.frames = OrderedDict()
        self.idle_cleanup = QTimer(self, singleShot=True, interval=180000)
        self.idle_cleanup.timeout.connect(self.reduce_memory)
        self.delay = QTimer(self, singleShot=True, interval=30)
        self.delay.timeout.connect(self.render)
        self.message_delay = QTimer(self, singleShot=True, interval=3300)
        self.message_delay.timeout.connect(self.hide_toast)
        self.thumbs_next = []
        self.thumb_active = 0
        self._build()
        self.refresh()
        if self.find_drafts():
            QTimer.singleShot(600, self, lambda: self.toast("发现可恢复的项目 · 项目菜单 → 恢复自动草稿"))
        self.bind()
        self.show()
        if len(paths) == 1 and str(paths[0]).lower().endswith(".luma"):
            self.open_project(paths[0])
        elif paths:
            self.import_paths(paths)

    def _build(self):
        root, layout = box(True, "well")
        self.surfaces = QStackedWidget()
        self.surfaces.addWidget(root)
        self.setCentralWidget(self.surfaces)
        layout.addWidget(self.header())
        layout.addWidget(line())
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        edit, row = box()
        self.sidebar = Sidebar(self)
        self.inspector = Inspector(self)
        self.workspace = self.workbench()
        self.library = Library(self)
        row.addWidget(self.sidebar)
        row.addWidget(line(True))
        row.addWidget(self.workspace, 1)
        row.addWidget(line(True))
        row.addWidget(self.inspector)
        self.pages.addWidget(edit)
        self.pages.addWidget(self.library)
        self.blank = self.empty_page()
        self.pages.addWidget(self.blank)
        self.toast_bar = label("", "pill")
        self.toast_bar.setParent(root)
        self.toast_bar.setStyleSheet(
            "background:#48415d;border:1px solid #635683;border-radius:7px;padding:9px 16px;font-size:13px;color:#f6f1ff;"
        )
        self.toast_bar.hide()

    def empty_page(self):
        page, layout = box(True, "well", (20, 16, 20, 28), 0)
        layout.addStretch(5)
        center, c = box(True, "", (14, 16, 14, 16), 12)
        emblem = label("")
        emblem.setPixmap(icon("image-up", ACC, 48).pixmap(48, 48))
        c.addWidget(emblem, 0, Qt.AlignHCenter)
        heading = label("拖入照片，开始修图")
        heading.setStyleSheet("font-size:23px;font-weight:600;color:#eeedf5;")
        c.addWidget(heading, 0, Qt.AlignHCenter)
        c.addWidget(label("也可以拖入文件夹，或打开已有的 .luma 项目", "caption"), 0, Qt.AlignHCenter)
        c.addSpacing(9)
        row, r = box(False, "", (0, 0, 0, 0), 10)
        self.start_import = button(
            " 导入照片", "images", "选择一张或多张照片   Ctrl + O", "primary", self.open_dialog
        )
        self.start_folder = button(
            " 导入文件夹", "folder-plus", "导入文件夹中的照片", "secondary", self.open_folder
        )
        self.start_open = button(
            " 打开项目", "folder-open", "继续编辑   Ctrl + Shift + O", "secondary", self.open_project
        )
        for action in (self.start_import, self.start_folder, self.start_open):
            action.setMinimumSize(128, 40)
            r.addWidget(action)
        c.addWidget(row, 0, Qt.AlignHCenter)
        layout.addWidget(center, 0, Qt.AlignHCenter)
        layout.addStretch(6)
        return page

    def reduce_memory(self):
        if self.closing:
            return
        if self.busy or self.running or self.pool.activeThreadCount() or self.phone_busy():
            self.idle_cleanup.start()
            return
        self.frames.clear()
        if self.frame:
            self.frame.clear()
            self.frame.scene.repair_cache.clear()

        def release():
            en.flush()
            runtime.close()

        self.pool.start(Job(self.bus, release, lambda result, err: None), 0)

    def job(self, fn, callback, priority=1):
        self.idle_cleanup.start()
        self.pool.start(Job(self.bus, fn, callback), priority)

    @Slot(object, object, object)
    def finished(self, callback, result, err):
        if not self.closing:
            callback(result, err)

    def phone_busy(self):
        return bool(self.phone_panel and self.phone_panel.link and self.phone_panel.link.working.is_set())

    def phone_dialog(self):
        if self.phone_panel is None:
            from mobile_panel import MobilePanel

            self.phone_panel = MobilePanel(self)
        self.phone_panel.refresh()
        self.phone_panel.show()
        self.phone_panel.raise_()

    def header(self):
        bar, l = box(False, "bar", (15, 0, 16, 0), 7)
        bar.setFixedHeight(59)
        logo = label("")
        logo.setPixmap(self.windowIcon().pixmap(34, 34))
        l.addWidget(logo)
        l.addWidget(label("LUMA", "word"))
        l.addWidget(label("拾光 4.0.3", "caption"))
        l.addSpacing(15)
        self.project_menu = menu_button(
            " 项目",
            "folder-open",
            [
                ("新建项目    Ctrl + N", self.new_project, "file-plus-2"),
                ("打开项目…    Ctrl + Shift + O", self.open_project, "folder-open"),
                ("保存项目    Ctrl + S", self.save_project, "save"),
                ("项目另存为…", lambda: self.save_project(True), "file-output"),
                ("恢复自动草稿…", self.recover, "history"),
                None,
                ("棱光精修当前照片    F3", self.open_prism),
                ("打开棱光首页    F4", lambda: self.open_prism(home=True)),
                ("手机连接    F6", self.phone_dialog, "monitor-up"),
                ("体验风景 · 雪山湖畔", lambda: self.demo(LAKE)),
                ("体验人像 · 午后庭院", lambda: self.demo(DEMO)),
                None,
                ("导入文件夹…", self.open_folder, "folder-plus"),
                ("重新关联原片…", self.relink),
                ("导入时自动精修", self.toggle_auto, "sparkles"),
                ("色彩管理与打样    Ctrl + Shift + P", lambda: self.inspector.colorspace(), "palette"),
                ("打开样片室    F2", self.samples, "columns-2"),
                ("打开程序目录", self.open_directory, "external-link"),
            ],
            style="flat",
        )
        l.addWidget(self.project_menu)
        l.addWidget(
            button(
                " 导入照片", "folder-plus", "选择文件或直接拖入窗口  Ctrl + O", "secondary", self.open_dialog
            )
        )
        self.sample_link = button(
            " 样片室", "columns-2", "打开内置交互样片，仅供本机查看   F2", "flat", self.samples
        )
        self.prism_btn = button(
            " 棱光精修", "wand-sparkles", "用棱光 0.8 编辑当前照片副本   F3", "note", self.open_prism
        )
        l.addWidget(self.prism_btn)
        self.mobile_btn = button(
            " 手机连接", "monitor-up", "通过私网为手机照片提供处理   F6", "flat", self.phone_dialog
        )
        l.addWidget(self.mobile_btn)
        l.addWidget(self.sample_link)
        l.addStretch()
        mode, r = box(False, "strip", (3, 3, 3, 3), 2)
        self.page_buttons = QButtonGroup(self)
        for i, (text, symbol) in enumerate([("精修", "sliders-horizontal"), ("图库", "layout-grid")]):
            b = button("  " + text, symbol, "切换视图   G", "flat")
            b.setFixedWidth(81)
            b.setCheckable(True)
            self.page_buttons.addButton(b, i)
            b.setChecked(i == 0)
            r.addWidget(b)
        self.page_buttons.idClicked.connect(self.switch_page)
        l.addWidget(mode)
        l.addStretch()
        self.back = button("", "undo-2", "撤销  Ctrl + Z", on=self.history)
        self.forward = button("", "redo-2", "重做  Ctrl + Y", on=lambda: self.history(True))
        self.reset_btn = button("重置", "rotate-ccw", "重置当前照片的所有调整", "flat", self.reset)
        for b in [
            self.back,
            self.forward,
            self.reset_btn,
            button("", "circle-help", "使用说明   F1", on=self.help),
        ]:
            l.addWidget(b)
        l.addSpacing(6)
        self.quick_batch = button(
            "整组智修", "sparkles", "每张独立分析并修图", style="flat", on=self.batch_auto
        )
        l.addWidget(self.quick_batch)
        self.sync_button = button(" 同步", "copy", "选择需要同步的参数", style="secondary", on=self.sync)
        l.addWidget(self.sync_button)
        self.save_button = button(
            "  导出", "download", "导出当前、所选或全部照片   Ctrl + E", "primary", self.export_dialog
        )
        l.addWidget(self.save_button)
        self.edit_buttons = (
            mode,
            self.prism_btn,
            self.back,
            self.forward,
            self.reset_btn,
            self.sync_button,
            self.save_button,
        )
        return bar

    def workbench(self):
        pane, l = box(True, "well")
        bar, row = box(False, "tools", (12, 0, 8, 0), 4)
        bar.setFixedHeight(48)
        self.filename = label("", "caption")
        self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.filename, 1)
        self.crop_btn = button(" 裁剪", "crop", "裁剪与旋转   R", "flat", self.crop)
        row.addWidget(self.crop_btn)
        row.addWidget(
            button(
                " 点选",
                "square-mouse-pointer",
                "按物体选择，可追色、抠图或消除   A",
                "flat",
                lambda: self.use_tool("pick"),
            )
        )
        self.brush = button(" 画笔", "paintbrush", "手动工具   B", "flat", self.toggle_brush)
        self.brush.setCheckable(True)
        row.addWidget(self.brush)
        tool_menu = menu_button(
            "▾", "", [(v, partial(self.use_tool, k)) for k, v in BRUSHES.items()], "更多工具", "small"
        )
        tool_menu.setFixedWidth(20)
        row.addWidget(tool_menu)
        self.original = button(" 原图", "eye", "按住查看原片   空格", "flat")
        self.compare = button(" 对比", "columns-2", "拖动分界线   C", "flat")
        self.compare.setCheckable(True)
        row.addWidget(self.original)
        row.addWidget(self.compare)
        self.wide = button("", "expand", "隐藏侧栏   Tab", on=self.toggle_panels)
        row.addWidget(self.wide)
        l.addWidget(bar)
        self.brush_bar, t = box(False, "pane", (9, 5, 9, 5), 5)
        self.tools = Choice(BRUSHES.values(), lambda i: self.use_tool(list(BRUSHES)[i]))
        self.tools.setFixedWidth(94)
        t.addWidget(self.tools)
        self.radius = Row("半径", 1, 144, 16, width=28)
        self.power = Row("力度", 5, 100, 90, width=28)
        t.addWidget(self.radius, 1)
        t.addWidget(self.power, 1)
        t.addWidget(button("", "trash-2", "清除当前画笔的笔迹", on=self.clear_marks))
        t.addWidget(button("完成", style="note", on=lambda: self.use_tool("")))
        self.brush_bar.hide()
        l.addWidget(self.brush_bar)
        self.canvas = Canvas()
        self.canvas.stroke.connect(self.mark)
        self.canvas.status.connect(self.toast)
        self.canvas.pointPicked.connect(self.pick_face)
        self.canvas.set_radius(16)
        self.radius.changed.connect(self.canvas.set_radius)
        self.power.changed.connect(lambda n: setattr(self.canvas, "power", n / 100))
        self.original.pressed.connect(lambda: self.canvas.set_original(True))
        self.original.released.connect(lambda: self.canvas.set_original(False))
        self.compare.toggled.connect(self.canvas.set_compare)
        l.addWidget(self.canvas, 1)
        row, s = box(False, "tools", (14, 0, 11, 0), 5)
        row.setFixedHeight(40)
        self.dimensions = label("", "muted")
        self.status_text = label("", "accent")
        self.status_text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        s.addWidget(self.dimensions)
        s.addSpacing(3)
        s.addWidget(self.status_text, 1)
        self.flag_btn = button("", "flag", "标为精选   P", on=self.flag)
        self.flag_btn.setCheckable(True)
        s.addWidget(self.flag_btn)
        self.rating = menu_button(
            "☆",
            "",
            [
                (("清除星级" if n == 0 else "★" * n) + f"   {n}", partial(self.metadata, "rating", n))
                for n in range(6)
            ],
            "星级   0 至 5",
            "hint",
        )
        s.addWidget(self.rating)
        s.addSpacing(5)
        self.zoom = label("", "caption")
        self.zoom.setAlignment(Qt.AlignCenter)
        self.zoom.setFixedWidth(45)
        self.canvas.zoomChanged.connect(lambda n: self.zoom.setText(f"{n}%" if n else ""))
        s.addWidget(button("", "minus", "缩小", on=lambda: self.canvas.zoom_by(0.80)))
        s.addWidget(self.zoom)
        s.addWidget(button("", "plus", "放大", on=lambda: self.canvas.zoom_by(1.25)))
        s.addWidget(button("1:1", tip="打开原尺寸细节对比   D", style="hint", on=self.proof))
        s.addWidget(button("", "focus", "适应画布  F", on=self.canvas.fit))
        l.addWidget(row)
        l.addWidget(line())
        bar, t = box(False, "pane", (13, 5, 12, 5), 7)
        bar.setFixedHeight(112)
        count, n = box(True, "", (0, 4, 0, 4), 3)
        n.addStretch()
        n.addWidget(button("", "layout-grid", "图库   G", on=lambda: self.switch_page(1)), 0, Qt.AlignHCenter)
        self.index = label("", "muted")
        self.index.setAlignment(Qt.AlignCenter)
        n.addWidget(self.index)
        n.addStretch()
        t.addWidget(count)
        self.films = Thumbs(self)
        t.addWidget(self.films, 1)
        actions, a = box(True, "", (0, 2, 0, 2), 5)
        a.addWidget(button("", "plus", "添加照片", on=self.open_dialog))
        a.addWidget(button("", "x", "移出工作区，磁盘原片保留", on=self.remove))
        t.addWidget(actions)
        l.addWidget(bar)
        return pane

    def bind(self):
        self.commands = []
        for key, fn in [
            ("Ctrl+N", self.new_project),
            ("Ctrl+O", self.open_dialog),
            ("Ctrl+Shift+O", self.open_project),
            ("Ctrl+E", self.export_dialog),
            ("Ctrl+Z", self.history),
            ("Ctrl+Y", lambda: self.history(True)),
            ("Ctrl+Shift+Z", lambda: self.history(True)),
            ("Ctrl+S", self.save_project),
            ("Ctrl+Shift+S", self.sidebar.store),
            ("C", self.compare.click),
            ("R", self.crop),
            ("A", lambda: self.use_tool("pick")),
            ("E", lambda: self.use_tool("erasePick")),
            ("Ctrl+Shift+P", self.inspector.colorspace),
            ("B", self.brush.click),
            ("D", self.proof),
            ("F", self.canvas.fit),
            ("G", lambda: self.switch_page(not self.in_grid)),
            ("Left", lambda: self.step(-1)),
            ("Right", lambda: self.step(1)),
            ("P", lambda: self.metadata("flag", 1)),
            ("X", lambda: self.metadata("flag", -1)),
            ("U", lambda: self.metadata("flag", 0)),
            ("F1", self.help),
            ("F2", self.samples),
            ("F3", self.open_prism),
            ("F4", lambda: self.open_prism(home=True)),
            ("F6", self.phone_dialog),
            ("Escape", self.escape),
        ] + [(str(i), partial(self.metadata, "rating", i)) for i in range(6)]:
            q = QShortcut(key, self)
            q.activated.connect(lambda f=fn: None if self.busy else f())
            self.commands.append(q)
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, e):
        if self.prism is not None:
            return False
        t = e.type()
        if t == QEvent.MouseButtonRelease:
            self.history_key = None
            if self.is_dragging:
                self.is_dragging = False
                self.schedule()
        if t == QEvent.WindowDeactivate and obj is self:
            self.canvas.set_original(False)
        if (
            t in (QEvent.KeyPress, QEvent.KeyRelease, QEvent.ShortcutOverride)
            and self.doc is not None
            and self.isActiveWindow()
            and not self.busy
        ):
            if isinstance(QApplication.focusWidget(), (QLineEdit, QSpinBox)):
                if t == QEvent.ShortcutOverride and (
                    not e.modifiers() or e.key() in (Qt.Key_Z, Qt.Key_Y, Qt.Key_Left, Qt.Key_Right)
                ):
                    e.accept()
                    return True
                return super().eventFilter(obj, e)
            if t == QEvent.KeyPress and e.key() == Qt.Key_Tab and not self.in_grid:
                self.toggle_panels()
                return True
            if e.key() == Qt.Key_Space and not self.in_grid:
                if t == QEvent.ShortcutOverride:
                    e.accept()
                elif not e.isAutoRepeat():
                    self.canvas.set_original(t == QEvent.KeyPress)
                return True
        return super().eventFilter(obj, e)

    def toggle_panels(self):
        visible = self.sidebar.isHidden()
        self.sidebar.setVisible(visible)
        self.inspector.setVisible(visible)
        self.wide.setIcon(icon("expand" if visible else "minimize"))

    def escape(self):
        if self.in_grid:
            self.switch_page(0)
        elif self.tool:
            self.use_tool("")
        elif self.mask:
            self.set_mask(None)
        elif self.compare.isChecked():
            self.compare.click()
        elif self.sidebar.isHidden():
            self.toggle_panels()

    def modifiers(self):
        return QApplication.keyboardModifiers()

    def warn(self, msg):
        box_ = QMessageBox(self)
        box_.setWindowTitle("拾光")
        box_.setIcon(QMessageBox.Warning)
        box_.setTextFormat(Qt.PlainText)
        box_.setText(str(msg)[:950])
        box_.exec()

    def toast(self, msg):
        self.toast_bar.setText(str(msg)[:100])
        self.toast_bar.adjustSize()
        self.toast_bar.move(max(5, (self.width() - self.toast_bar.width()) // 2), 69)
        self.toast_bar.show()
        self.toast_bar.raise_()
        self.message_delay.start()

    def hide_toast(self):
        self.toast_bar.hide()

    def selected(self):
        if self.in_grid:
            return self.library.table.selected_docs()
        return self.films.selected_docs() or ([self.doc] if self.doc else [])

    def switch_page(self, i):
        if not self.photos:
            return
        self.in_grid = bool(i)
        self.pages.setCurrentIndex(int(i))
        self.page_buttons.button(int(i)).setChecked(True)
        if i:
            self.library.refresh()
            self.library.table.clearSelection()
            for d in self.films.selected_docs():
                if d in self.library.table.mapping:
                    self.library.table.mapping[d].setSelected(True)
        else:
            chosen = self.library.table.selected_docs()
            if chosen:
                current = self.library.table.currentItem()
                target = (
                    current.data(Qt.UserRole)
                    if current and current.data(Qt.UserRole) in chosen
                    else chosen[0]
                )
                self.films.refill(self.photos, target, chosen)
                self.select(target, True)
        self.refresh()

    def edit_from_grid(self, doc):
        self.in_grid = False
        self.pages.setCurrentIndex(0)
        self.page_buttons.button(0).setChecked(True)
        self.select(doc)
        self.refresh()

    def step(self, n):
        if self.in_grid or self.doc not in self.photos:
            return
        i = (self.photos.index(self.doc) + n) % len(self.photos)
        self.select(self.photos[i])

    def flag(self):
        if self.doc:
            self.metadata("flag", 0 if self.doc.flag == 1 else 1)

    def metadata(self, key, value):
        if self.busy:
            return
        for d in self.selected():
            setattr(d, key, value)
            self.update_item(d)
            self.dirty = True
        if self.in_grid:
            self.library.refresh()
        self.update_rating()

    def update_item(self, d):
        self.films.changed(d)
        self.library.table.changed(d)

    def update_rating(self):
        if self.doc:
            self.flag_btn.setChecked(self.doc.flag == 1)
            self.flag_btn.setIcon(
                icon("x" if self.doc.flag < 0 else "flag", ACC if self.doc.flag == 1 else "#ced0d9")
            )
            self.rating.setText(f"★ {self.doc.rating}" if self.doc.rating else "☆")

    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "导入照片", "", FILTER)
        if paths:
            self.import_paths(paths)

    def open_folder(self):
        directory = QFileDialog.getExistingDirectory(self, "导入本层文件夹中的照片")
        if directory:
            self.import_paths([directory])

    def dragEnterEvent(self, e):
        if not self.busy and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if len(paths) == 1 and paths[0].lower().endswith(".luma"):
            self.open_project(paths[0])
        elif paths:
            self.import_paths(paths)
        e.acceptProposedAction()

    def auto_enabled(self):
        return str(self.settings.value("autoImport", "1")) == "1"

    def toggle_auto(self):
        enabled = not self.auto_enabled()
        self.settings.setValue("autoImport", "1" if enabled else "0")
        self.toast("导入时自动精修已开启" if enabled else "新照片将从原片开始")
        self.update_menu()

    def update_menu(self):
        for a in self.project_menu.menu().actions():
            if "导入时自动精修" in a.text():
                a.setText("导入时自动精修  ·  " + ("开" if self.auto_enabled() else "关"))

    def import_paths(self, paths, neutral=False):
        if self.busy:
            return
        added = {}
        for p in paths:
            path = Path(p)
            if path.is_dir():
                try:
                    items = sorted(path.iterdir(), key=lambda p: p.name.casefold())
                except OSError as ex:
                    self.warn(str(ex))
                    continue
            else:
                items = [path]
            for file in items:
                if file.suffix[1:].lower() in FORMATS and file.is_file():
                    added[file.absolute()] = None
        if not added:
            return self.warn("没有找到支持的照片。可导入 JPEG、HEIC、PNG、WebP、TIFF 或相机 RAW 等。")
        if self.photos and all(d.path in DEMOS for d in self.photos):
            self.clear_work()
        seen = {d.path: d for d in self.photos}
        first = next(iter(added))
        for path in added:
            if path in seen:
                continue
            doc = Photo(path)
            if neutral or (not self.auto_enabled() and path not in DEMOS):
                doc.recipe = Recipe()
                doc.label = "棱光成片" if neutral else "原片"
            self.photos.append(doc)
            self.films.add(doc)
            seen[path] = doc
            if path != first:
                self.thumbs_next.append(doc)
        self.load_thumbs()
        self.dirty = first not in DEMOS or self.dirty
        self.select(seen[first])
        if self.in_grid:
            self.library.refresh()
        self.update_menu()

    def load_thumbs(self):
        while self.thumb_active < 2 and self.thumbs_next:
            doc = self.thumbs_next.pop(0)
            if doc not in self.photos or doc.previewed:
                continue
            self.thumb_active += 1
            self.job(lambda path=doc.path: image(en.load(path, 310)[0]), partial(self.got_thumb, doc), 0)

    def got_thumb(self, doc, thumb, err):
        self.thumb_active -= 1
        if doc in self.photos and not doc.previewed:
            if not err:
                doc.thumb = thumb
            elif not doc.error:
                doc.error = err
            self.update_item(doc)
        self.load_thumbs()

    def clear_work(self):
        self.list_id += 1
        self.load_id += 1
        self.revision += 1
        self.delay.stop()
        self.thumbs_next.clear()
        self.photos.clear()
        self.frames.clear()
        self.doc = self.frame = self.project = None
        self.films.refill([])
        self.library.table.refill([])
        self.dirty = False
        self.history_key = self.mask = None
        self.tool = ""
        self.is_dragging = False
        self.in_grid = False
        self.page_buttons.button(0).setChecked(True)
        self.message_delay.stop()
        self.hide_toast()
        self.filename.clear()
        self.filename.setToolTip("")
        self.dimensions.clear()
        self.status_text.clear()
        self.index.clear()
        self.library.search.clear()
        self.library.status.setCurrentIndex(0)
        self.library.message.setText("双击照片进入精修")
        self.setWindowTitle(TITLE)
        self.brush_bar.hide()
        self.brush.setChecked(False)
        self.compare.setChecked(False)
        self.canvas.set_tool("")
        self.canvas.set_compare(False)
        self.canvas.set_original(False)
        self.canvas.set_images(QImage(), QImage(), True)
        if self.sidebar.isHidden():
            self.toggle_panels()
        self.sidebar.reset_photo()
        self.refresh()
        en.flush()

    def remove(self):
        if self.busy:
            return
        docs = self.selected()
        if not docs:
            return
        if len(self.photos) == 1 and self.photos[0].path in DEMOS:
            self.clear_work()
            return
        if (
            QMessageBox.question(
                self,
                "移出照片",
                f"移出 {len(docs)} 张照片及其在当前工作区中的编辑记录？\n磁盘原片会保留。",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        pos = self.photos.index(self.doc)
        previous = self.doc
        for d in docs:
            self.photos.remove(d)
            self.frames.pop(d, None)
        self.films.refill(self.photos)
        self.dirty = True
        if self.photos:
            self.select(previous if previous in self.photos else self.photos[min(pos, len(self.photos) - 1)])
        else:
            self.clear_work()
            return
        self.library.refresh()

    def select(self, doc, keep=False, reload=False):
        if doc not in self.photos or self.busy:
            return
        self.films.mark_active(doc, keep=keep)
        if doc is self.doc and self.frame is not None and not reload:
            self.refresh()
            return
        if self.doc is not None and self.doc.auto:
            self.doc.auto = self.doc.auto.brief()
        self.doc = doc
        self.frame = None
        self.load_id += 1
        self.revision += 1
        self.delay.stop()
        self.history_key = None
        self.mask = None
        self.tool = ""
        self.brush_bar.hide()
        self.brush.setChecked(False)
        self.canvas.set_tool("")
        self.canvas.set_images(QImage(), QImage(), True)
        self.filename.setText(DEMOS[doc.path] + "  ·  示例照片" if doc.path in DEMOS else doc.path.name)
        self.filename.setToolTip(str(doc.path))
        self.dimensions.setText("")
        self.status_text.setText("读取照片与定位人脸…")
        self.sidebar.scene.setText("分析中")
        self.sidebar.observation.setText("分析光线与画面…")
        self.refresh()
        if not doc.path.is_file():
            return self.loaded(self.load_id, None, "找不到原片，请用「项目 → 重新关联原片」指定位置。")
        if doc.version and doc.version != stamp(doc.path):
            return self.loaded(self.load_id, None, "原片已被其他程序更改。请重新关联后核对参数。")
        if not reload and doc in self.frames:
            self.loaded(self.load_id, self.frames[doc], None)
        else:
            self.job(
                partial(en.open_frame, doc.path, self.taste.snapshot()), partial(self.loaded, self.load_id), 5
            )

    def loaded(self, token, frame, err):
        if token != self.load_id:
            return
        d = self.doc
        if err:
            self.status_text.setText("无法读取 · 请重新关联原片")
            self.sidebar.scene.setText("无法读取")
            self.sidebar.observation.setText("请检查原片位置或格式")
            d.error = err
            self.update_item(d)
            self.refresh()
            if not self.in_grid:
                self.warn(err)
            return
        self.frame = frame
        self.frames[d] = frame
        self.frames.move_to_end(d)
        physical, remaining = available()
        max_frames = (
            1 if remaining < 2500 or physical < 1000 else 2 if remaining < 4900 or physical < 2100 else 3
        )
        while len(self.frames) > max_frames:
            self.frames.popitem(last=False)
        d.auto = frame.auto
        d.error = ""
        d.version = frame.version
        d.auto.rank(self.taste.snapshot())
        if d.profile == "自动推荐":
            d.profile = d.auto.best
            if d.recipe is None:
                d.label = "推荐 · " + d.profile
        if d.recipe is None:
            d.recipe = d.auto.recipe(d.profile)
        self.sidebar.set_scene(frame)
        self.canvas.set_images(image(frame.base), QImage(), True)
        self.inspector.set_faces(frame)
        if self.inspector.stack.currentIndex() == 6:
            self.inspector.switch(0)
        self.refresh()
        self.render()
        self.job(
            lambda: {name: image(a) for name, a in en.preview_styles(frame).items()},
            partial(self.styles_ready, token),
            2,
        )

    def styles_ready(self, token, result, err):
        if err or token != self.load_id:
            return
        self.sidebar.fill_styles(result)

    def refresh(self, history=True):
        ready = self.frame is not None
        doc = self.doc
        occupied = doc is not None
        if not occupied:
            self.pages.setCurrentWidget(self.blank)
        elif self.pages.currentWidget() is self.blank:
            self.pages.setCurrentIndex(0)
        for widget in self.edit_buttons:
            widget.setVisible(occupied)
        self.prism_btn.setEnabled(ready)
        self.compare.setEnabled(ready)
        self.sidebar.setEnabled(ready)
        self.inspector.setEnabled(ready)
        for action in self.project_menu.menu().actions():
            if action.text().startswith(("保存项目", "项目另存为", "重新关联原片")):
                action.setEnabled(occupied and doc.path not in DEMOS)
            elif action.text().startswith(("棱光精修当前照片", "色彩管理与打样")):
                action.setEnabled(ready)
        self.back.setEnabled(bool(ready and doc.past and not self.in_grid))
        self.forward.setEnabled(bool(ready and doc.future and not self.in_grid))
        self.reset_btn.setEnabled(ready and not self.in_grid)
        self.sample_link.setVisible(self.width() > 1460)
        self.mobile_btn.setVisible(self.width() >= 1210 or bool(self.phone_panel and self.phone_panel.link))
        self.quick_batch.setVisible(len(self.photos) > 1 and not self.in_grid and self.width() >= 1290)
        self.sync_button.setEnabled(ready and len(self.photos) > 1 and not self.in_grid)
        self.save_button.setEnabled(bool(self.selected()) if self.in_grid else ready)
        self.crop_btn.setEnabled(ready)
        self.brush.setEnabled(ready)
        if not doc:
            self.update_menu()
            return
        self.index.setText(f"{self.photos.index(doc) + 1} / {len(self.photos)}")
        self.update_rating()
        if ready:
            self.inspector.refresh()
            self.sidebar.refresh(history)
            self.dimensions.setText(f"{self.frame.size[0]} × {self.frame.size[1]}")

    def edit(self, name, fn, continuous=None):
        if not self.frame or self.busy:
            return
        doc = self.doc
        if not continuous or continuous != self.history_key:
            doc.start(name)
        if continuous and QApplication.mouseButtons() & Qt.LeftButton:
            self.history_key = continuous
            self.is_dragging = True
        else:
            self.history_key = None
        fn(doc.recipe)
        self.dirty = True
        self.refresh(not continuous or self.sidebar.stack.currentIndex() == 2)
        self.schedule()

    def smart_face(self):
        if not self.frame or self.busy:
            return
        if not self.frame.scene.faces:
            self.auto_one()
            return
        profile = self.sidebar.profile.currentText()
        doc = self.doc
        common, per_face = self.frame.auto.face_finish(profile)
        index = self.inspector.person

        def finish(r):
            if index is None:
                for k, v in common.items():
                    r.set(k, v)
                for i, values in per_face.items():
                    for k, v in values.items():
                        if v != common[k]:
                            r.set(k, v, int(i))
            else:
                for k, v in per_face.get(str(index), common).items():
                    r.set(k, v, index)

        trial = doc.recipe.clone()
        finish(trial)
        if trial.params == doc.recipe.params and trial.persons == doc.recipe.persons:
            return self.face_proof()
        self.set_mask(None, False)
        self.edit("人像智修 · " + (profile or "自然"), finish)
        if doc.recipe.intensity == 0:
            self.toast("当前总强度为 0，请调高左侧强度")
        else:
            self.toast("已单独加强人像 · 点「脸部对比」查看，保留原调色和脸型")

    def face_proof(self):
        if not self.frame or self.busy or self.in_grid or not self.frame.scene.faces:
            return
        dlg = ProofDialog(self, face_only=True)
        dlg.exec()
        dlg.deleteLater()

    def auto_one(self):
        if self.frame is None:
            return
        profile = self.sidebar.profile.currentText()
        if not profile:
            return
        self.set_mask(None, False)
        self.edit(profile, lambda r: self.doc.automatic(profile))

    def reset(self):
        if self.frame is None:
            return
        self.mask = None
        self.use_tool("")
        self.edit("原片", lambda r: setattr(self.doc, "recipe", Recipe()))

    def history(self, redo=False, count=1):
        if self.frame is None or self.busy:
            return
        doc = self.doc
        if not (doc.future if redo else doc.past):
            return
        self.history_key = None
        doc.revert(redo, count)
        if str(self.mask).startswith("gradient"):
            self.mask = None
        self.dirty = True
        self.refresh()
        self.schedule()

    def schedule(self):
        self.revision += 1
        if not self.delay.isActive():
            self.delay.start()

    def render(self):
        if self.running or not self.frame:
            return
        self.running = True
        self.status_text.setText("正在精修…" if not self.doc.previewed else "更新中…")
        if self.doc.recipe.repair.get("active") and not self.mask:
            self.status_text.setText(
                "正在重建选区…" if "lama_fast" in runtime.providers else "载入消除模型，首次稍慢…"
            )
        recipe = self.doc.recipe.clone()
        if self.is_dragging and self.doc.previewed and not self.mask:
            self.job(
                partial(en.draft, self.frame, recipe),
                partial(self.draft_ready, self.load_id, self.revision),
                4,
            )
            return
        self.job(partial(en.preview, self.frame, recipe, self.mask), partial(self.rendered, self.revision), 4)

    def draft_ready(self, token, revision, out, err):
        self.running = False
        if self.frame is None:
            return
        if token == self.load_id and err is None and self.is_dragging:
            self.canvas.set_preview(image(out))
        if revision != self.revision:
            self.delay.stop()
            self.render()

    def rendered(self, revision, data, err):
        self.running = False
        if self.frame is None:
            return
        if revision != self.revision:
            self.delay.stop()
            return self.render()
        if err:
            self.status_text.setText("调整失败 · 可撤销")
            self.status_text.setToolTip(err)
            self.warn(err)
            return
        before, out = data
        self.canvas.set_images(image(before), image(out))
        if self.doc.recipe.selection_action == "智能消除" and self.doc.recipe.strokes:
            recent = [s for s in self.doc.recipe.strokes if s["kind"] == "pick"]
            if recent:
                obj = self.frame.scene.objects.get(tuple(recent[-1]["points"][0]))
                if obj is not None and obj.mean() > 36:
                    self.toast("大面积补图可能不自然，请按空格核对，Ctrl + Z 撤销")
        self.inspector.hist.set_rgb(out)
        self.inspector.set_status()
        d = self.doc
        d.previewed = True
        if not self.mask:
            d.thumb = image(fit(out, 310))
            self.update_item(d)
        scene = self.frame.scene
        if (
            d.recipe.backdrop["sky"] != "保留原天空"
            and scene.sky is not None
            and not scene.sky.any()
            and not any(m["kind"] == "skyAdd" for m in d.recipe.strokes)
        ):
            self.status_text.setText("未找到天空，可用添加天空补画")
        elif scene.notes:
            self.status_text.setText("部分功能受限 · 查看设备详情")
            self.status_text.setToolTip("\n".join(scene.notes))
        else:
            mask_title = {
                "depth": "深度图 · 近白远黑",
                "safe": "保护范围",
                "occlusion": "遮挡保护",
                "erase": "待消除区域",
                "alpha": "保留的前景",
                "back": "背景选区",
            }
            self.status_text.setText(mask_title.get(self.mask, "选区预览") if self.mask else d.label)
            self.status_text.setToolTip(
                " / ".join(d.auto.warnings) if d.auto.warnings else "预览最长边 1920 像素 · 原尺寸导出"
            )
        self.inspector.pose_note.setText(
            "没有检测到肩胯关节，建议试试液化推移。"
            if scene.poses == []
            else "根据肩、胯和四肢定位调整，建议复核轮廓。"
        )
        if scene.poses == []:
            self.inspector.refresh()

    def toggle_brush(self):
        self.use_tool(list(BRUSHES)[self.tools.currentIndex()] if self.brush.isChecked() else "")

    def use_tool(self, name):
        if not self.frame:
            return
        self.tool = name
        self.brush.setChecked(bool(name))
        self.brush_bar.setVisible(bool(name))
        self.canvas.set_tool(name)
        self.radius.setVisible(name not in ("linear", "radial"))
        self.power.setVisible(name not in ("linear", "radial"))
        if name:
            self.tools.setCurrentIndex(list(BRUSHES).index(name))
            if self.radius.number.value() in [16, 42, 64]:
                self.radius.set(64 if name == "push" else 16 if name in ("heal", "clone", "remove") else 42)
                self.canvas.set_radius(self.radius.number.value())
            if name in ("linear", "radial"):
                self.inspector.switch(7)
                self.set_mask(None)
                self.toast("拖动鼠标画渐变，松开后在风景页调整")
            elif name in ("paint", "unpaint", "pick", "reject"):
                if name == "pick":
                    self.toast("点击物体内部，可连续加选。红色为选区。")
                self.inspector.switch(3)
                self.inspector.region = "paint"
                self.inspector.region_choice.setCurrentIndex(list(REGIONS).index("paint"))
                self.set_mask("paint")
            elif name in ("foreground", "background", "edgeBrush"):
                self.inspector.switch_bg(2)
                if name == "edgeBrush" and self.doc.recipe.background["matte"] == "快速":
                    self.edit("精细判边", lambda r: r.background.update(matte="精细"))
                self.set_mask("alpha")
            elif name in ("removeAdd", "removeSub", "erasePick", "eraseReject"):
                self.inspector.switch(6)
                self.set_mask("erase")
                if name == "erasePick":
                    self.toast("点选待移除物体，再点「执行消除」")
            elif name in ("safeZone", "safeOff"):
                self.inspector.switch(6)
                self.set_mask("safe")
            elif name == "focusPoint":
                self.inspector.switch_bg(1)
                self.set_mask(None)
                self.toast("点击希望保持清晰的位置")
            elif name in ("skyAdd", "skySub"):
                self.inspector.switch_bg(3)
                self.set_mask("sky")
            elif name in ("protect", "unprotect"):
                self.set_mask("protect")
            elif self.mask:
                self.set_mask(None)
            if name == "clone":
                self.toast("先单击取样，再到目标区域涂抹。按 Alt 重新取样。")
            if name == "push":
                self.toast("拖动局部形状，松开鼠标后更新")
        elif self.mask:
            self.set_mask(None)
        self.refresh()

    def set_mask(self, name, rerender=True):
        if name == self.mask:
            return
        self.mask = name
        if self.frame:
            self.inspector.refresh()
            if rerender:
                self.schedule()

    def mark(self, stroke):
        if not self.frame or self.busy:
            return
        transform = Framing(self.frame.base.shape, self.doc.recipe.frame)
        stroke["points"] = [transform.point(*xy) for xy in stroke["points"]]
        if stroke["kind"] in ("linear", "radial"):
            a, b = stroke["points"][0], stroke["points"][-1]
            if np.linalg.norm(np.subtract(a, b)) < 0.012:
                return self.toast("请拖出一个稍长的渐变")
            if len(self.doc.recipe.gradients) >= 24:
                return self.toast("最多可添加 24 个渐变")
            self.use_tool("")
            self.inspector.land_index = len(self.doc.recipe.gradients)
            item = dict(
                kind=stroke["kind"],
                points=[a, b],
                invert=False,
                contrast=0,
                exposure=17,
                warm=0,
                sat=0,
                feather=80,
            )
            self.edit(BRUSHES[stroke["kind"]], lambda r: r.gradients.append(item))
            self.toast("已添加渐变 · 在风景面板下方调整强度")
            return
        if stroke["kind"] == "focusPoint":
            point = stroke["points"][0]
            self.use_tool("")
            self.edit(
                "手动对焦", lambda r: r.background.update(focus=point, depth=r.background["depth"] or 40)
            )
            return
        if stroke["kind"] in ("pick", "reject", "erasePick", "eraseReject"):
            stroke["points"] = stroke["points"][:1]
        stroke["radius"] = transform.radius(stroke["radius"])
        if "source" in stroke:
            stroke["source"] = transform.point(*stroke["source"])

        def fn(r):
            if stroke["kind"] in ("erasePick", "eraseReject", "removeAdd", "removeSub"):
                r.repair["active"] = False
            r.strokes.append(stroke)

        self.edit(BRUSHES[stroke["kind"]], fn)
        if stroke["kind"] == "remove" and stroke["radius"] > 0.068:
            self.toast("大范围消除可能补错背景，建议分次涂抹")

    def clear_marks(self):
        if self.tool in ("linear", "radial"):
            return self.use_tool("")
        kinds = {self.tool}
        for pair in (
            {"skyAdd", "skySub"},
            {"foreground", "background", "edgeBrush"},
            {"safeZone", "safeOff"},
            {"removeAdd", "removeSub", "erasePick", "eraseReject"},
            {"protect", "unprotect"},
            {"paint", "unpaint", "pick", "reject"},
        ):
            if self.tool in pair:
                kinds = pair

        def fn(r):
            r.strokes = [m for m in r.strokes if m["kind"] not in kinds]
            if "erasePick" in kinds:
                r.repair["active"] = False
            if "paint" in kinds:
                if r.selection_action == "抠出选区":
                    r.backdrop = Recipe().backdrop
                r.selection_action = "局部调色"

        self.edit("清除笔迹", fn)

    def pick_face(self, u, v):
        if not self.frame:
            return
        x, y = Framing(self.frame.base.shape, self.doc.recipe.frame).point(u, v)
        h, w = self.frame.base.shape[:2]
        faces = self.frame.scene.faces
        if not faces:
            return self.toast("未识别到可选的人脸")
        distances = [
            np.linalg.norm((f[1] - [x, y]) * [w, h]) / max(1, np.linalg.norm((f[10] - f[152]) * [w, h]))
            for f in faces
        ]
        idx = int(np.argmin(distances))
        if distances[idx] > 0.68:
            return self.toast("请点击人脸内部")
        self.inspector.switch(0)
        self.inspector.person_select(idx + 1)
        self.toast(f"已选人物 {idx + 1}")

    def proof(self):
        if not self.frame or self.busy or self.in_grid:
            return
        dlg = ProofDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def crop(self):
        if not self.frame or self.busy or self.in_grid:
            return
        self.use_tool("")
        dlg = CropDialog(self, self.frame, self.doc.recipe, self.frame.base)
        if dlg.exec():
            self.edit("构图与裁剪", lambda v: setattr(v, "frame", dlg.frame.copy()))

    def match(self):
        if not self.frame:
            return
        name, _ = QFileDialog.getOpenFileName(self, "选择参考图", "", FILTER)
        if not name:
            return
        self.status_text.setText("提取参考色彩…")
        self.job(partial(en.reference_file, name), partial(self.matched, self.load_id), 2)

    def matched(self, token, data, err):
        if token != self.load_id:
            return
        if err:
            self.status_text.setText("参考图读取失败")
            return self.warn(err)

        def fn(r):
            r.reference = data
            r.params.update(match=65, matchLum=85, matchColor=100)
            r.match_target = r.match_source = "all"

        self.edit("参考图追色", fn)

    def can_leave(self):
        if self.busy:
            self.toast("请等当前任务结束，或在进度框停止后续处理")
            return False
        if not self.dirty or not any(d.path not in DEMOS for d in self.photos):
            return True
        dialog = QMessageBox(self)
        dialog.setWindowTitle("保存项目")
        dialog.setText("是否保存工作区？")
        dialog.setInformativeText("保存后可继续调整。项目记录参数和原片位置，不复制照片。")
        yes = dialog.addButton("保存项目", QMessageBox.AcceptRole)
        skip = dialog.addButton("不保存", QMessageBox.DestructiveRole)
        dialog.addButton("取消", QMessageBox.RejectRole)
        dialog.setDefaultButton(yes)
        dialog.exec()
        if dialog.clickedButton() == yes:
            return self.save_project()
        return dialog.clickedButton() == skip

    def new_project(self):
        if not self.can_leave():
            return
        self.clear_work()

    def save_project(self, as_new=False):
        if self.busy or not self.photos:
            return False
        if self.doc.path in DEMOS:
            self.toast("示例图可保存预设，导入自己的照片后即可保存项目")
            return False
        name = self.project
        if not name or as_new:
            start = Path(self.doc.path).parent / "拾光修图.luma"
            name, _ = QFileDialog.getSaveFileName(self, "保存项目", str(start), "拾光项目 (*.luma)")
        if not name:
            return False
        try:
            self.project = store_project(name, self.photos, self.photos.index(self.doc))
        except Exception as ex:
            self.warn(str(ex))
            return False
        self.dirty = False
        self.setWindowTitle(self.project.stem + "  ·  " + TITLE)
        self.toast("项目已保存")
        return True

    def open_project(self, path=None, recovery=False):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "打开项目", "", "拾光项目 (*.luma)")
        if not path:
            return
        # A save in can_leave can change this very file. Never install a stale snapshot.
        if not self.can_leave():
            return
        try:
            photos, index = read_project(path)
        except Exception as exc:
            return self.warn("项目不能打开\n" + str(exc))
        self.clear_work()
        self.project = Path(path)
        self.setWindowTitle(self.project.stem + "  ·  " + TITLE)
        self.photos = photos
        self.films.refill(self.photos)
        self.thumbs_next = [p for i, p in enumerate(self.photos) if i != index and not p.error]
        self.load_thumbs()
        self.edit_from_grid(photos[index])
        if recovery:
            self.project = None
            self.dirty = True
            self.setWindowTitle("已恢复 · " + TITLE)
            self.toast("已恢复自动草稿，请用 Ctrl + S 另存项目")

    def relink(self):
        if self.doc is None or self.doc.path in DEMOS:
            return
        path, _ = QFileDialog.getOpenFileName(self, "重新选择同一张原片", "", FILTER)
        if not path:
            return
        self.doc.relink(path)
        self.dirty = True
        self.select(self.doc, reload=True)

    def samples(self):
        from gallery import SampleViewer

        if self.sample_view is None:
            self.sample_view = SampleViewer(self)
            self.sample_view.finished.connect(lambda *_: setattr(self, "sample_view", None))
        self.sample_view.show()
        self.sample_view.raise_()

    def close_samples(self):
        if self.sample_view is not None:
            self.sample_view.close()

    def open_directory(self):
        root = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(root)))

    def device_menu(self):
        try:
            found = adapters()
        except Exception:
            found = []
        choices = (
            [("auto", "自动选择 · 优先独显")]
            + [(str(i), f"{name}  ·  {mb} MB") for i, name, mb, _ in found]
            + [("cpu", "仅用 CPU")]
        )
        entries = [
            (("✓  " if code == runtime.mode else "     ") + name, partial(self.configure, code))
            for code, name in choices
        ]
        entries.extend([None, ("查看本机处理详情", self.device_info, "cpu")])
        menu(self, entries).exec(self.inspector.status.mapToGlobal(QPoint(0, 0)))

    def configure(self, code):
        if self.busy or self.running or self.phone_busy():
            return self.toast("当前照片处理完后可以切换设备")
        runtime.configure(code)
        self.settings.setValue("device", code)
        self.frames.clear()
        if self.doc:
            self.select(self.doc, reload=True)

    def device_info(self):
        names = {
            "portrait_blend": "皮肤光影",
            "spot_map": "瑕疵检测",
            "spot_fill": "局部修补",
            "modnet": "人像抠图",
            "look": "自动光色",
            "upscale": "图像放大",
            "erase": "智能消除",
            "skyseg": "天空识别",
            "scenery": "风景分区",
            "depth": "景深估计",
            "parsing": "面部遮挡",
            "vitmatte": "精细判边",
            "lama_fast": "大范围修补",
        }
        lines = []
        for k, title in names.items():
            provider = runtime.providers.get(k)
            lines.append(
                f"{title}    "
                + ("按需加载" if not provider else "DirectML" if provider.startswith("Dml") else "CPU")
            )
        lines.append("面部关键点、身体姿态与调色    CPU")
        notes = list(runtime.errors.copy().values())
        if self.frame:
            notes += self.frame.scene.notes
        if notes:
            lines.extend(["", "部分功能提示", *notes])
        title = runtime.device[1] if runtime.device else "本机 CPU"
        QMessageBox.information(self, "处理设备", title + "\n\n" + "\n".join(lines)[:1200])

    def help(self):
        d = QDialog(self)
        d.setWindowTitle("拾光 4.0 · 使用帮助")
        d.resize(640, 560)
        v = QVBoxLayout(d)
        text = QTextBrowser()
        text.setOpenExternalLinks(False)
        source = (
            Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
        ) / "使用说明.md"
        if not source.exists():
            source = ASSETS.parent / "docs" / "使用说明.md"
        if source.exists():
            text.setMarkdown(source.read_text(encoding="utf-8-sig"))
        else:
            text.setPlainText("拖入照片自动精修。空格看原图，C 对比，Ctrl + E 导出，Ctrl + S 保存项目。")
        v.addWidget(text)
        v.addWidget(button("关闭", style="secondary", on=d.accept))
        d.exec()

    def closeEvent(self, e):
        if self.prism is not None:
            e.ignore()
            if not self.preparing:
                self.prism.leave()
            return
        if not self.can_leave():
            e.ignore()
            return
        if self.phone_panel:
            self.phone_panel.stop()
            if self.phone_busy():
                self.toast("正在结束手机修图，完成后可以退出")
                e.ignore()
                return
        self.dirty = False
        self.closing = True
        self.idle_cleanup.stop()
        self.close_samples()
        self.delay.stop()
        QApplication.instance().removeEventFilter(self)
        self.pool.clear()
        self.pool.waitForDone()
        en.close()
        e.accept()


def main():
    import multiprocessing

    multiprocessing.freeze_support()
    from prism_host import register

    register()
    app = QApplication(sys.argv)
    install_style(app)
    if len(sys.argv) == 3 and sys.argv[1] == "--check-phone":
        from verify_phone import run

        return run(app, sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] in ("--check-local", "--check-native"):
        from diagnose import exercise

        return exercise(app, sys.argv[2], sys.argv[1] == "--check-local")

    def failure(t, v, tb):
        if sys.stderr:
            traceback.print_exception(t, v, tb)
        QMessageBox.critical(None, "拾光 4.0", str(v)[:500])

    sys.excepthook = failure
    w = Studio(sys.argv[1:])
    w.showMaximized()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
