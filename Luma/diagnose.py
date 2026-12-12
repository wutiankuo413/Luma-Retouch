"""Local integration probe, only available through the explicit executable switch."""

import sys
import json
import traceback
import time
import tempfile
from pathlib import Path
from PySide6.QtCore import Qt, QSettings, QEvent


def exercise(app, folder, bridge=True):
    from app import Studio, LAKE, DEMO
    from workspace import validate, read_project
    from recipe import Recipe
    from commands import execute
    from prism_styles import translate
    from PIL import Image
    import numpy as np

    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    report = folder / "inspection.txt"

    def write(*msg):
        with report.open("a", encoding="utf8") as f:
            print(*msg, file=f)

    errors = []

    def trace(*args):
        write("".join(traceback.format_exception(*args)))
        errors.append(str(args[1]))

    sys.excepthook = trace
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        root = Path(d)
        try:

            class TestStudio(Studio):
                def show(self):
                    self.setAttribute(Qt.WA_DontShowOnScreen)
                    super().show()

                def warn(self, msg):
                    errors.append(str(msg))

                def choose_transfer(self, kind, stem):
                    return root / "成片.png"

            ui = TestStudio(settings=QSettings(str(root / "prefs.ini"), QSettings.IniFormat))
            ui.resize(1450, 910)

            def wait(cond=lambda: True):
                t = time.monotonic()
                count = 0
                while time.monotonic() - t < 125:
                    app.sendPostedEvents(None, QEvent.DeferredDelete)
                    app.processEvents()
                    if errors:
                        raise RuntimeError(errors)
                    if cond() and not (
                        ui.running
                        or ui.busy
                        or ui.pool.activeThreadCount()
                        or ui.delay.isActive()
                        or ui.preparing
                    ):
                        count += 1
                    else:
                        count = 0
                    if count > 5:
                        return
                    time.sleep(0.025)
                raise TimeoutError(str(errors))

            wait()

            def blank():
                assert not ui.photos and ui.doc is ui.frame is ui.project is None
                assert ui.pages.currentWidget() is ui.blank and not ui.in_grid
                assert not ui.save_button.isEnabled() and not ui.sync_button.isEnabled()
                assert not ui.dirty and ui.films.count() == 0 and not ui.tool and ui.mask is None

            blank()
            ui.grab().save(str(folder / "empty.png"))
            ui.switch_page(1)
            blank()
            ui.demo(DEMO)
            ui.new_project()
            wait()
            blank()
            ui.demo(LAKE)
            wait()
            ui.switch_page(1)
            ui.new_project()
            blank()
            write("空白启动、样片加载中重置、图库新建 OK")
            ui.import_paths([LAKE])
            wait()
            auto = ui.frame.auto
            write("景物", auto.scene, auto.best, auto.scores, ui.inspector.stack.currentIndex())
            assert ui.inspector.stack.currentIndex() == 7 and auto.terrain and len(auto.scores) == 4
            ui.grab().save(str(folder / "landscape.png"))
            if not bridge:
                current = ui.doc.recipe.to_dict()
                ui.sidebar.fix_exposure.click()
                wait()
                assert ui.doc.recipe.params["drRoll"] or ui.doc.recipe.params["drLift"]
                assert ui.inspector.stack.currentIndex() == 3
                ui.grab().save(str(folder / "balance.png"))
                ui.inspector.light_warning.click()
                wait()
                assert ui.mask == "exposureLimits"
                ui.inspector.light_warning.click()
                ui.history()
                wait()
                assert current == ui.doc.recipe.to_dict()
                write("曝光修复、标记与撤销 OK")
            ui.sidebar.choose("金色日落")
            ui.sidebar.remember()
            assert ui.taste.entries[auto.category]["金色日落"] == 1
            ui.inspector.land("晴空湖蓝")
            assert ui.doc.recipe.landscape["water"] == 60
            ui.use_tool("linear")
            ui.mark({"kind": "linear", "points": [[0.32, 0.02], [0.32, 0.47]]})
            ui.inspector.gradient_edit("exposure", -22)
            ui.inspector.gradient_mask()
            wait()
            assert ui.doc.recipe.gradients[0]["exposure"] == -22
            ui.inspector.gradient_mask()
            ui.auto_one()
            assert len(ui.doc.recipe.gradients) == 1
            recipe = validate(Recipe.restore(ui.doc.recipe.to_dict()))
            a, done, skip = execute("晴空湖蓝，背景黑白，天空层次 38，背景暗角 25", ui.frame, recipe)
            assert (
                not skip
                and len(done) == 4
                and a.landscape["terrain_sky"] == 38
                and a.background["falloff"] == 25
                and a.background["style"] == "人物留彩"
            )
            assert (
                translate(dict(style={"film": "海盐", "hsl": {"red": {"h": -40}}}, face={"smooth": 25}))[
                    "params"
                ]["h_r"]
                == -40
            )
            write("风景、渐变、偏好、指令与配方通过")
            ui.demo(DEMO)
            wait()
            assert len(ui.frame.scene.faces) == 1
            ui.sidebar.choose("精致人像")
            wait()
            color_before = ui.doc.recipe.params["warm"], ui.doc.recipe.params["exposure"]
            ui.sidebar.enhance_btn.click()
            wait()
            assert (ui.doc.recipe.params["warm"], ui.doc.recipe.params["exposure"]) == color_before
            assert ui.doc.recipe.params["refine"] > 50
            from dialogs import ProofDialog

            dlg = ProofDialog(ui, face_only=True)
            dlg.setAttribute(Qt.WA_DontShowOnScreen)
            dlg.show()
            wait(lambda: dlg.done_reading)
            dlg.grab().save(str(folder / "face-compare.png"))
            dlg.reject()
            ui.grab().save(str(folder / "portrait.png"))
            write("人像", ui.frame.auto.scores, ui.frame.scene.notes)
            ui.reset()
            wait()
            if bridge:
                ui.samples()
                viewer = ui.sample_view
                ready = []
                viewer.view.loadFinished.connect(lambda ok: ready.append(ok))
                wait(lambda: bool(ready))
                assert ready[0]
                results = []
                viewer.view.page().runJavaScript(
                    "select(4);zoom('wall');position(36);JSON.stringify([options.length,selected,split,document.querySelector('#source').naturalWidth])",
                    results.append,
                )
                wait(lambda: bool(results))
                write("样片室", results)
                assert json.loads(results[0])[:3] == [9, 4, 36]
                start = time.monotonic()
                wait(lambda: time.monotonic() - start > 0.7)
                viewer.grab().save(str(folder / "gallery.png"))
                viewer.close()
                events = []
                ui.open_prism("面部重塑")

                def observe(k, v):
                    write("Prism", k, v[:240])
                    events.append((k, v))
                    if k == "error":
                        errors.append(v)

                ws = ui.prism
                ws.state.connect(observe)
                wait(lambda: any(k == "loaded" for k, v in events))
                data = json.loads(next(v for k, v in events if k == "loaded"))
                assert data["faces"] == 1 and not data["failed"]
                start = time.monotonic()
                wait(lambda: time.monotonic() - start > 1.35)
                ui.grab().save(str(folder / "prism.png"))
                ws.link.command.emit("recipe")
                wait(lambda: any(k == "recipe" for k, v in events))
                ws.link.command.emit("send")
                wait(lambda: ui.prism is None and ui.doc.path == root / "成片.png")
                assert ui.doc.label == "棱光成片" and ui.doc.recipe.params == Recipe().params
                with Image.open(DEMO) as x, Image.open(ui.doc.path) as y:
                    error = np.mean(
                        np.abs(np.array(x.convert("RGB"), np.float32) - np.asarray(y.convert("RGB")))
                    )
                    write("回传差", float(error), y.size)
                    assert error < 1 and x.size == y.size
            else:
                from shutil import copyfile

                ui.import_paths([copyfile(LAKE, root / "外部.png")])
                wait()
            ui.edit("草稿", lambda r: r.params.update(exposure=16))
            wait(lambda: ui.draft_file.exists() and not ui.recovery_timer.isActive())
            documents, i = read_project(ui.draft_file)
            assert documents[i].recipe.params["exposure"] == 16
            ui.dirty = False
            assert not ui.draft_file.exists()
            from unittest.mock import patch
            from PySide6.QtWidgets import QMessageBox

            photo = ui.doc.path
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                ui.remove()
            wait()
            blank()
            assert photo.exists()
            write("最后一张移出后回到空白页 OK")
            ui.close()
            app.processEvents()
            write("自动恢复通过 · OK")
            return 0
        except BaseException:
            trace(*sys.exc_info())
            if "ui" in locals():
                ui.dirty = False
                ui.pool.waitForDone()
            return 1
