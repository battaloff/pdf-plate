"""Лента миниатюр страниц под листом или над ним. Рисует их отдельный процесс, и только те страницы, что видны в ленте."""
import multiprocessing as mp
from collections import OrderedDict
from PyQt6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QPen, QPixmap
from PyQt6 import QtWidgets as W
import app as core
import marks
import theme

PLACES = [('bottom', 'Снизу'), ('top', 'Сверху')]
SIZES = [('small', 'Мелкие', 60), ('mid', 'Средние', 96), ('big', 'Крупные', 150)]
KEEP = 600                                            # сколько готовых миниатюр помнить


class Paint(W.QStyledItemDelegate):
    def paint(self, p, opt, ix):
        s, n, c = self.parent(), ix.row(), theme.now
        w, h = s.thumbs[n]
        r = QRect(opt.rect.center().x() - w // 2, opt.rect.top() + 7, w, h)
        cur = n == s.currentRow()
        p.save()
        pm = s.picture(n)
        if pm: p.drawPixmap(r, pm)
        else: p.fillRect(r, QColor('white' if pm is None else c['field']))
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
        self.thumbs, self.cache, self.old, self.want = [], OrderedDict(), {}, None
        self.work = self.path = None
        self.proc = self.conn = None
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
        self.soon.timeout.connect(self.need)
        self.horizontalScrollBar().valueChanged.connect(lambda *_: self.soon.start())
        self.tick = QTimer(self, interval=15)
        self.tick.timeout.connect(self.check)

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
    def key(self, n):
        return self.work, n, *self.thumbs[n], self.devicePixelRatioF()

    def picture(self, n):
        """Готовая миниатюра. None: ещё нет, False: страница не рисуется."""
        k = self.key(n)
        return self.cache[k] if k in self.cache else self.old.get(n)

    def need(self):
        """Попросить следующую миниатюру: сначала видимые, ближе к открытой странице, потом соседние."""
        if self.want or not self.thumbs or self.win.doc is None: return
        wide, cur = self.viewport().width(), self.currentRow()
        todo = []
        for n in range(self.count()):
            r = self.visualItemRect(self.item(n))
            if r.right() < -wide: continue
            if r.left() > 2 * wide: break
            if self.key(n) not in self.cache: todo.append((r.right() < 0 or r.left() > wide, abs(n - cur), n))
        if not todo: return
        n = min(todo)[2]
        if self.proc is None or not self.proc.is_alive():
            self.end()
            self.conn, child = mp.Pipe()
            self.proc = mp.Process(target=core.thumbs, args=(child,), daemon=True)
            self.proc.start()
            child.close()
        self.want = self.key(n)
        try: self.conn.send(self.want)
        except OSError: pass                          # процесс упал: check это увидит
        self.tick.start()

    def check(self):
        try:
            if not self.conn.poll():
                if self.proc.is_alive(): return
                raise EOFError
            w, h, line, data = self.conn.recv()
        except (EOFError, OSError):                   # страница уронила процесс: пропускаем её, процесс будет новый
            k = self.want
            self.end()
            return self.ready(k, 0, 0, 0, None)
        self.ready(self.want, w, h, line, data)

    def ready(self, k, w, h, line, data):
        self.want = None
        self.tick.stop()
        pm = False
        if data: pm = QPixmap.fromImage(QImage(data, w, h, line, QImage.Format.Format_RGB888).copy())
        self.cache[k] = pm
        while len(self.cache) > KEEP: self.cache.popitem(last=False)
        self.viewport().update()
        self.soon.start()

    def release(self):
        """Файл сейчас закроют: процесс не должен его держать."""
        if self.want: self.end()
        elif self.conn is not None:
            try: self.conn.send(None)
            except OSError: self.end()

    def end(self):
        self.tick.stop()
        self.want = None
        if self.proc is not None:
            self.proc.terminate()
            self.proc.join(3)
            self.conn.close()
        self.proc = self.conn = None
