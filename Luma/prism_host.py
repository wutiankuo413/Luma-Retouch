"""Embedded Qt WebEngine workspace for the user's Prism 0.8 sources.

Only files from the bundled asset list and the explicit current-image transfer
can be read through the custom scheme. This page needs no HTTP service.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from functools import partial
from PySide6.QtCore import Qt, QObject, Signal, Slot, QUrl, QFile, QIODevice, QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QApplication
from PySide6.QtWebEngineCore import (
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
    QWebEngineUrlRequestJob,
    QWebEngineProfile,
    QWebEnginePage,
    QWebEngineUrlRequestInterceptor,
    QWebEngineSettings,
)
from PySide6.QtWebChannel import QWebChannel

SCHEME = b"lumaprism"
ORIGIN = "lumaprism://editor/"
ROOT = Path(__file__).resolve().parent / "prism"
MIMES = {
    ".js": "application/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".wasm": "application/wasm",
    ".task": "application/octet-stream",
    ".tflite": "application/octet-stream",
    ".onnx": "application/octet-stream",
}


def register():
    if QWebEngineUrlScheme.schemeByName(SCHEME).name():
        return
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    scheme = QWebEngineUrlScheme(SCHEME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    F = QWebEngineUrlScheme.Flag
    scheme.setFlags(F.SecureScheme | F.CorsEnabled | F.FetchApiAllowed | F.ServiceWorkersAllowed)
    QWebEngineUrlScheme.registerScheme(scheme)


class Offline(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, request):
        url = request.requestUrl()
        if url.scheme() not in ("data", "blob", "about") and not (
            url.scheme() == "lumaprism" and url.host() == "editor"
        ):
            request.block(True)


class Resource(QWebEngineUrlSchemeHandler):
    def __init__(self, parent):
        super().__init__(parent)
        self.files = {p.relative_to(ROOT).as_posix(): p for p in ROOT.rglob("*") if p.suffix.lower() in MIMES}
        self.transfers = {}

    def requestStarted(self, job):
        u = job.requestUrl()
        name = u.path().lstrip("/")
        err = QWebEngineUrlRequestJob.Error
        if u.host() != "editor" or job.requestMethod() != b"GET":
            job.fail(err.RequestDenied)
            return
        if name == "luma-channel.js":
            path = ":/qtwebchannel/qwebchannel.js"
        elif name in self.files:
            path = str(self.files[name])
        elif name in self.transfers:
            path = str(self.transfers[name])
        else:
            job.fail(err.UrlNotFound)
            return
        f = QFile(path, job)
        if not f.open(QIODevice.ReadOnly):
            job.fail(err.UrlNotFound)
            return
        job.reply(MIMES[Path(name).suffix].encode(), f)


class Link(QObject):
    openPhoto = Signal(str, str, str)
    command = Signal(str)
    event = Signal(str, str)

    def __init__(self, parent, choose):
        super().__init__(parent)
        self.choose = choose
        self.output = None
        self.file = None
        self.staging = None

    @Slot(str, str)
    def feedback(self, kind, value):
        self.event.emit(kind, value[:80000])

    @Slot(str, str, int, result=bool)
    def begin(self, kind, name, length):
        if (
            self.file
            or kind not in ("return", "jpg", "png", "webp", "json", "zip")
            or not 0 < length < 2147483647
        ):
            return False
        stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)[:110].strip(". ") or "棱光"
        self.target = self.choose(kind, stem)
        if self.target is None:
            return False
        try:
            self.kind = kind
            self.length = length
            self.staging = tempfile.NamedTemporaryFile(
                mode="wb", dir=self.target.parent, prefix=".prism-", suffix=".tmp", delete=False
            )
            self.file = self.staging
            return True
        except OSError as e:
            self.feedback("error", str(e))
            return False

    @Slot(str, result=bool)
    def append(self, encoded):
        if not self.file or len(encoded) > 560000:
            return False
        try:
            data = base64.b64decode(encoded, validate=True)
            if self.file.tell() + len(data) > self.length:
                return False
            self.file.write(data)
            return True
        except (OSError, ValueError):
            self.abort()
            return False

    @Slot(result=bool)
    def finish(self):
        if not self.file:
            return False
        try:
            if self.file.tell() != self.length:
                raise ValueError("文件长度不一致")
            self.file.close()
            tmp = Path(self.file.name)
            if self.kind == "return":
                from PIL import Image

                with Image.open(tmp) as pic:
                    if pic.format != "PNG":
                        raise ValueError("回传的照片格式不正确")
                    pic.verify()
            # The destination is never overwritten, even for two simultaneous saves.
            dest = self.target
            for i in range(10000):
                trial = dest if not i else dest.with_name(dest.stem + "_" + str(i) + dest.suffix)
                try:
                    if os.name == "nt":
                        tmp.rename(trial)
                    else:
                        os.link(tmp, trial)
                except FileExistsError:
                    continue
                self.output = trial
                return True
            raise OSError("同名照片太多")
        except (OSError, ValueError) as e:
            self.feedback("error", str(e))
            return False
        finally:
            self.abort()

    @Slot()
    def abort(self):
        if self.file:
            self.file.close()
            Path(self.file.name).unlink(missing_ok=True)
            self.file = None
            self.staging = None


class EditorPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, nav, isMainFrame):
        return url.toString() == ORIGIN + "index.html" or url.toString() == "about:blank"

    def javaScriptConsoleMessage(self, level, message, line, source):
        import sys

        if sys.stderr and level != QWebEnginePage.JavaScriptConsoleMessageLevel.InfoMessageLevel:
            print("Prism", source[-42:], line, message[:300], file=sys.stderr)


class WebTools(QWidget):
    finished = Signal(object)
    state = Signal(str, str)

    def __init__(self, app_root, choose, save_download, parent=None):
        super().__init__(parent)
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from theme import box, label, button, menu_button

        self.output_dir = app_root
        self.temp = tempfile.TemporaryDirectory(prefix="luma-prism-", ignore_cleanup_errors=True)
        self.profile = QWebEngineProfile("Prism08", self)
        self.profile.setPersistentStoragePath(str(app_root / "data"))
        self.profile.setCachePath(str(app_root / "cache"))
        self.profile.setHttpCacheType(QWebEngineProfile.NoCache)
        self.profile.downloadRequested.connect(save_download)
        self.resources = Resource(self.profile)
        self.profile.installUrlSchemeHandler(SCHEME, self.resources)
        self.policy = Offline(self.profile)
        self.profile.setUrlRequestInterceptor(self.policy)
        self.link = Link(self, choose)
        self.link.event.connect(self.update_state)
        self.page = EditorPage(self.profile, self)
        self.channel = QWebChannel(self.page)
        self.channel.registerObject("studio", self.link)
        self.page.setWebChannel(self.channel)
        self.page.settings().setAttribute(QWebEngineSettings.JavascriptCanOpenWindows, False)
        self.view = QWebEngineView(self.page, self)
        self.view.renderProcessTerminated.connect(
            lambda *_: self.update_state("error", "棱光引擎已停止，请返回后重新打开")
        )
        self.ready = False
        self.awaiting = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top, t = box(False, "bar", (15, 7, 15, 7), 10)
        t.addWidget(button(" 返回拾光", "arrow-left", on=self.leave))
        t.addWidget(label("棱光 0.8", "heading"))
        t.addWidget(button("棱光首页", style="flat", on=lambda: self.link.command.emit("home")))
        t.addWidget(
            menu_button(
                " 常用工具",
                "wand-sparkles",
                [
                    (name, partial(self.link.command.emit, "tool:" + name))
                    for name in (
                        "面部重塑",
                        "面部提拉",
                        "自动美体",
                        "手动美体",
                        "瘦脸瘦身",
                        "局部调节",
                        "马赛克",
                        "文字",
                    )
                ],
            )
        )
        self.message = label("加载本地工具…", "muted")
        self.message.setWordWrap(True)
        t.addWidget(self.message, 1)
        t.addWidget(
            button(
                "转为拾光预设",
                tip="转入主要调色和美颜参数，效果会有差异",
                style="slim",
                on=lambda: self.link.command.emit("recipe"),
            )
        )
        t.addWidget(button("存草稿", style="slim", on=lambda: self.link.command.emit("draft")))
        self.send = button(
            "  完成并回到图库", "check", style="primary", on=lambda: self.link.command.emit("send")
        )
        t.addWidget(self.send)
        layout.addWidget(top)
        layout.addWidget(self.view, 1)
        self.page.loadFinished.connect(self.loaded)
        self.page.load(QUrl(ORIGIN + "index.html"))

    def loaded(self, ok):
        if not ok:
            self.update_state("error", "组件加载失败")

    def load(self, path, name, tool=""):
        self.awaiting = (Path(path), name, tool)
        self.dispatch()

    def dispatch(self):
        if not self.ready or not self.awaiting:
            return
        path, name, tool = self.awaiting
        self.awaiting = None
        tok = secrets.token_hex(14)
        self.resources.transfers["photo/" + tok + ".png"] = path
        self.message.setText("正在载入当前成片…")
        self.link.openPhoto.emit(tok, name, tool)

    def update_state(self, kind, value):
        if kind == "ready":
            self.ready = True
            self.message.setText("离线工具 · 可直接打开照片或草稿")
            self.dispatch()
        elif kind == "loaded":
            info = json.loads(value)
            self.message.setText(f"{info['width']} × {info['height']}  ·  保留拾光原项目")
        elif kind == "returned":
            QTimer.singleShot(0, self, lambda: self.finished.emit(self.link.output))
        elif kind == "leave":
            QTimer.singleShot(0, self, lambda: self.finished.emit(None))
        else:
            if kind == "error" and "引擎已停止" in value:
                self.ready = False
            self.message.setText(value[:72])
        self.state.emit(kind, value)

    def leave(self):
        if self.ready:
            self.link.command.emit("leave")
        else:
            self.finished.emit(None)

    def shutdown(self):
        self.ready = False
        self.link.abort()
        self.page.setWebChannel(None)
        self.page.deleteLater()
        self.profile.deleteLater()
        self.resources.transfers.clear()
        self.temp.cleanup()
