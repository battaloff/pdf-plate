"""Лента миниатюр страниц под листом или над ним. Рисуются в pool.py, и только те страницы, что видны в ленте."""
from collections import OrderedDict
import numpy as np
from PyQt6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QPen, QPixmap
from PyQt6 import QtWidgets as W
import marks
import pool
import seps
import theme

PLACES = [('bottom', 'Снизу'), ('top', 'Сверху')]
SIZES = [('small', 'Мелкие', 60), ('mid', 'Средние', 96), ('big', 'Крупные', 150)]
KEEP = 900                                            # сколько готовых миниатюр помнить


def pixmap(w, h, data):
    return QPixmap.fromImage(QImage(data, w, h, w * 3, QImage.Format.Format_RGB888).copy())


class Paint(W.QStyledItemDelegate):
    def paint(self, p, opt, ix):
        s, n, c = self.parent(), ix.row(), theme.now
        w, h = s.thumbs[n]
        r = QRect(opt.rect.center().x() - w // 2, opt.rect.top() + 7, w, h)
        cur = n == s.currentRow()
        p.save()
        pm = s.picture(n)
        if pm: p.drawPixmap(r, pm)
        else: p.fillRect(r, QColor('white' if pm is None and not s.by_inks() else c['field']))
        p.setPen(QPen(QColor(c['accent2'] if cur else c['off']), 3 if cur else 1))
        g = 1.5 if cur else 0
        p.drawRect(QRectF(r).adjusted(-g, -g, g - (not cur), g - (not cur)))
        p.setPen(QColor(c['text'] if cur else c['muted']))
        f = p.font()
        f.setBold(cur)
        p.setFont(f)
        p.drawText(QRect(opt.rect.left(), r.bottom() + 5, opt.rect.width(), p.fontMetrics().height()), Qt.AlignmentFlag.AlignCenter, str(n + 1))
        p.restore()


class Strip(W.QListWidget):
    def __init__(self, win):
        super().__init__(objectName='strip')
        self.win = win
        self.thumbs, self.cache, self.made, self.old, self.want = [], OrderedDict(), {}, {}, set()
        self.work = self.path = None
        self.setFlow(self.Flow.LeftToRight)
        self.setWrapping(False)
        self.setHorizontalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setItemDelegate(Paint(self))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda p: win.m_strip.popup(self.mapToGlobal(p)))
        self.currentRowChanged.connect(lambda n: n >= 0 and win.go(n - win.page))
        self.soon = QTimer(self, singleShot=True, interval=0)
        self.soon.timeout.connect(lambda: win.pool.kick())
        self.horizontalScrollBar().valueChanged.connect(lambda *_: self.soon.start())

    # ---- вид ----
    def fill(self):
        """Страницы открытого файла. Пока новые миниатюры не готовы, видны прежние."""
        doc, cfg = self.win.doc, self.win.cfg
        on = bool(doc is not None and cfg['strip_on'] and len(doc) > 1)
        was, old = self.thumbs, {n: p for n in range(len(self.thumbs)) if self.path == self.win.path and (p := self.picture(n))}
        self.work, self.path = self.win.work, self.win.path
        self.blockSignals(True)
        self.clear()
        self.thumbs = []
        if on:
            H, low = self.high(), self.fontMetrics().height() + 18
            for n in range(len(doc)):
                r = doc[n].rect
                k = min(H / r.height, H * 2.2 / r.width)
                w, h = max(12, round(r.width * k)), max(12, round(r.height * k))
                self.thumbs.append((w, h))
                i = W.QListWidgetItem(self)
                i.setSizeHint(QSize(max(w, self.fontMetrics().horizontalAdvance('0000')) + 16, H + low))
                i.setToolTip(f'Страница {n + 1}: {r.width / marks.MM:.0f} × {r.height / marks.MM:.0f} мм')
            self.setFixedHeight(H + low + self.horizontalScrollBar().sizeHint().height())
        self.old = {n: p for n, p in old.items() if n < len(self.thumbs) and was[n] == self.thumbs[n]}
        self.blockSignals(False)
        self.setVisible(on)
        self.win.strip_line.setVisible(on)
        self.at(self.win.page)
        self.soon.start()

    def high(self):
        return next((h for k, _, h in SIZES if k == self.win.cfg['strip_size']), SIZES[1][2])

    def at(self, n):
        """Отметить открытую страницу и показать её в ленте."""
        if not 0 <= n < self.count(): return
        self.blockSignals(True)
        self.setCurrentRow(n)
        self.blockSignals(False)
        for k in (n - 1, n + 1, n):                   # соседние страницы тоже видны
            if 0 <= k < self.count(): self.scrollToItem(self.item(k))
        self.viewport().update()

    def wheelEvent(self, e):
        b, d = self.horizontalScrollBar(), e.angleDelta()
        b.setValue(b.value() - (d.y() or d.x()))
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.soon.start()

    # ---- картинки ----
    def by_inks(self):
        """Лента сейчас показывает краски, как и большой лист."""
        return self.win.mode == 'plates' and bool(self.win.cfg['strip_inks'])

    def key(self, n, kind=None):
        k = self.devicePixelRatioF()
        w, h = self.thumbs[n]
        return kind or ('inks' if self.by_inks() else 'page'), self.work, n, max(1, round(w * k)), max(1, round(h * k))

    def picture(self, n):
        """Готовая миниатюра. None: ещё нет, False: страница не рисуется."""
        k, off = self.key(n), frozenset(self.win.ink_off)
        got = self.cache.get(k)
        if got is None and k[0] == 'inks' and not off: got = self.cache.get(self.key(n, 'page'))     # все краски видны: пока годится обычная
        if got is None: return self.old.get(n)
        if not isinstance(got, tuple): return got
        how = off, self.win.profile()
        was = self.made.get(k)
        if was is None or was[0] != how:              # краски уже посчитаны, меняется только их набор
            a, names, colours = got
            pic = seps.picture(a, names, seps.shades(colours, how[1]), off, how[1])
            was = self.made[k] = how, pixmap(pic.shape[1], pic.shape[0], np.ascontiguousarray(pic).tobytes())
        return was[1]

    def next(self):
        """Следующая миниатюра для pool: сначала видимые, ближе к открытой странице, потом соседние."""
        if not self.thumbs or self.win.doc is None or len(self.want) >= max(1, pool.SIZE - 1): return   # один процесс всегда для листа
        wide, cur, todo = self.viewport().width(), self.currentRow(), []
        for n in range(self.count()):
            r = self.visualItemRect(self.item(n))
            if r.right() < -wide: continue
            if r.left() > 2 * wide: break
            k = self.key(n)
            if k not in self.cache and k not in self.want: todo.append((r.right() < 0 or r.left() > wide, abs(n - cur), n, k))
        if not todo: return
        k = min(todo)[3]
        self.want.add(k)
        return k, lambda r: self.ready(k, r)

    def ready(self, k, r):
        self.want.discard(k)
        if r is None: v = False
        elif k[0] == 'page': v = pixmap(r[1], r[0], r[2])
        else: v = np.frombuffer(r[2], np.uint8).reshape(r[0], r[1], -1), seps.PROCESS + r[3], r[4]
        self.cache[k] = v
        while len(self.cache) > KEEP: self.made.pop(self.cache.popitem(last=False)[0], None)
        self.viewport().update()

    def again(self):
        """Поменялись краски или вид: то, что готово, показать сразу, остальное дорисовать."""
        self.old = {}
        self.viewport().update()
        self.soon.start()
