"""Per-user local suggestions, crash recovery and the native Prism handoff."""

import json
from pathlib import Path
from uuid import uuid4
from functools import partial

from PySide6.QtCore import QStandardPaths, QTimer, QSettings
from PySide6.QtWidgets import QFileDialog
import engine
from photoio import Output
from workspace import store_project


class Taste:
    def __init__(self, settings):
        self.settings = settings
        try:
            obj = json.loads(str(settings.value("taste4", "{}")))
            self.entries = {k: {m: max(0, min(3, int(v))) for m, v in d.items()} for k, d in obj.items()}
        except (AttributeError, TypeError, ValueError):
            self.entries = {}

    def snapshot(self):
        return {k: d.copy() for k, d in self.entries.items()}

    def prefer(self, auto, name):
        d = self.entries.setdefault(auto.category, {})
        d[name] = min(3, d.get(name, 0) + 1)
        self.commit(auto)

    def commit(self, auto):
        self.settings.setValue("taste4", json.dumps(self.entries, ensure_ascii=False))
        auto.rank(self.entries)


class Desktop:
    def init_local(self):
        self.prism = None
        self.preparing = False
        self.taste = Taste(self.settings)
        self.local = (
            Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)) / "LumaStudio" / "Luma4"
        )
        if self.settings.format() == QSettings.IniFormat:
            self.local = Path(self.settings.fileName()).parent / "Luma4"
        self.drafts = self.local / "Recovery"
        self.draft_file = self.drafts / (uuid4().hex + ".luma")
        self.recovery_timer = QTimer(self, singleShot=True, interval=1550)
        self.recovery_timer.timeout.connect(self.write_draft)
        self._dirty = False
        self.draft_warned = False

    @property
    def dirty(self):
        return self._dirty

    @dirty.setter
    def dirty(self, value):
        self._dirty = value
        if value:
            self.recovery_timer.start()
        else:
            self.recovery_timer.stop()
            try:
                self.draft_file.unlink(missing_ok=True)
            except OSError:
                pass

    def write_draft(self):
        if not self.dirty or not self.photos or self.doc not in self.photos or self.doc.path in self.demos:
            return
        try:
            self.drafts.mkdir(exist_ok=True, parents=True)
            store_project(self.draft_file, self.photos, self.photos.index(self.doc))
            self.draft_warned = False
        except Exception as ex:
            if not self.draft_warned:
                self.toast("自动草稿未保存 · " + str(ex)[:36])
            self.draft_warned = True

    def find_drafts(self):
        try:
            return sorted(
                [p for p in self.drafts.glob("*.luma") if p != self.draft_file],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return []

    def recover(self):
        from datetime import datetime
        from PySide6.QtWidgets import QInputDialog

        files = self.find_drafts()
        if not files:
            return self.toast("没有发现其他未正常关闭的项目")
        choices = []
        for num, p in enumerate(files, 1):
            try:
                obj = json.loads(p.read_text("utf8"))
                desc = Path(obj["photos"][obj["index"]]["original"]).name
                date = datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M")
                choices.append(f"{num}.  {date}  ·  {desc}  ·  {len(obj['photos'])} 张")
            except Exception:
                choices.append(f"{num}.  无法读取草稿")
        selected, ok = QInputDialog.getItem(
            self, "恢复自动草稿", "选择上次意外中断的项目，恢复后请另存", choices, 0, False
        )
        if ok:
            self.open_project(files[choices.index(selected)], recovery=True)

    def choose_transfer(self, kind, stem):
        dest = Path(QStandardPaths.writableLocation(QStandardPaths.PicturesLocation))
        if self.doc and self.doc.path not in self.demos:
            dest = self.doc.path.parent
        returning = kind == "return"
        suffix = "png" if returning else kind
        name = stem + ("_棱光" if returning else "") + "." + suffix
        path, _ = QFileDialog.getSaveFileName(
            self,
            "回到图库 · 保存精修副本" if returning else "导出棱光文件",
            str(dest / name),
            f"{suffix.upper()} (*.{suffix})",
            options=QFileDialog.DontConfirmOverwrite,
        )
        if not path:
            return
        result = Path(path).with_suffix("." + suffix)
        i = 1
        while result.exists():
            result = Path(path).with_name(Path(path).stem + f"_{i}." + suffix)
            i += 1
        return result

    def download_prism(self, item):
        name = Path(item.suggestedFileName())
        ext = name.suffix.lower().lstrip(".")
        if ext not in ("png", "jpg", "webp", "zip", "json"):
            return item.cancel()
        path = self.choose_transfer(ext, name.stem)
        if not path:
            return item.cancel()
        item.setDownloadDirectory(str(path.parent))
        item.setDownloadFileName(path.name)
        item.accept()

    def open_prism(self, tool="", home=False):
        if self.busy or self.prism or self.preparing:
            return
        if self.in_grid and not home:
            docs = self.selected()
            if len(docs) != 1 or docs[0] is not self.doc:
                return self.toast("先双击一张照片打开精修，再送到棱光")
        if not home and self.frame is None:
            return self.toast("请等当前照片载入" if self.doc else "请先导入照片，或按 F4 打开棱光首页")
        try:
            from prism_host import WebTools

            ws = WebTools(self.local / "Prism", self.choose_transfer, self.download_prism, self)
        except Exception as ex:
            return self.warn("无法启动棱光组件\n" + str(ex))
        self.prism = ws
        self.write_draft()
        self.surfaces.addWidget(ws)
        self.surfaces.setCurrentWidget(ws)
        self.setAcceptDrops(False)
        for q in self.commands:
            q.setEnabled(False)
        ws.finished.connect(self.back_from_prism)
        ws.state.connect(self.prism_message)
        if home:
            return
        self.preparing = True
        d = self.doc
        self.canvas.set_original(False)
        recipe = d.recipe.clone()
        opts = Output("png", space="srgb", suffix="", transparent=recipe.backdrop["kind"] == "透明抠图")
        ws.setEnabled(False)
        ws.message.setText("正在准备原尺寸成片，请稍候…")

        def prepared(result, error):
            self.preparing = False
            ws.setEnabled(True)
            if error:
                self.back_from_prism(None)
                return self.warn("无法传送当前照片\n" + error)
            ws.load(result, d.path.stem + ".png", tool)

        self.job(
            partial(engine.export, d.path, Path(ws.temp.name), opts, recipe, self.frame.scene, d.version),
            prepared,
            5,
        )

    def prism_message(self, kind, value):
        if kind == "recipe":
            try:
                n = self.sidebar.import_prism([json.loads(value)])
                self.prism.message.setText(f"已转入 {n} 个近似预设 · 在拾光「我的」中使用")
            except Exception as ex:
                self.prism.message.setText("未能转入预设 · " + str(ex)[:26])

    def back_from_prism(self, path):
        if not self.prism or self.preparing:
            return
        ws = self.prism
        self.prism = None
        self.surfaces.setCurrentIndex(0)
        self.surfaces.removeWidget(ws)
        ws.shutdown()
        ws.deleteLater()
        self.setAcceptDrops(True)
        for q in self.commands:
            q.setEnabled(True)
        if path:
            self.switch_page(0)
            self.import_paths([path], neutral=True)
            self.toast("已加入图库 · " + path.name + " · 已保留原片")

    def demo(self, path):
        if not self.can_leave():
            return
        self.clear_work()
        self.import_paths([path])
        self.edit_from_grid(self.doc)
