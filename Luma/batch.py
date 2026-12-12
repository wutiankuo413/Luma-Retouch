"""A cancellable, single-image-at-a-time queue for laptop GPUs."""

from collections import deque
from copy import deepcopy
from functools import partial

import engine as en
from dialogs import ExportDialog, SyncDialog
from geometry import auto_id
from pixels import fit
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QProgressDialog
from recipe import (
    BG_GROUPS,
    BODY_GROUPS,
    COLOUR_KEYS,
    DR_KEYS,
    FACE_KEYS,
    ID_SIZES,
    keys,
)
from theme import image
from workspace import pick_best


def transfer(target, source, parts, frame):
    new = target.clone()
    if "face" in parts:
        new.persons.clear()
        new.params.update({k: source.params[k] for k in FACE_KEYS})
    if "body" in parts:
        new.params.update({k: source.params[k] for k in keys(BODY_GROUPS)})
    if "color" in parts:
        new.params.update(
            {
                k: source.params[k]
                for k in COLOUR_KEYS + DR_KEYS + ("lut", "match", "matchLum", "matchColor", "aiColor")
            }
        )
        new.landscape = source.landscape.copy()
        new.working = source.working
        new.delivery = source.delivery
        new.intent = source.intent
        new.bpc = source.bpc
        new.reference = source.reference
        new.match_source = source.match_source
        new.match_target = source.match_target
        new.curves = deepcopy(source.curves)
        new.lut_file = source.lut_file
    if "harmony" in parts:
        new.reference = source.reference
        new.match_source = new.match_target = "all"
        new.params.update(match=60, matchLum=75, matchColor=92)
    if "face" in parts and "body" in parts and "color" in parts:
        new.intensity = source.intensity
    if "local" in parts:
        painted = new.local.get("paint")
        new.local = {k: v.copy() for k, v in source.local.items() if k != "paint"}
        if painted:
            new.local["paint"] = painted
        new.params.update({k: source.params[k] for k in keys(BG_GROUPS[:1])})
    if "back" in parts:
        new.backdrop = source.backdrop.copy()
        new.background = source.background.copy()
        new.background["focus"] = None
        if new.background["isolate"] == "调色选区":
            new.background["isolate"] = "人像"
        new.params.update({k: source.params[k] for k in keys(BG_GROUPS[1:])})
    if "frame" in parts:
        ratio = source.frame["ratio"]
        new.frame = source.frame.copy()
        if ratio in ID_SIZES:
            new.frame = auto_id(new.frame, frame.scene, frame.base.shape, ratio)
        else:
            new.frame.update(x=0.5, y=0.5)
    return new


def inspect_item(doc, recipe, action, profile, source, parts, preferences=None):
    if doc.version and en.stamp(doc.path) != doc.version:
        raise ValueError("原片已变动，请重新关联")
    frame = en.open_frame(doc.path, preferences)
    info = frame.auto
    if action == "选片":
        return info, frame.version, None, None
    prior = recipe if recipe else info.recipe(doc.profile)
    if action == "智修":
        new = info.recipe(profile)
        new.frame = prior.frame.copy()
        new.params.update({k: prior.params[k] for k in DR_KEYS})
        new.strokes = list(prior.strokes)
        new.gradients = deepcopy(prior.gradients)
        new.warp_guard = prior.warp_guard
        new.keep_alpha = prior.keep_alpha
        new.backdrop = prior.backdrop.copy()
        new.working, new.delivery, new.intent, new.bpc = (
            prior.working,
            prior.delivery,
            prior.intent,
            prior.bpc,
        )
        new.background = prior.background.copy()
        new.repair = prior.repair.copy()
        new.selection_action = prior.selection_action
    else:
        new = transfer(prior, source, parts, frame)
    # Small proof from the same pipeline so the filmstrip reflects actual changes.
    frame.scene.ensure(frame.base, masks=bool(frame.scene.faces), beauty=bool(frame.scene.faces))
    frame.base = fit(frame.base, 540)
    _, small = en.preview(frame, new)
    return info, frame.version, new, image(fit(small, 310))


class Batch:
    def scopes(self, mode):
        selected = self.selected()
        if self.in_grid and not selected:
            return {}
        all_photos = self.photos
        items = {}

        def add(name, docs):
            if not docs:
                return
            if mode == "同步":
                docs = [d for d in docs if d is not self.doc]
            if docs:
                items[f"{name}（{len(docs)} 张）"] = docs

        if mode == "导出" and not self.in_grid and len(selected) <= 1:
            add("当前照片" if not selected or selected[0] is self.doc else "已选照片", selected or [self.doc])
        if len(selected) > 1 or self.in_grid:
            add("已选照片", selected)
        if mode != "导出" or len(all_photos) > 1:
            add("其余全部" if mode == "同步" else "全部照片", all_photos)
        if self.in_grid and not items:
            return {}
        if len(all_photos) > 1:
            add("精选照片", [d for d in all_photos if d.flag == 1])
            if any(d.flag == -1 for d in all_photos):
                add("排除淘汰", [d for d in all_photos if d.flag >= 0])
            add("三星以上", [d for d in all_photos if d.rating >= 3])
        return items

    def batch_auto(self):
        if self.busy or not self.photos:
            return
        scopes = self.scopes("智修")
        if not scopes:
            return self.toast("请先选中要处理的照片")
        dlg = SyncDialog(self, scopes, True)
        if not dlg.exec():
            return
        self.begin("智修", scopes[dlg.scope.currentText()], profile=dlg.mode.currentText())

    def sync(self):
        if self.busy or not self.frame or not self.doc.recipe:
            return
        scopes = self.scopes("同步")
        if not scopes:
            return self.toast("请先导入多张照片")
        dlg = SyncDialog(self, scopes)
        if dlg.exec():
            selected = scopes[dlg.scope.currentText()]
            parts = {k for k, b in dlg.parts.items() if b.isChecked()}
            recipe = self.doc.recipe.clone()
            if "harmony" in parts:
                self.toast("正在分析当前成片的肤色与环境色…")

                def ready(result, err, token=self.load_id):
                    if token != self.load_id or self.busy:
                        return
                    if err:
                        return self.warn(err)
                    recipe.reference = result
                    self.begin("同步", selected, source=recipe, parts=parts)

                self.job(partial(en.series_reference, self.frame, recipe), ready, 3)
            else:
                self.begin("同步", selected, source=recipe, parts=parts)

    def analyse_set(self):
        if self.busy or not self.photos:
            return
        self.begin("选片", list(self.photos))

    def export_dialog(self):
        if self.busy or not self.photos:
            return
        options = self.scopes("导出")
        if not options:
            return self.toast("先在图库中选择照片")
        transparent = bool(self.doc.recipe and self.doc.recipe.backdrop["kind"] == "透明抠图")
        transparent = transparent or bool(
            self.frame and self.frame.source is not None and self.frame.source.alpha is not None
        )
        dlg = ExportDialog(self, options, self.settings.value("folder", ""), transparent)
        if not dlg.exec():
            return
        self.settings.setValue("folder", dlg.folder)
        self.begin("导出", dlg.selected(), opts=dlg.opts, folder=dlg.folder)

    def begin(self, action, docs, *, profile="智能自然", source=None, parts=None, opts=None, folder=None):
        if self.busy or not docs:
            return
        self.action = action
        self.busy = True
        self.queue = deque(docs)
        self.batch_args = (profile, source, parts, self.taste.snapshot())
        self.opts = opts
        self.batch_folder = folder
        self.errors = []
        self.warnings = []
        self.outputs = []
        self.done_count = 0
        self.stopped = False
        self.progress = QProgressDialog("准备中…", "完成当前项后停止", 0, len(self.queue), self)
        self.progress.setWindowTitle("拾光 · " + action)
        self.progress.setWindowModality(Qt.WindowModal)
        self.progress.setMinimumWidth(390)
        self.progress.setMinimumDuration(0)
        self.progress.setAutoClose(False)
        self.progress.setAutoReset(False)
        self.progress.canceled.connect(self.stop_batch)
        self.progress.show()
        self.next_item()

    def stop_batch(self):
        self.stopped = True
        self.toast("正在完成当前照片")

    def next_item(self):
        if not self.queue or self.stopped:
            self.finish_batch()
            return
        doc = self.queue.popleft()
        self.progress.setValue(self.done_count)
        self.progress.setLabelText(
            f"{self.action}  {self.done_count + 1} / {self.progress.maximum()}     {doc.path.name[:42]}"
        )
        recipe = doc.recipe.clone() if doc.recipe is not None else None
        if self.action == "导出":
            scene = self.frame.scene if self.frame is not None and doc is self.doc else None
            fn = partial(
                en.export,
                doc.path,
                self.batch_folder,
                self.opts,
                recipe,
                scene,
                doc.version,
                doc.profile,
                lambda: self.stopped,
                report=True,
                preferences=self.batch_args[-1],
            )
        else:
            fn = partial(inspect_item, doc, recipe, self.action, *self.batch_args)
        self.job(fn, partial(self.complete_item, doc), 3)

    def complete_item(self, doc, result, err):
        self.done_count += 1
        if err:
            self.errors.append(f"{doc.path.name}  ·  {err}")
        elif self.action == "导出":
            doc.exported = True
            self.dirty = True
            self.outputs.append(result.path)
            if result.notes:
                self.warnings.append(doc.path.name + " · " + " / ".join(result.notes))
        else:
            info, version, new, thumb = result
            doc.auto = info if doc is self.doc else info.brief()
            doc.version = version
            if new is not None:
                doc.start(self.action + " · " + self.batch_args[0] if self.action == "智修" else "同步参数")
                if self.action == "智修":
                    doc.profile = info.best if self.batch_args[0] == "自动推荐" else self.batch_args[0]
                    doc.label = "智修 · " + doc.profile
                doc.recipe = new
                doc.thumb = thumb
                doc.previewed = True
                self.dirty = True
        self.update_item(doc)
        QTimer.singleShot(0, self.next_item)

    def finish_batch(self):
        self.progress.hide()
        self.progress.deleteLater()
        self.busy = False
        count = self.done_count - len(self.errors)
        if self.action == "选片":
            candidates = pick_best(self.photos)
            self.library.refresh()
            self.library.table.clearSelection()
            for d in candidates:
                it = self.library.table.mapping.get(d)
                if it:
                    it.setSelected(True)
            self.library.summary()
            self.library.message.setText(f"推荐 {len(candidates)} 张  ·  相似或异常需复核  ·  未删除照片")
        elif self.action in ("同步", "智修"):
            if self.in_grid:
                self.library.refresh()
            if self.frame is not None:
                self.refresh()
                self.schedule()
        suffix = "，已停止" if self.stopped else ""
        message = f"{self.action}完成 {count} 张{suffix}"
        if self.warnings:
            message += f"\n其中 {len(self.warnings)} 张有功能降级，请复核。\n" + "\n".join(self.warnings[:4])
        if self.errors:
            message += f"\n失败 {len(self.errors)} 张\n" + "\n".join(self.errors[:5])
        if self.action != "导出" and not self.errors:
            if self.action != "选片":
                self.toast(message)
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("拾光 · " + self.action)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText(message + (f"\n{self.batch_folder}" if self.batch_folder else ""))
        if self.errors or self.warnings:
            dialog.setDetailedText("\n".join(self.errors + self.warnings))
        folder_btn = dialog.addButton("打开文件夹", QMessageBox.AcceptRole) if self.batch_folder else None
        dialog.addButton("关闭", QMessageBox.RejectRole)
        dialog.exec()
        if folder_btn and dialog.clickedButton() == folder_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.batch_folder)))
