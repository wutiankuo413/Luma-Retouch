"""Self-contained, offline comparison viewer for the supplied example pictures."""

from pathlib import Path
from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import QDialog, QVBoxLayout
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView


class SampleViewer(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        if parent and parent.testAttribute(Qt.WA_DontShowOnScreen):
            self.setAttribute(Qt.WA_DontShowOnScreen)
        self.setWindowTitle("拾光 4.0 · 样片室")
        self.resize(1230, 820)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.view = QWebEngineView(self)
        attrs = QWebEngineSettings.WebAttribute
        for key in (
            attrs.LocalContentCanAccessFileUrls,
            attrs.LocalContentCanAccessRemoteUrls,
            attrs.JavascriptCanOpenWindows,
        ):
            self.view.settings().setAttribute(key, False)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.view)
        self.view.load(
            QUrl.fromLocalFile(str(Path(__file__).resolve().parent / "assets" / "comparison.html"))
        )
