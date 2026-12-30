"""PDF на пластину: клин CTP, линейка, подписи, логотип и перевод RGB → CMYK."""
import hashlib
import io
import json
import multiprocessing as mp
import os
import sys
import threading
import time
import traceback

APP = 'PDF на пластину'
HOME = os.environ.get('PLATEMARKS_HOME') or os.path.join(os.environ.get('APPDATA', '.'), 'PDF-plate')
CFG = os.path.join(HOME, 'settings.json')
PIPE = 'PDF-plate-' + hashlib.sha256(os.path.normcase(os.path.abspath(HOME)).encode()).hexdigest()[:16]
RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'


# ---------- одна запущенная копия ----------
def tell_running(cmd, file=''):
    """Передать команду уже запущенной программе. Возвращает номер её процесса или None, если её нет."""
    import ctypes
    from PyQt6.QtNetwork import QLocalSocket
    s = QLocalSocket()
    s.connectToServer(PIPE)
    if not s.waitForConnected(500):
        return None
    ctypes.windll.user32.AllowSetForegroundWindow(-1)      # иначе Windows не даст ей выйти на передний план
    s.write(json.dumps(dict(cmd=cmd, file=file)).encode() + b'\n')
    s.waitForBytesWritten(1000)
    if not s.waitForReadyRead(5000):
        return None
    return int(bytes(s.readAll()).strip() or 0)


def quit_running():
    """Закрыть запущенную программу и дождаться её выхода (нужно при удалении)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    pid = tell_running('quit')
    if pid:
        h = k.OpenProcess(0x00100000, False, pid)
        if h:
            k.WaitForSingleObject(wintypes.HANDLE(h), 10000)
            k.CloseHandle(wintypes.HANDLE(h))


def autostart(on=None):
    """Запуск вместе с Windows: без аргумента — включён ли, иначе включить или выключить."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        if on is None:
            try:
                return winreg.QueryValueEx(k, 'PDF-plate')[0].lower().startswith(f'"{sys.executable}"'.lower())
            except OSError:
                return False
        if on:
            winreg.SetValueEx(k, 'PDF-plate', 0, winreg.REG_SZ, f'"{sys.executable}" --tray')
        else:
            try: winreg.DeleteValue(k, 'PDF-plate')
            except OSError: pass


# ---------- отдельный процесс: проверка и запись не подвешивают окно ----------
def worker(conn):
    import engine
    while True:
        try:
            job = conn.recv()
        except EOFError:
            return
        step = lambda i, n: conn.send(('step', job['id'], i, n))
        try:
            if job['do'] == 'analyze':
                rep, inks = engine.analyze(job['src'], step)
            else:
                rep, inks = engine.process(job['src'], job['dst'], job['elements'], job['to_cmyk'], job['profile'],
                                           job['black'], step), None
            conn.send(('done', job['id'], dict(text=rep.text(), needs=rep.needs, rgb=rep.has_rgb, spots=rep.spots,
                                               warnings=rep.warnings, inks=inks)))
        except Exception as e:
            if not isinstance(e, engine.PdfError):
                try:
                    os.makedirs(HOME, exist_ok=True)
                    with open(os.path.join(HOME, 'errors.log'), 'a', encoding='utf-8') as f:
                        f.write(job['src'] + '\n' + traceback.format_exc() + '\n')
                except OSError:
                    pass
            msg = str(e)
            if isinstance(e, PermissionError):
                msg = 'Не удалось записать файл: он открыт в другой программе или папка закрыта для записи.'
            elif not isinstance(e, engine.PdfError):
                msg = f'внутренняя ошибка программы.\n\n{type(e).__name__}: {msg}\n\nПодробности записаны в {os.path.join(HOME, "errors.log")}'
            conn.send(('fail', job['id'], msg))


def main():
    import fitz
    import pikepdf
    from pikepdf import Name, Array, Dictionary
    from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
    from PyQt6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap
    from PyQt6.QtNetwork import QLocalServer
    from PyQt6 import QtWidgets as W
    import convert
    import marks
    import updater
    from version import VERSION

    fitz.TOOLS.mupdf_display_errors(False)
    REF = [('Низ слева', 'LL'), ('Низ, середина', 'B'), ('Низ справа', 'LR'), ('Слева, середина', 'L'), ('Центр', 'C'),
           ('Справа, середина', 'R'), ('Верх слева', 'UL'), ('Верх, середина', 'T'), ('Верх справа', 'UR')]
    PAGES = [('Все страницы', 'all'), ('Только первая', 'first'), ('Только последняя', 'last'), ('Нечётные', 'odd'),
             ('Чётные', 'even')]
    TOKENS = [('Имя файла', '%Current Document Name%'), ('Дата', '%Date%'), ('Время', '%Time%'),
              ('Номер страницы', '%Page Number%'), ('Всего страниц', '%Page Count%'),
              ('Размер листа (Crop)', '%Page Box Dimensions;box=Crop%'), ('Обрезной размер (Trim)', '%Page Box Dimensions;box=Trim%')]

    class Item(W.QGraphicsPixmapItem):
        def __init__(self, win, el, parent):
            super().__init__(parent)
            self.win, self.el = win, el
            self.setFlags(self.GraphicsItemFlag.ItemIsMovable | self.GraphicsItemFlag.ItemIsSelectable)
            self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            self.setCursor(Qt.CursorShape.SizeAllCursor)

        def paint(self, p, opt, w=None):
            sel = bool(opt.state & W.QStyle.StateFlag.State_Selected)
            opt.state &= ~W.QStyle.StateFlag.State_Selected
            super().paint(p, opt, w)
            if sel:
                pen = QPen(QColor('#0a6cff'), 0)
                p.setPen(pen)
                p.drawRect(self.boundingRect())

        def mousePressEvent(self, e):
            super().mousePressEvent(e)
            self.start = self.pos()
            self.win.select(self.el)

        def mouseReleaseEvent(self, e):
            super().mouseReleaseEvent(e)
            if self.pos() != self.start:
                self.win.moved(self)

    class View(W.QGraphicsView):
        def __init__(self, win):
            super().__init__()
            self.win = win
            self.setBackgroundBrush(QColor('#8b8f94'))
            self.setTransformationAnchor(self.ViewportAnchor.AnchorUnderMouse)
            self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            self.setDragMode(self.DragMode.ScrollHandDrag)
            self.setAcceptDrops(False)

        def wheelEvent(self, e):
            k = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
            z = self.transform().m11() * k
            if .03 < z < 60:
                self.scale(k, k)
                self.win.fitted = False
                self.win.sharp.start()

        def scrollContentsBy(self, dx, dy):
            super().scrollContentsBy(dx, dy)
            self.win.sharp.start()

        def resizeEvent(self, e):
            super().resizeEvent(e)
            if self.win.fitted:
                self.win.fit()

    class Win(W.QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(APP)
            self.resize(1360, 860)
            self.setAcceptDrops(True)
            self.path = self.doc = self.pike = self.info = None
            self.page, self.cur, self.items, self.fitted, self.busy = 0, None, {}, True, False
            self.queue, self.batch, self.job = [], None, None
            self.jid = 0
            self.profiles = convert.cmyk_profiles()
            self.load_cfg()
            self.proc = self.conn = None              # рабочий процесс запускается, когда понадобится
            self.quitting = False
            self.build()
            self.build_tray()
            self.listen()
            self.sharp = QTimer(self, singleShot=True, interval=180)
            self.sharp.timeout.connect(self.render_sharp)
            self.poll = QTimer(self, interval=60)
            self.poll.timeout.connect(self.check)
            self.poll.start()
            self.new, self.news, self.upd_busy, self.upd_stop = None, [], False, False
            self.told = None
            if getattr(sys, 'frozen', False):         # программа может висеть в трее неделями, поэтому проверяем и по часам
                self.t_upd = QTimer(self, interval=3600 * 1000)
                self.t_upd.timeout.connect(self.auto_update)
                self.t_upd.start()
                QTimer.singleShot(2000, self.auto_update)
            self.fill_list()
            self.show_props()
            self.update_state()

        # ---- настройки ----
        def load_cfg(self):
            self.cfg = dict(elements=marks.default_elements(), to_cmyk=True, profile=convert.default_profile(self.profiles), black=15)
            try:
                with open(CFG, encoding='utf-8') as f:
                    self.cfg.update(json.load(f))
            except (OSError, ValueError):
                pass
            if self.cfg['profile'] not in self.profiles:
                self.cfg['profile'] = convert.default_profile(self.profiles)
            self.els = self.cfg['elements']

        def save_cfg(self):
            self.cfg['elements'] = self.els
            try:
                os.makedirs(HOME, exist_ok=True)
                with open(CFG + '.new', 'w', encoding='utf-8') as f:
                    json.dump(self.cfg, f, ensure_ascii=False, indent=1)
                os.replace(CFG + '.new', CFG)
            except OSError:
                pass

        # ---- окно ----
        def build(self):
            tb = self.addToolBar('Файл')
            tb.setMovable(False)
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

            def act(text, fn, key=None, tip=None):
                a = QAction(text, self)
                a.setIconText(text)          # иначе Qt убирает многоточие
                a.triggered.connect(lambda *_: fn())
                if key: a.setShortcut(QKeySequence(key))
                a.setToolTip((tip or text) + (f' ({key})' if key else ''))
                tb.addAction(a)
                return a
            act('Открыть PDF…', self.ask_open, 'Ctrl+O')
            self.a_save = act('Сохранить как…', self.ask_save, 'Ctrl+S', 'Сохранить готовый PDF под новым именем. Исходный файл не меняется')
            act('Несколько файлов…', self.ask_batch, None, 'Обработать сразу много PDF с этими настройками')
            tb.addSeparator()
            self.a_prev = act('‹', lambda: self.go(-1), 'PgUp', 'Предыдущая страница')
            self.l_page = W.QLabel('  ')
            tb.addWidget(self.l_page)
            self.a_next = act('›', lambda: self.go(1), 'PgDown', 'Следующая страница')
            tb.addSeparator()
            self.a_fit = act('Весь лист', self.fit, 'Ctrl+0')
            self.a_bottom = act('К шкале', self.zoom_bottom, 'Ctrl+1', 'Показать нижний край крупно')

            gap = W.QWidget()
            gap.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Preferred)
            tb.addWidget(gap)
            self.b_upd = W.QPushButton()
            self.b_upd.setStyleSheet('background:#1a7f37;color:white;font-weight:600;padding:4px 12px;border-radius:4px')
            self.b_upd.clicked.connect(self.offer_update)
            self.a_upd = tb.addWidget(self.b_upd)
            self.a_upd.setVisible(False)
            act(f'Версия {VERSION}', lambda: self.look_update(True), None, 'Проверить обновления')

            self.scene = W.QGraphicsScene(self)
            self.view = View(self)
            self.view.setScene(self.scene)
            self.hint = W.QLabel('Перетащите сюда PDF\nили нажмите «Открыть PDF…»', self.view)
            self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.hint.setStyleSheet('color:white;font-size:20px;background:transparent')
            self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

            side = W.QWidget()
            lay = W.QVBoxLayout(side)
            g = W.QGroupBox('Что ставить на лист')
            gl = W.QVBoxLayout(g)
            self.list = W.QListWidget()
            self.list.setFixedHeight(140)
            self.list.currentRowChanged.connect(self.row_changed)
            self.list.itemChanged.connect(self.toggled)
            gl.addWidget(self.list)
            row = W.QHBoxLayout()
            for t, fn in (('+ Текст', self.add_text), ('+ Логотип…', self.add_logo), ('Удалить', self.remove)):
                b = W.QPushButton(t)
                b.clicked.connect(lambda *_, f=fn: f())
                row.addWidget(b)
            self.b_del = b
            gl.addLayout(row)
            b = W.QPushButton('Вернуть набор как в PitStop')
            b.clicked.connect(self.reset)
            gl.addWidget(b)
            lay.addWidget(g)
            g = W.QGroupBox('Цвет')
            f = W.QFormLayout(g)
            self.l_rgb = W.QLabel()
            self.l_rgb.setWordWrap(True)
            f.addRow(self.l_rgb)
            self.c_cmyk = W.QCheckBox('Перевести RGB в CMYK и убрать ICC')
            self.c_cmyk.setChecked(bool(self.cfg['to_cmyk']) and bool(self.profiles))
            self.c_cmyk.toggled.connect(self.color_changed)
            f.addRow(self.c_cmyk)
            self.cb_prof = W.QComboBox()
            self.cb_prof.setMinimumContentsLength(16)
            self.cb_prof.setSizeAdjustPolicy(self.cb_prof.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.cb_prof.addItems(list(self.profiles))
            self.cb_prof.setCurrentText(self.cfg['profile'] or '')
            self.cb_prof.currentTextChanged.connect(self.color_changed)
            f.addRow('Профиль', self.cb_prof)
            if self.profiles and not any(p in self.profiles for p in convert.GOOD):
                l = W.QLabel('На этом ПК нет Coated FOGRA39 или ISO Coated v2. Проверьте, что выбран нужный профиль: от него зависит цвет.')
                l.setWordWrap(True)
                l.setStyleSheet('color:#c4320a')
                f.addRow(l)
            self.s_black = W.QSpinBox(minimum=0, maximum=40, suffix=' %')
            self.s_black.setValue(int(self.cfg['black']))
            self.s_black.setToolTip('Текст и вектор, где R, G и B не выше этого значения, станут чистым чёрным K=100')
            self.s_black.valueChanged.connect(self.color_changed)
            f.addRow('Чёрный RGB → K100, до', self.s_black)
            lay.insertWidget(0, g)
            self.props = W.QGroupBox('Настройки элемента')
            self.props.setLayout(W.QVBoxLayout())
            lay.addWidget(self.props)
            lay.addStretch()
            sc = W.QScrollArea()
            sc.setWidget(side)
            sc.setWidgetResizable(True)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sc.setMinimumWidth(440)
            sc.setFrameShape(W.QFrame.Shape.NoFrame)
            sp = W.QSplitter()
            sp.addWidget(self.view)
            sp.addWidget(sc)
            sp.setStretchFactor(0, 1)
            sp.setSizes([920, 440])
            sp.setCollapsible(1, False)
            self.setCentralWidget(sp)
            self.bar = W.QProgressBar(maximumWidth=220)
            self.b_stop = W.QPushButton('Остановить')
            self.b_stop.clicked.connect(self.stop)
            self.statusBar().addPermanentWidget(self.bar)
            self.statusBar().addPermanentWidget(self.b_stop)
            self.bar.hide(); self.b_stop.hide()

        def update_state(self):
            on = self.doc is not None
            self.a_save.setEnabled(on and not self.busy)
            n = len(self.doc) if on else 0
            self.a_prev.setEnabled(self.page > 0)
            self.a_next.setEnabled(self.page < n - 1)
            for a in (self.a_fit, self.a_bottom): a.setEnabled(on)
            self.l_page.setText(f' {self.page + 1} из {n} ' if on else ' — ')
            self.hint.setVisible(not on)
            self.hint.setGeometry(self.view.rect())
            if not self.profiles:
                self.c_cmyk.setEnabled(False)
                self.l_rgb.setText('CMYK-профили не найдены в Windows, перевод цвета недоступен.')
            elif not on:
                self.l_rgb.setText('Откройте файл, программа проверит его на RGB.')
            elif self.info is None:
                self.l_rgb.setText('Проверяю цвета…')
            else:
                t, st = 'RGB нет, файл готов для печати в CMYK.', '#1a7f37'
                if self.info['needs']:
                    t, st = 'Найдено: ' + self.info['text'] + '.', '#c4320a' if self.info['rgb'] else '#8a5a00'
                if self.info['spots']: t += '\nПантоны: ' + ', '.join(self.info['spots']) + '.'
                self.l_rgb.setText(t)
                self.l_rgb.setStyleSheet(f'color:{st};font-weight:600')
                return
            self.l_rgb.setStyleSheet('')

        def resizeEvent(self, e):
            super().resizeEvent(e)
            QTimer.singleShot(0, lambda: self.hint.setGeometry(self.view.rect()))

        # ---- файл ----
        def dragEnterEvent(self, e):
            if any(u.toLocalFile().lower().endswith('.pdf') for u in e.mimeData().urls()): e.acceptProposedAction()

        def dropEvent(self, e):
            fs = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith('.pdf')]
            if len(fs) == 1: self.open(fs[0])
            elif fs: self.run_batch(fs)

        def ask_open(self):
            p, _ = W.QFileDialog.getOpenFileName(self, 'Открыть PDF', self.cfg.get('dir', ''), 'PDF (*.pdf)')
            if p: self.open(p)

        def open(self, path):
            if self.batch:
                return self.statusBar().showMessage('Дождитесь конца обработки файлов')
            try:
                doc = fitz.open(path)
                if doc.needs_pass: raise ValueError('файл закрыт паролем')
                if not len(doc): raise ValueError('в нём нет страниц')
                pike = pikepdf.open(path)
            except Exception as e:
                return W.QMessageBox.warning(self, APP, f'Не удалось открыть файл: {e}')
            if self.busy: self.stop()
            self.path, self.doc, self.pike, self.info, self.page = path, doc, pike, None, 0
            self.cfg['dir'] = os.path.dirname(path)
            self.setWindowTitle(f'{os.path.basename(path)} — {APP}')
            self.fitted = True
            self.show_page()
            self.send('analyze', src=path)
            self.update_state()

        def go(self, d):
            if self.doc and 0 <= self.page + d < len(self.doc):
                self.page += d
                self.show_page()
                self.update_state()

        # ---- показ ----
        def show_page(self):
            self.scene.clear()
            self.items, self.patch = {}, None
            pg = self.doc[self.page]
            r = pg.rect
            self.size_pt = (r.width, r.height)
            z = min(2200 / max(r.width, r.height), 3)
            self.sheet = W.QGraphicsRectItem(0, 0, r.width, r.height)
            self.sheet.setBrush(QColor('white'))
            self.sheet.setPen(QPen(Qt.PenStyle.NoPen))
            self.sheet.setFlag(self.sheet.GraphicsItemFlag.ItemClipsChildrenToShape)
            self.scene.addItem(self.sheet)
            base = W.QGraphicsPixmapItem(self.pix(pg.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False)), self.sheet)
            base.setScale(1 / z)
            base.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            m = max(r.width, r.height) * .03
            self.scene.setSceneRect(-m, -m, r.width + 2 * m, r.height + 2 * m)
            self.draw_all()
            if self.fitted: self.fit()

        @staticmethod
        def pix(p):
            fmt = QImage.Format.Format_RGBA8888_Premultiplied if p.alpha else QImage.Format.Format_RGB888
            return QPixmap.fromImage(QImage(p.samples, p.width, p.height, p.stride, fmt).copy())

        def fit(self):
            if self.doc:
                self.fitted = True
                self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
                self.sharp.start()

        def zoom_bottom(self):
            w, h = self.size_pt
            self.fitted = False
            self.view.fitInView(QRectF(w / 2 - 170, h - 75, 400, 78), Qt.AspectRatioMode.KeepAspectRatio)
            self.sharp.start()

        def render_sharp(self):
            """Перерисовать видимую часть листа и элементы под текущее увеличение."""
            if not self.doc: return
            z = self.view.transform().m11() * self.devicePixelRatioF()
            vis = self.view.mapToScene(self.view.viewport().rect()).boundingRect() & self.sheet.rect()
            if self.patch is not None:
                self.scene.removeItem(self.patch)
                self.patch = None
            if z > min(2200 / max(self.size_pt), 3) and not vis.isEmpty():
                pg = self.doc[self.page]
                pm = pg.get_pixmap(matrix=fitz.Matrix(z, z), clip=fitz.Rect(vis.left(), vis.top(), vis.right(), vis.bottom()),
                                   alpha=False)
                self.patch = W.QGraphicsPixmapItem(self.pix(pm), self.sheet)
                self.patch.setPos(pm.x / z, pm.y / z)
                self.patch.setScale(1 / z)
                self.patch.setZValue(.5)
            for it in self.items.values():
                if abs(it.z - self.item_zoom(it.size)) > it.z * .2: self.paint_item(it)

        def item_zoom(self, size):
            z = self.view.transform().m11() * self.devicePixelRatioF()
            return max(min(z, 7000 / max(size), 40), .3)

        def ctx(self):
            pg = self.pike.pages[self.page]
            rot = marks.page_rotation(pg)
            dims = {k: marks.view_matrix(marks.page_box(pg, k), rot)[1:] for k in marks.BOXES}
            inks = []
            for n in (self.info['inks'][self.page] if self.info else []):
                inks.append((n, Array([Name.Separation, Name('/' + n), Name.DeviceCMYK,
                                       Dictionary(FunctionType=2, Domain=[0, 1], C0=[0] * 4, C1=[0, 0, 0, .6], N=1)])))
            return dict(name=os.path.splitext(os.path.basename(self.path))[0], number=self.page + 1, count=len(self.doc),
                        dims=dims, inks=inks)

        def draw_all(self):
            for el in self.els: self.draw(el)

        def draw(self, el):
            """(Пере)создать элемент на экране. Рисуется тем же кодом, что и в готовый файл."""
            if not self.doc: return
            it = self.items.pop(id(el), None)
            if it: self.scene.removeItem(it)
            if not el.get('enabled') or not marks.applies(el, self.page + 1, len(self.doc)): return
            try:
                pdf = pikepdf.new()
                prof = self.profiles.get(self.cfg['profile'])
                mk = marks.Maker(pdf, convert.Color(prof).image if prof else None)
                made = mk.make(el, self.ctx())
                if not made: return
                f, bbox = made
                rm, ew, eh = marks.rotated(bbox, el.get('rotation', 0))
                pdf.add_blank_page(page_size=(max(ew, 3), max(eh, 3)))
                p = pdf.pages[0]
                p.obj.Resources = Dictionary(XObject=Dictionary(E=f if f.is_indirect else pdf.make_indirect(f)))
                p.obj.Contents = pdf.make_stream(('q ' + ' '.join(f'{v:.5f}' for v in rm) + ' cm /E Do Q').encode())
                b = io.BytesIO()
                pdf.save(b)
            except Exception as e:
                return self.statusBar().showMessage(f'«{el["name"]}»: {e}', 15000)
            it = Item(self, el, self.sheet)
            it.pdf, it.size = fitz.open('pdf', b.getvalue()), (ew, eh)
            it.setZValue(1 + self.els.index(el))
            self.items[id(el)] = it
            self.paint_item(it)
            x, y = marks.position(el, it.size, self.size_pt)
            it.setPos(x, self.size_pt[1] - y - eh)
            it.setSelected(el is self.cur)

        def paint_item(self, it):
            z = it.z = self.item_zoom(it.size)
            it.setPixmap(self.pix(it.pdf[0].get_pixmap(matrix=fitz.Matrix(z, z), alpha=True)))
            it.setScale(1 / z)

        def moved(self, it):
            el, (w, h), (pw, ph) = it.el, it.size, self.size_pt
            x, y = it.pos().x(), ph - it.pos().y() - h
            (ox, oy), (rx, ry) = marks.ANCHORS[el['obj']], marks.ANCHORS[el['ref']]
            el['dx'] = round((x + w * ox - pw * rx) / marks.MM, 1)
            el['dy'] = round((y + h * oy - ph * ry) / marks.MM, 1)
            self.show_props()
            self.save_cfg()

        # ---- список элементов ----
        def fill_list(self):
            self.list.blockSignals(True)
            self.list.clear()
            for el in self.els:
                i = W.QListWidgetItem(el['name'])
                i.setFlags(i.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                i.setCheckState(Qt.CheckState.Checked if el['enabled'] else Qt.CheckState.Unchecked)
                self.list.addItem(i)
            if self.cur is not None:
                self.list.setCurrentRow(next((k for k, e in enumerate(self.els) if e is self.cur), -1))
            self.list.blockSignals(False)

        def select(self, el):
            self.cur = el
            self.list.blockSignals(True)
            self.list.setCurrentRow(next(k for k, e in enumerate(self.els) if e is el))
            self.list.blockSignals(False)
            for it in self.items.values(): it.setSelected(it.el is el)
            self.show_props()

        def row_changed(self, r):
            if 0 <= r < len(self.els): self.select(self.els[r])

        def toggled(self, i):
            el = self.els[self.list.row(i)]
            on = i.checkState() == Qt.CheckState.Checked
            if el['enabled'] != on:
                el['enabled'] = on
                self.draw(el)
                self.save_cfg()

        def add(self, el):
            self.els.append(el)
            self.cur = el
            self.fill_list()
            self.draw(el)
            self.select(el)
            self.save_cfg()

        def add_text(self):
            self.add(marks.new_text())

        def add_logo(self):
            p, _ = W.QFileDialog.getOpenFileName(self, 'Логотип', self.cfg.get('logo_dir', ''),
                                                 'Картинки и PDF (*.pdf *.ai *.png *.jpg *.jpeg *.tif *.tiff *.bmp)')
            if p:
                self.cfg['logo_dir'] = os.path.dirname(p)
                self.add(marks.new_image(p))

        def remove(self):
            if self.cur is None: return
            it = self.items.pop(id(self.cur), None)
            if it: self.scene.removeItem(it)
            self.els[:] = [e for e in self.els if e is not self.cur]
            self.cur = None
            self.fill_list()
            self.show_props()
            self.save_cfg()

        def reset(self):
            if W.QMessageBox.question(self, APP, 'Вернуть исходный набор? Ваши правки, тексты и логотипы из списка пропадут.') \
                    != W.QMessageBox.StandardButton.Yes: return
            for it in self.items.values(): self.scene.removeItem(it)
            self.items = {}
            self.els = marks.default_elements()
            self.cur = None
            self.fill_list()
            self.show_props()
            self.draw_all()
            self.save_cfg()

        # ---- настройки элемента ----
        def changed(self, key, v):
            self.cur[key] = v
            self.draw(self.cur)
            self.save_cfg()

        def show_props(self):
            lay = self.props.layout()
            while lay.count():
                w = lay.takeAt(0).widget()
                if w:
                    w.hide(); w.deleteLater()
            self.b_del.setEnabled(self.cur is not None)
            box = W.QWidget()
            lay.addWidget(box)
            f = W.QFormLayout(box)
            f.setContentsMargins(0, 0, 0, 0)
            el = self.cur
            if el is None:
                l = W.QLabel('Выберите элемент в списке или на листе.\nЭлементы можно двигать мышкой.')
                l.setWordWrap(True)
                return f.addRow(l)

            def num(key, lo, hi, step=1.0, suf='', dec=1):
                s = W.QDoubleSpinBox(minimum=lo, maximum=hi, singleStep=step, suffix=suf, decimals=dec)
                s.setValue(float(el[key]))
                s.setKeyboardTracking(False)
                s.valueChanged.connect(lambda v: self.changed(key, v))
                return s

            def combo(key, opts):
                c = W.QComboBox()
                for t, v in opts: c.addItem(t, v)
                c.setCurrentIndex(max(0, c.findData(el[key])))
                c.currentIndexChanged.connect(lambda *_: self.changed(key, c.currentData()))
                return c

            def pair(a, b):
                w = W.QWidget()
                h = W.QHBoxLayout(w)
                h.setContentsMargins(0, 0, 0, 0)
                h.addWidget(a); h.addWidget(b)
                return w
            t = el['type']
            if t == 'text':
                e = W.QPlainTextEdit(el['text'])
                e.setFixedHeight(64)
                e.textChanged.connect(lambda: self.changed('text', e.toPlainText()))
                f.addRow(e)
                b = W.QPushButton('Вставить: имя файла, дату, страницу…')
                m = W.QMenu(b)
                for n, k in TOKENS: m.addAction(n, lambda k=k: e.insertPlainText(k))
                b.setMenu(m)
                f.addRow(b)
            if t in ('text', 'seps'):
                c = W.QFontComboBox()
                c.setMinimumContentsLength(12)
                c.setSizeAdjustPolicy(c.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                c.setCurrentFont(QFont(el['font']))
                c.currentFontChanged.connect(lambda q: self.changed('font', q.family()))
                f.addRow('Шрифт', c)
                k = W.QCheckBox('Жирный')
                k.setChecked(bool(el['bold']))
                k.toggled.connect(lambda v: self.changed('bold', v))
                f.addRow('Размер', pair(num('size', 2, 500, 1, ' пт'), k))
            if t == 'text':
                c = W.QComboBox()
                c.addItem('На всех формах (All)', 'ALL'); c.addItem('Свой CMYK', 'CMYK')
                c.setCurrentIndex(0 if el['color'] == 'ALL' else 1)
                c.currentIndexChanged.connect(lambda i: (self.changed('color', 'ALL' if i == 0 else [0, 0, 0, 100]), self.show_props()))
                f.addRow('Цвет', c)
                if el['color'] == 'ALL':
                    f.addRow('Плотность', num('tint', 1, 100, 5, ' %', 0))
                else:
                    w = W.QWidget()
                    h = W.QHBoxLayout(w)
                    h.setContentsMargins(0, 0, 0, 0)
                    for i, n in enumerate('CMYK'):
                        s = W.QSpinBox(minimum=0, maximum=100, prefix=n + ' ')
                        s.setMinimumWidth(60)
                        s.setValue(int(el['color'][i]))
                        s.valueChanged.connect(lambda v, i=i: self.changed('color', el['color'][:i] + [v] + el['color'][i + 1:]))
                        h.addWidget(s)
                    f.addRow(w)
            if t == 'seps':
                f.addRow('Вид', combo('mode', [('Каждая своим цветом', 'color'), ('Чёрным с плашкой краски', 'black')]))
                k = W.QCheckBox('Только пантоны, без C, M, Y, K')
                k.setChecked(bool(el['spots_only']))
                k.toggled.connect(lambda v: self.changed('spots_only', v))
                f.addRow(k)
            if t == 'image':
                f.addRow('Ширина', num('width', 1, 2000, 5, ' мм'))
            if t == 'wedge':
                l = W.QLabel('Ставится в масштабе 1:1: поля в 1–4 пикселя рекордера нельзя менять по размеру. Лишнее слева обрежет край листа.')
                l.setWordWrap(True)
                f.addRow(l)
            f.addRow('От точки листа', combo('ref', REF))
            f.addRow('Точка элемента', combo('obj', REF))
            f.addRow('Сдвиг вправо, вверх', pair(num('dx', -3000, 3000, 1, ' мм'), num('dy', -3000, 3000, 1, ' мм')))
            if t != 'wedge':
                f.addRow('Поворот', num('rotation', -360, 360, 90, '°', 0))
            f.addRow('Страницы', combo('pages', PAGES))

        def color_changed(self, *_):
            self.cfg.update(to_cmyk=self.c_cmyk.isChecked(), profile=self.cb_prof.currentText(), black=self.s_black.value())
            self.save_cfg()

        # ---- фоновая работа ----
        def start_worker(self):
            self.conn, child = mp.Pipe()
            self.proc = mp.Process(target=worker, args=(child,), daemon=True)
            self.proc.start()
            child.close()

        def end_worker(self):
            if self.proc is not None:
                self.proc.terminate()
                self.proc.join(3)
                self.conn.close()
            self.proc = self.conn = None

        def send(self, do, **k):
            if self.proc is None or not self.proc.is_alive():
                self.end_worker()
                self.start_worker()
            self.jid += 1
            self.job = dict(k, do=do, id=self.jid)
            self.busy = True
            self.bar.setRange(0, 0); self.bar.show(); self.b_stop.show()
            self.statusBar().showMessage({'analyze': 'Проверяю ', 'process': 'Записываю '}[do] + os.path.basename(k['src']) + '…')
            self.conn.send(self.job)
            self.update_state()

        # ---- трей ----
        def build_tray(self):
            self.tray = W.QSystemTrayIcon(self.windowIcon() if not self.windowIcon().isNull() else app.windowIcon(), self)
            self.tray.setToolTip(APP)
            m = self.tray_menu = W.QMenu()
            m.addAction('Открыть окно', self.show_up)
            m.setDefaultAction(m.actions()[0])
            m.addAction('Открыть PDF…', lambda: (self.show_up(), self.ask_open()))
            m.addAction('Несколько файлов…', lambda: (self.show_up(), self.ask_batch()))
            m.addSeparator()
            if getattr(sys, 'frozen', False):
                a = m.addAction('Запускать вместе с Windows')
                a.setCheckable(True)
                a.setChecked(autostart())
                a.toggled.connect(autostart)
            m.addAction('Проверить обновления', lambda: (self.show_up(), self.look_update(True)))
            m.addSeparator()
            m.addAction('Выход', self.quit_app)
            self.tray.setContextMenu(m)
            R = W.QSystemTrayIcon.ActivationReason
            self.tray.activated.connect(lambda why: self.show_up() if why in (R.Trigger, R.DoubleClick) else None)
            self.on_note = None
            self.tray.messageClicked.connect(lambda: self.on_note and self.on_note())
            self.tray.show()

        def note(self, text, click=None, warn=False):
            """Сообщение у часов, когда окно спрятано."""
            self.on_note = click or self.show_up
            I = W.QSystemTrayIcon.MessageIcon
            self.tray.showMessage(APP, text, I.Warning if warn else I.Information, 10000)

        def show_up(self):
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.show()
            self.raise_()
            self.activateWindow()

        def quit_app(self, ask=True):
            if ask and (self.busy and self.job['do'] == 'process' or self.batch):
                self.show_up()
                if W.QMessageBox.question(self, APP, 'Файл ещё записывается. Прервать и выйти?') != W.QMessageBox.StandardButton.Yes:
                    return
                self.stop()
            self.quitting = True
            self.close()

        # ---- команды от второго запуска ----
        def listen(self):
            self.srv = QLocalServer(self)
            self.srv.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
            self.srv.newConnection.connect(self.incoming)
            self.srv.listen(PIPE)

        def incoming(self):
            s = self.srv.nextPendingConnection()

            def read():
                if not s.canReadLine(): return
                try: m = json.loads(bytes(s.readLine()))
                except ValueError: return
                s.write(str(os.getpid()).encode())
                s.waitForBytesWritten(500)
                if m.get('cmd') == 'quit':
                    return QTimer.singleShot(0, lambda: self.quit_app(False))
                self.show_up()
                f = m.get('file')
                if f: QTimer.singleShot(0, lambda: self.open(f))
            s.readyRead.connect(read)
            s.disconnected.connect(s.deleteLater)
            read()

        # ---- обновление ----
        def auto_update(self):
            if time.time() - self.cfg.get('upd_time', 0) > 6 * 3600: self.look_update(False)

        def look_update(self, loud):
            if self.upd_busy: return
            self.upd_busy = True
            if loud: self.statusBar().showMessage('Проверяю обновления…')

            def go():
                try: self.news.append(('found', updater.check(), loud))
                except Exception as e: self.news.append(('error', updater.explain(e), loud))
            threading.Thread(target=go, daemon=True).start()

        def offer_update(self):
            if self.upd_busy: return
            if self.busy or self.batch:
                return W.QMessageBox.information(self, APP, 'Сначала дождитесь конца обработки файла.')
            m = W.QMessageBox(W.QMessageBox.Icon.Question, APP, f'Обновить программу до версии {self.new["version"]}?', parent=self)
            m.setInformativeText((self.new.get('notes') or '').strip()[:1500] +
                                 '\n\nПрограмма закроется, обновится и откроется снова. Настройки сохранятся.')
            y = m.addButton('Обновить', W.QMessageBox.ButtonRole.AcceptRole)
            m.addButton('Позже', W.QMessageBox.ButtonRole.RejectRole)
            m.exec()
            if m.clickedButton() is y: self.load_update()

        def load_update(self):
            self.upd_busy, self.upd_stop = True, False
            self.dlg = W.QProgressDialog('Скачиваю обновление…', 'Отмена', 0, 100, self)
            self.dlg.setWindowTitle(APP)
            self.dlg.setWindowModality(Qt.WindowModality.WindowModal)
            self.dlg.setAutoClose(False); self.dlg.setAutoReset(False); self.dlg.setMinimumDuration(0)
            self.dlg.canceled.connect(lambda: setattr(self, 'upd_stop', True))
            self.dlg.setValue(0)
            new = self.new

            def go():
                try:
                    p = updater.download(new, lambda a, b: self.news.append(('load', int(a * 100 / max(b, 1)), 0)),
                                         lambda: self.upd_stop)
                    self.news.append(('ready', p, 0))
                except Exception as e: self.news.append(('error', updater.explain(e), True))
            threading.Thread(target=go, daemon=True).start()

        def check_news(self):
            while self.news:
                what, v, loud = self.news.pop(0)
                if what == 'load':
                    if not self.upd_stop: self.dlg.setValue(min(v, 100))
                    continue
                self.upd_busy = False
                if loud and not self.busy: self.statusBar().clearMessage()
                if getattr(self, 'dlg', None): self.dlg.deleteLater(); self.dlg = None
                if what == 'found':
                    self.cfg['upd_time'] = time.time() if v is None else 0
                    self.new = v
                    self.a_upd.setVisible(v is not None)
                    if v:
                        self.b_upd.setText('Обновить до ' + v['version'])
                        if not self.isVisible() and self.told != v['version']:
                            self.told = v['version']
                            self.note(f'Вышла версия {v["version"]}. Нажмите, чтобы обновить.', lambda: (self.show_up(), self.offer_update()))
                    if loud:
                        if v: self.offer_update()
                        else: W.QMessageBox.information(self, APP, f'У вас последняя версия: {VERSION}.')
                elif what == 'ready' and v:
                    try: updater.install(v)
                    except OSError as e:
                        W.QMessageBox.warning(self, APP, f'Не удалось запустить установщик: {e}')
                        continue
                    self.quitting = True
                    self.close()
                    return
                elif what == 'error' and loud:
                    W.QMessageBox.warning(self, APP, f'Обновление не получилось: {v}.')

        def check(self):
            self.check_news()
            if not self.poll.isActive() or self.conn is None: return
            try:
                while self.conn is not None and self.conn.poll():      # finished() может выключить рабочий процесс
                    m = self.conn.recv()
                    if m[1] != self.jid: continue
                    if m[0] == 'step':
                        self.bar.setRange(0, m[3]); self.bar.setValue(m[2])
                    else:
                        self.idle()
                        self.finished(m[0] == 'done', m[2])
            except (EOFError, OSError):
                was = self.busy
                self.end_worker()
                if was:
                    self.idle()
                    self.finished(False, 'обработка прервалась. Возможно, файлу не хватило памяти')

        def idle(self):
            self.busy = False
            self.bar.hide(); self.b_stop.hide()
            self.statusBar().clearMessage()
            self.update_state()

        def stop(self):
            part = (self.job or {}).get('dst')
            self.end_worker()
            if part and os.path.exists(part + '.part'):
                try: os.remove(part + '.part')
                except OSError: pass
            self.batch, self.queue = None, []
            self.idle()
            self.statusBar().showMessage('Остановлено', 5000)

        def settings(self):
            return dict(elements=self.els, to_cmyk=self.c_cmyk.isChecked(), profile=self.profiles.get(self.cb_prof.currentText()),
                        black=self.s_black.value() / 100)

        def ask_save(self):
            base = os.path.splitext(self.path)[0] + '_plate.pdf'
            p, _ = W.QFileDialog.getSaveFileName(self, 'Сохранить готовый PDF как', base, 'PDF (*.pdf)')
            if not p: return
            if os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(self.path)):
                return W.QMessageBox.warning(self, APP, 'Это исходный файл. Выберите другое имя, чтобы он остался целым.')
            self.send('process', src=self.path, dst=p, **self.settings())

        def ask_batch(self):
            fs, _ = W.QFileDialog.getOpenFileNames(self, 'Выберите PDF', self.cfg.get('dir', ''), 'PDF (*.pdf)')
            if fs: self.run_batch(fs)

        def run_batch(self, files):
            if self.busy: self.stop()
            out = W.QFileDialog.getExistingDirectory(self, f'Папка для готовых файлов ({len(files)} шт.)', os.path.dirname(files[0]))
            if not out: return
            self.queue, self.batch = list(files), dict(out=out, ok=0, bad=[], warn=[], n=len(files))
            self.next_file()

        def next_file(self):
            if not self.queue:
                b, self.batch = self.batch, None
                t = f'Готово файлов: {b["ok"]} из {b["n"]}.'
                if b['bad']: t += '\n\nНе получилось:\n' + '\n'.join(b['bad'])
                if b['warn']: t += '\n\nОбратите внимание:\n' + '\n'.join(b['warn'])
                return self.tell(t, b['out'])
            src = self.queue.pop(0)
            stem, i = os.path.join(self.batch['out'], os.path.splitext(os.path.basename(src))[0] + '_plate'), 1
            dst = stem + '.pdf'
            while os.path.exists(dst):
                i += 1
                dst = f'{stem} ({i}).pdf'
            self.send('process', src=src, dst=dst, **self.settings())

        def finished(self, good, res):
            job = self.job
            if job['do'] == 'analyze':
                if good:
                    self.info = res
                    self.update_state()
                    for el in self.els:
                        if el['type'] == 'seps': self.draw(el)
                else:
                    self.l_rgb.setText('Проверить цвета не удалось: ' + res)
                return
            name = os.path.basename(job['src'])
            if self.batch:
                if good:
                    self.batch['ok'] += 1
                    self.batch['warn'] += [f'{name}: {w}' for w in res['warnings']]
                else:
                    self.batch['bad'].append(f'{name}: {res}')
                return self.next_file()
            if not good:
                if not self.isVisible(): return self.note(f'{name}: не удалось сохранить. {res}', warn=True)
                return W.QMessageBox.warning(self, APP, 'Не удалось сохранить: ' + res)
            t = 'Готово: ' + os.path.basename(job['dst'])
            if res['warnings']: t += '\n\nОбратите внимание:\n' + '\n'.join(res['warnings'])
            self.tell(t, job['dst'])

        def tell(self, text, target):
            if not self.isVisible():
                self.end_worker()
                return self.note(text, lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(target)))
            m = W.QMessageBox(W.QMessageBox.Icon.Information, APP, text, parent=self)
            o = m.addButton('Открыть', W.QMessageBox.ButtonRole.AcceptRole)
            m.addButton('Закрыть', W.QMessageBox.ButtonRole.RejectRole)
            m.exec()
            if m.clickedButton() is o: QDesktopServices.openUrl(QUrl.fromLocalFile(target))

        def closeEvent(self, e):
            self.save_cfg()
            if not self.quitting:                     # крестик прячет окно в трей, запись файлов продолжается
                e.ignore()
                self.hide()
                if not self.busy and not self.batch: self.end_worker()
                if not self.cfg.get('tray_told'):
                    self.cfg['tray_told'] = True
                    self.save_cfg()
                    self.note('Программа осталась здесь, у часов. Закрыть совсем: правой кнопкой по значку, «Выход».')
                return
            self.poll.stop()
            self.end_worker()
            self.srv.close()
            self.tray.hide()
            super().closeEvent(e)
            app.quit()

    app = W.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle('Fusion')
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    ico = os.path.join(marks.ASSETS, 'icon.png')
    app.setWindowIcon(QIcon(ico))
    win = Win()
    app.commitDataRequest.connect(lambda *_: setattr(win, 'quitting', True))      # не мешать выключению Windows
    if '--tray' not in sys.argv: win.show()
    for a in sys.argv[1:]:
        if a.lower().endswith('.pdf') and os.path.exists(a):
            win.open(os.path.abspath(a))
            break
    return app, win


if __name__ == '__main__':
    mp.freeze_support()
    if len(sys.argv) == 4 and sys.argv[1] == '--process':      # без окна: --process вход.pdf выход.pdf
        import convert
        import engine
        import marks
        P = convert.cmyk_profiles()
        engine.process(sys.argv[2], sys.argv[3], marks.default_elements(), True, P[convert.default_profile(P)])
        sys.exit(0)
    if '--quit' in sys.argv:
        quit_running()
        sys.exit(0)
    pdfs = [os.path.abspath(a) for a in sys.argv[1:] if a.lower().endswith('.pdf') and os.path.exists(a)]
    if tell_running('show', pdfs[0] if pdfs else '') is not None:      # уже запущена: показать её окно
        sys.exit(0)
    app, win = main()
    code = app.exec()
    sys.exit(code)
