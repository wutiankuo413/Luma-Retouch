"""Filmstrip and sortable review grid share one list of Photo records."""

from PySide6.QtCore import QItemSelectionModel, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)
from theme import ACC, Choice, Slider, box, button, label, menu


class Tile(QStyledItemDelegate):
    def __init__(self, parent, large):
        super().__init__(parent)
        self.large = large
        self.size = 182 if large else 78

    def sizeHint(self, opt, index):
        return QSize(self.size + 8, self.size + (54 if self.large else 8))

    def paint(self, p, opt, index):
        doc = index.data(Qt.UserRole)
        if not doc:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        a = opt.rect.adjusted(4, 4, -4, -4)
        tile = QRect(a.x(), a.y(), a.width(), self.size)
        selected = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        active = bool(opt.state & QStyle.State_HasFocus) or doc is self.parent().current_doc
        p.setBrush(QColor("#39334c" if selected else "#2d2d34" if hover else "#28292f"))
        p.setPen(
            QPen(
                QColor(ACC if active else "#8472bc" if selected else "#404047" if hover else "#28292f"),
                2 if active else 1,
            )
        )
        p.drawRoundedRect(a, 6, 6)
        pm = doc.thumb
        if pm is not None and not pm.isNull():
            room = tile.adjusted(5, 5, -5, -5)
            size = pm.size().scaled(room.size(), Qt.KeepAspectRatio)
            rect = QRect(0, 0, size.width(), size.height())
            rect.moveCenter(room.center())
            p.drawImage(rect, pm)
        else:
            p.setPen(QColor("#c4bfcc"))
            p.drawText(tile, Qt.AlignCenter, "无法读取" if doc.error else str(index.row() + 1))
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(12)
        p.setFont(font)

        def tag(x, y, w, color, title):
            r = QRect(x, y, w, 17)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(15, 16, 20, 202))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QColor(color))
            p.drawText(r, Qt.AlignCenter, title)

        if doc.flag:
            tag(
                tile.x() + 4,
                tile.y() + 4,
                20,
                "#96e6c6" if doc.flag > 0 else "#ff919f",
                "✓" if doc.flag > 0 else "×",
            )
        if doc.rating:
            tag(tile.right() - 35, tile.y() + 4, 31, "#f6d291", "★ " + str(doc.rating))
        if doc.error:
            tag(tile.right() - 21, tile.bottom() - 21, 18, "#ff958d", "!")
        elif doc.exported:
            tag(tile.right() - 21, tile.bottom() - 21, 18, "#92dfc3", "↗")
        elif doc.modified:
            tag(tile.right() - 21, tile.bottom() - 21, 18, "#d0bfff", "●")
        if self.large:
            p.setPen(QColor("#efecf5"))
            title = opt.fontMetrics.elidedText(doc.path.name, Qt.ElideMiddle, tile.width() - 14)
            p.drawText(tile.x() + 7, tile.bottom() + 16, title)
            note = doc.error
            if not note:
                if doc.duplicate:
                    note = "相似照片"
                elif doc.auto:
                    note = " · ".join(doc.auto.warnings) or doc.auto.scene
                else:
                    note = "待分析"
            p.setPen(
                QColor(
                    "#e0ad85" if doc.error or doc.duplicate or (doc.auto and doc.auto.warnings) else "#adafbc"
                )
            )
            p.drawText(
                tile.x() + 7,
                tile.bottom() + 35,
                opt.fontMetrics.elidedText(note, Qt.ElideRight, tile.width() - 48),
            )
            if doc.auto:
                p.drawText(tile.right() - 34, tile.bottom() + 35, str(doc.auto.score))
        p.restore()


class Thumbs(QListWidget):
    def __init__(self, studio, large=False):
        super().__init__()
        self.ui = studio
        self.large = large
        self.current_doc = None
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(large)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setSpacing(1)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_menu)
        self.delegate = Tile(self, large)
        self.setItemDelegate(self.delegate)
        self.mapping = {}
        if not large:
            self.setStyleSheet("QListWidget {background:transparent}")
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.itemClicked.connect(self.single)
        self.itemDoubleClicked.connect(self.double)
        self.setFocusPolicy(Qt.ClickFocus)

    def wheelEvent(self, e):
        if self.large:
            return super().wheelEvent(e)
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - e.angleDelta().y() - e.angleDelta().x())
        e.accept()

    def single(self, item):
        if self.ui.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            return
        self.ui.select(item.data(Qt.UserRole), keep=True)

    def double(self, item):
        self.ui.edit_from_grid(item.data(Qt.UserRole))

    def context_menu(self, pt):
        if not self.itemAt(pt):
            return
        if not self.itemAt(pt).isSelected():
            self.setCurrentItem(self.itemAt(pt))
        entries = [
            ("进入精修", lambda: self.double(self.itemAt(pt)), "sliders-horizontal"),
            ("标为精选  P", lambda: self.ui.metadata("flag", 1), "flag"),
            ("标为淘汰  X", lambda: self.ui.metadata("flag", -1)),
            ("清除旗标  U", lambda: self.ui.metadata("flag", 0)),
            None,
            ("整组智修", self.ui.batch_auto, "sparkles"),
            ("导出所选", self.ui.export_dialog, "download"),
            None,
            ("移出工作区", self.ui.remove, "x"),
        ]
        menu(self, entries).exec(self.viewport().mapToGlobal(pt))

    def add(self, doc):
        item = QListWidgetItem()
        item.setData(Qt.UserRole, doc)
        item.setToolTip(str(doc.path))
        self.addItem(item)
        self.mapping[doc] = item

    def refill(self, docs, active=None, selected=None):
        self.blockSignals(True)
        self.clear()
        self.mapping = {}
        self.current_doc = active
        for d in docs:
            self.add(d)
        if active in self.mapping:
            self.setCurrentItem(self.mapping[active])
        if selected:
            self.clearSelection()
            for doc in selected:
                if doc in self.mapping:
                    self.mapping[doc].setSelected(True)
        self.blockSignals(False)
        self.viewport().update()

    def changed(self, d):
        if d in self.mapping:
            item = self.mapping[d]
            item.setToolTip(
                str(d.path) + ("\n" + d.error if d.error else "") + ("\n" + d.auto.summary if d.auto else "")
            )
            self.update(self.indexFromItem(item))

    def mark_active(self, doc, keep=False):
        if doc not in self.mapping:
            return
        self.current_doc = doc
        item = self.mapping[doc]
        if not keep:
            self.setCurrentItem(item, QItemSelectionModel.ClearAndSelect)
        self.scrollToItem(item)
        self.viewport().update()

    def selected_docs(self):
        return [item.data(Qt.UserRole) for item in self.selectedItems()]


class Library(QWidget):
    def __init__(self, studio):
        super().__init__()
        self.ui = studio
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        row, l = box(False, "pane", (20, 13, 20, 13), 9)
        self.count = label("照片", "heading")
        l.addWidget(self.count)
        self.search = QLineEdit()
        self.search.setMaximumWidth(175)
        self.search.setPlaceholderText("搜索文件名")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        l.addWidget(self.search)
        self.status = Choice(
            ["全部照片", "精选", "待定", "已淘汰", "三星以上", "有提醒", "相似照片", "已编辑", "已导出"],
            self.refresh,
        )
        l.addWidget(self.status)
        self.order = Choice(["导入顺序", "文件名", "星级优先", "评分优先"], self.refresh)
        l.addWidget(self.order)
        l.addStretch()
        l.addWidget(
            button(
                "智能选片",
                "scan-eye",
                "按清晰度、曝光、眼睛开合及相似度推荐，不删除任何照片。",
                "secondary",
                studio.analyse_set,
            )
        )
        l.addWidget(button("整组智修", "sparkles", style="secondary", on=studio.batch_auto))
        layout.addWidget(row)
        self.table = Thumbs(studio, True)
        self.table.itemSelectionChanged.connect(self.summary)
        layout.addWidget(self.table, 1)
        foot, f = box(False, "pane", (21, 12, 21, 12), 8)
        f.addWidget(button("全选", "check-check", style="hint", on=self.table.selectAll))
        f.addWidget(button("精选", "flag", "P", "flat", lambda: studio.metadata("flag", 1)))
        f.addWidget(button("淘汰", "x", "X", "flat", lambda: studio.metadata("flag", -1)))
        f.addWidget(button("清除标记", style="hint", on=lambda: studio.metadata("flag", 0)))
        f.addStretch()
        self.message = label("双击照片进入精修", "muted")
        f.addWidget(self.message)
        f.addStretch()
        f.addWidget(label("缩略图", "muted"))
        size = Slider()
        size.setRange(116, 360)
        size.setValue(182)
        size.default = 182
        size.setFixedWidth(110)
        size.valueChanged.connect(self.scale)
        f.addWidget(size)
        layout.addWidget(foot)

    def scale(self, value):
        self.table.delegate.size = value
        self.table.doItemsLayout()

    def summary(self):
        n = len(self.table.selectedItems())
        self.count.setText(f"已选 {n} / {self.table.count()}")
        if self.ui.in_grid:
            self.ui.save_button.setEnabled(n > 0)

    def refresh(self, *args):
        idx = self.status.currentIndex()
        query = self.search.text().strip().casefold()
        photos = [
            d
            for d in self.ui.photos
            if query in d.path.name.casefold()
            and [
                True,
                d.flag == 1,
                d.flag == 0,
                d.flag < 0,
                d.rating >= 3,
                bool(d.error or (d.auto and d.auto.warnings)),
                d.duplicate,
                d.modified,
                d.exported,
            ][idx]
        ]
        order = self.order.currentIndex()
        if order == 1:
            photos.sort(key=lambda d: d.path.name.casefold())
        if order == 2:
            photos.sort(key=lambda d: -d.rating)
        if order == 3:
            photos.sort(key=lambda d: -d.auto.score if d.auto else 1)
        self.table.refill(photos, self.ui.doc, self.table.selected_docs())
        self.summary()
