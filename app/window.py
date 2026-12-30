"""Окно программы. При открытии файл не меняется: каждое изменение — своей кнопкой, любое можно отменить."""
import copy
import io
import json
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
import fitz
import pikepdf
from pikepdf import Name, Array, Dictionary
from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QImage, QIntValidator, QKeySequence, QPainter, QPen, QPixmap
from PyQt6.QtNetwork import QLocalServer
from PyQt6 import QtWidgets as W
import app as core
import buttons
import convert
import impose
import marks
import theme
import updater
from version import VERSION

APP, HOME, CFG = core.APP, core.HOME, core.CFG
fitz.TOOLS.mupdf_display_errors(False)
REF = [('Низ слева', 'LL'), ('Низ, середина', 'B'), ('Низ справа', 'LR'), ('Слева, середина', 'L'), ('Центр', 'C'),
       ('Справа, середина', 'R'), ('Верх слева', 'UL'), ('Верх, середина', 'T'), ('Верх справа', 'UR')]
THEMES = [('system', 'Как в Windows'), ('light', 'Светлая'), ('dark', 'Тёмная')]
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
        self.setTransformationAnchor(self.ViewportAnchor.AnchorUnderMouse)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(self.DragMode.ScrollHandDrag)
        self.setAcceptDrops(False)

    def wheelEvent(self, e):
        self.win.zoom(1.2 if e.angleDelta().y() > 0 else 1 / 1.2)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.win.sharp.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.win.fitted:
            self.win.fit()


class Quiet:
    """Колесо мыши листает панель, а не меняет случайно число или список под курсором."""
    def wheelEvent(self, e):
        if self.hasFocus(): super().wheelEvent(e)
        else: e.ignore()


class Combo(Quiet, W.QComboBox):
    def __init__(self, *a):
        super().__init__(*a)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumContentsLength(8)
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)


class FontCombo(Quiet, W.QFontComboBox):
    def __init__(self, family):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumContentsLength(8)
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setCurrentFont(QFont(family))


class Spin(Quiet, W.QSpinBox):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class DSpin(Quiet, W.QDoubleSpinBox):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class Tool(W.QPushButton):
    """Кнопка размера: длинное название сокращается, полное видно в подсказке."""
    def __init__(self, text):
        super().__init__()
        self.full = text
        self.setObjectName('tool')
        self.setMinimumWidth(30)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Fixed)
        self.resizeEvent(None)

    def resizeEvent(self, e):
        t = self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, max(20, self.width() - 16))
        self.setText(t.replace('&', '&&'))
        if e: super().resizeEvent(e)


def label(text='', name='', wrap=True):
    l = W.QLabel(text)
    l.setObjectName(name)
    l.setWordWrap(wrap)
    return l


def say(l, text, name):
    """Текст и цвет подписи: ok, warn, bad, muted."""
    l.setText(text)
    l.setObjectName(name)
    l.style().unpolish(l); l.style().polish(l)


def push(text, fn, main=False, tip=''):
    b = W.QPushButton(text)
    if main: b.setObjectName('main')
    b.setToolTip(tip)
    b.clicked.connect(lambda *_: fn())
    return b


def row(*ws):
    h = W.QHBoxLayout()
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    for w in ws: h.addWidget(w)
    return h


def explain(b):
    return b['name'] + '\n' + '\n'.join('• ' + impose.describe(s['cmd'], s['p']) for s in b['steps'])


# ---------- настройки программы ----------
class Config(dict):
    """Окон может быть несколько: в файл пишется только то, что поменяли в этом."""
    def __init__(self, profiles):
        super().__init__(elements=marks.default_elements(), profile=convert.default_profile(profiles), black=15, theme='system',
                         ui_font='Segoe UI', ui_size=9, suffix='_plate', where='same', folder='', after='ask', start='sheet',
                         updates=True, recent=[], batch={})
        self.update(self.read())
        if self['profile'] not in profiles: self['profile'] = convert.default_profile(profiles)
        for el in self['elements']: el.setdefault('id', uuid.uuid4().hex)

    @staticmethod
    def read():
        try:
            with open(CFG, encoding='utf-8') as f: d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def put(self, **k):
        self.update(k)
        d = self.read()
        d.update(k)
        for old in ('to_cmyk', 'tray_told'): d.pop(old, None)
        try:
            os.makedirs(HOME, exist_ok=True)
            with open(CFG + '.new', 'w', encoding='utf-8') as f: json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(CFG + '.new', CFG)
        except OSError:
            pass


class Space:
    """Папка рабочих копий. Удаляется при выходе; если программа упала, её уберёт следующий запуск."""
    def __init__(self):
        base = tempfile.gettempdir()
        for n in os.listdir(base):
            d = os.path.join(base, n)
            if n.startswith('PDF-plate-tmp-'):
                try:
                    if os.path.exists(os.path.join(d, 'lock')): os.remove(os.path.join(d, 'lock'))      # занят — окно живо
                    shutil.rmtree(d, ignore_errors=True)
                except OSError:
                    pass
        self.dir = tempfile.mkdtemp(prefix='PDF-plate-tmp-')
        self.lock = open(os.path.join(self.dir, 'lock'), 'w')
        self.n = 0

    def new(self):
        self.n += 1
        return os.path.join(self.dir, f'{self.n}.pdf')

    def clear(self, keep=()):
        for n in os.listdir(self.dir):
            p = os.path.join(self.dir, n)
            if n != 'lock' and p not in keep:
                try: os.remove(p)
                except OSError: pass

    def close(self):
        self.lock.close()
        shutil.rmtree(self.dir, ignore_errors=True)


class Win(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP)
        self.setAcceptDrops(True)
        self.path = self.doc = self.pike = self.work = None
        self.page, self.cur, self.items, self.fitted, self.busy = 0, None, {}, True, False
        self.on, self.hist, self.pos, self.saved, self.infos, self.last = set(), [], 0, None, {}, ('', 0)
        self.queue, self.batch, self.job, self.jid = [], None, None, 0
        self.proc = self.conn = None                  # рабочий процесс запускается, когда понадобится
        self.space = Space()
        self.profiles = convert.cmyk_profiles()
        self.cfg = Config(self.profiles)
        self.els = self.cfg['elements']
        self.store = buttons.Store(HOME)
        if not self.store.items and buttons.available():
            try: self.store.from_quite()
            except (ValueError, OSError): pass
        self.sharp = QTimer(self, singleShot=True, interval=180)
        self.sharp.timeout.connect(self.render_sharp)
        self.new, self.news, self.upd_busy, self.upd_stop, self.dlg = None, [], False, False, None
        theme.apply(W.QApplication.instance(), self.cfg['theme'], self.cfg['ui_font'], self.cfg['ui_size'])
        self.build()
        W.QApplication.instance().styleHints().colorSchemeChanged.connect(lambda *_: self.cfg['theme'] == 'system' and self.look())
        self.srv = QLocalServer(self)
        self.srv.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.srv.newConnection.connect(self.asked)
        self.srv.listen(core.PIPE + str(os.getpid()))
        self.poll = QTimer(self, interval=60)
        self.poll.timeout.connect(self.check)
        self.poll.start()
        if getattr(sys, 'frozen', False):
            QTimer.singleShot(2000, self.auto_update)
        self.fill_buttons()
        self.fill_list()
        self.show_props()
        self.look()
        self.update_state()

    # ---- окно ----
    def build(self):
        self.acts = {}

        def act(name, text, fn, keys=(), tip=None, ic=None):
            a = QAction(text, self)
            a.triggered.connect(lambda *_: fn())
            keys = [keys] if isinstance(keys, str) else list(keys)
            a.setShortcuts([QKeySequence(k) for k in keys])
            a.setToolTip((tip or text.rstrip('…')) + (f' ({keys[0]})' if keys else ''))
            a.pic = ic
            self.acts[name] = a
            return a
        act('open', 'Открыть…', self.ask_open, 'Ctrl+O', 'Открыть PDF', 'open')
        act('save', 'Сохранить как…', self.ask_save, ('Ctrl+Shift+S', 'Ctrl+S'), 'Сохранить готовый PDF под новым именем. Исходный файл не меняется', 'save')
        act('batch', 'Несколько файлов…', self.ask_batch, (), 'Обработать сразу много PDF', 'files')
        act('close', 'Закрыть файл', self.close_file, 'Ctrl+W')
        act('quit', 'Выход', self.close, 'Ctrl+Q')
        act('undo', 'Отменить', lambda: self.step(-1), 'Ctrl+Z', None, 'undo')
        act('redo', 'Повторить', lambda: self.step(1), ('Ctrl+Shift+Z', 'Ctrl+Y'), None, 'redo')
        act('set', 'Настройки…', self.settings, 'Ctrl+K', None, 'gear')
        act('prev', 'Предыдущая страница', lambda: self.go(-1), 'PgUp', None, 'prev')
        act('next', 'Следующая страница', lambda: self.go(1), 'PgDown', None, 'next')
        act('minus', 'Мельче', lambda: self.zoom(1 / 1.25), 'Ctrl+-', None, 'minus')
        act('plus', 'Крупнее', lambda: self.zoom(1.25), ('Ctrl+=', 'Ctrl++'), None, 'plus')
        act('fit', 'Весь лист', self.fit, 'Ctrl+0', None, 'fit')
        act('bottom', 'Показать шкалу крупно', self.zoom_bottom, 'Ctrl+1', None, 'marks')
        act('upd', 'Проверить обновления', lambda: self.look_update(True))
        act('about', 'О программе', lambda: W.QMessageBox.information(self, APP, f'{APP}, версия {VERSION}'))
        A = self.acts
        mb = self.menuBar()
        m = mb.addMenu('Файл')
        m.addAction(A['open'])
        self.m_recent = m.addMenu('Недавние')
        self.m_recent.aboutToShow.connect(self.fill_recent)
        for k in ('save', 'batch', None, 'close', 'quit'): m.addAction(A[k]) if k else m.addSeparator()
        m = mb.addMenu('Правка')
        for k in ('undo', 'redo', None, 'set'): m.addAction(A[k]) if k else m.addSeparator()
        m = mb.addMenu('Вид')
        for k in ('fit', 'bottom', 'plus', 'minus', None, 'prev', 'next', None): m.addAction(A[k]) if k else m.addSeparator()
        t = m.addMenu('Тема')
        self.a_theme = {}
        for k, n in THEMES:
            a = self.a_theme[k] = t.addAction(n, lambda k=k: self.option(theme=k))
            a.setCheckable(True)
        m = mb.addMenu('Справка')
        for k in ('upd', 'about'): m.addAction(A[k])

        tb = self.addToolBar('Инструменты')
        tb.setMovable(False)
        tb.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)

        def put(*ks, text=False):
            for k in ks:
                if k is None: tb.addSeparator(); continue
                tb.addAction(A[k])
                if text: tb.widgetForAction(A[k]).setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        put('open', 'save', 'batch', text=True)
        put(None, 'undo', 'redo', None, 'prev', 'next')
        self.e_page = W.QLineEdit(maximumWidth=48)
        self.e_page.setValidator(QIntValidator(1, 99999, self))
        self.e_page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.e_page.setToolTip('Номер страницы')
        self.e_page.returnPressed.connect(lambda: self.go(int(self.e_page.text() or 1) - 1 - self.page))
        tb.addWidget(self.e_page)
        self.l_page = W.QLabel()
        tb.addWidget(self.l_page)
        put(None, 'minus')
        self.l_zoom = W.QLabel(alignment=Qt.AlignmentFlag.AlignCenter, minimumWidth=52)
        tb.addWidget(self.l_zoom)
        put('plus', 'fit', 'bottom')
        gap = W.QWidget()
        gap.setSizePolicy(W.QSizePolicy.Policy.Expanding, W.QSizePolicy.Policy.Preferred)
        tb.addWidget(gap)
        self.b_upd = push('', self.offer_update, True)
        self.a_upd = tb.addWidget(self.b_upd)
        self.a_upd.setVisible(False)
        put('set')

        self.scene = W.QGraphicsScene(self)
        self.view = View(self)
        self.view.setFrameShape(W.QFrame.Shape.NoFrame)
        self.view.setScene(self.scene)
        self.hint = W.QLabel('Перетащите сюда PDF\nили нажмите «Открыть…»', self.view)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        def panel(width):
            side = W.QWidget(objectName='side')
            lay = W.QVBoxLayout(side)
            lay.setContentsMargins(12, 12, 12, 12)
            lay.setSpacing(8)
            sc = W.QScrollArea(widgetResizable=True, minimumWidth=width)
            sc.setWidget(side)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            return sc, lay

        # слева: кнопки размеров и что сделано
        scroll, body = panel(280)
        left = W.QWidget(objectName='side')
        lay = W.QVBoxLayout(left)
        lay.setContentsMargins(0, 12, 0, 12)
        lay.setSpacing(8)
        body.setContentsMargins(12, 0, 12, 0)
        self.e_find = W.QLineEdit(placeholderText='Найти кнопку…', clearButtonEnabled=True)
        self.e_find.textChanged.connect(lambda *_: self.fill_buttons())
        r = row(self.e_find)
        r.setContentsMargins(12, 0, 12, 0)
        lay.addLayout(r)
        self.box = W.QVBoxLayout()
        self.box.setSpacing(8)
        body.addLayout(self.box)
        body.addStretch()
        lay.addWidget(scroll, 1)
        lay.addWidget(W.QFrame(objectName='line'))
        self.l_done = label('', 'muted')
        for w in (label('Сделано', 'head'), self.l_done):
            w.setContentsMargins(12, 0, 12, 0)
            lay.addWidget(w)

        # справа: цвет, шрифты, шкала и подписи
        right, lay = panel(372)
        lay.addWidget(label('Цвет', 'head'))
        self.l_rgb = label()
        lay.addWidget(self.l_rgb)
        self.cb_prof = Combo()
        self.cb_prof.addItems(list(self.profiles))
        self.cb_prof.setCurrentText(self.cfg['profile'] or '')
        self.cb_prof.setToolTip('Профиль для этого файла. Профиль по умолчанию выбирается в настройках')
        lay.addWidget(self.cb_prof)
        self.b_cmyk = push('Перевести RGB в CMYK', self.do_cmyk, True, 'Перевести RGB в выбранный профиль и убрать ICC-метки')
        lay.addWidget(self.b_cmyk)
        lay.addWidget(W.QFrame(objectName='line'))
        lay.addWidget(label('Шрифты', 'head'))
        self.l_font = label()
        lay.addWidget(self.l_font)
        self.b_embed = push('Встроить', lambda: self.do(dict(do='embed')), False, 'Встроить недостающие шрифты из Windows, если ширина букв совпадает')
        self.b_subset = push('Subset', lambda: self.do(dict(do='subset')), False, 'Оставить во встроенных шрифтах только использованные буквы')
        lay.addLayout(row(self.b_embed, self.b_subset))
        lay.addWidget(W.QFrame(objectName='line'))
        lay.addWidget(label('Шкала и подписи', 'head'))
        self.b_marks = push('Поставить набор', self.put_marks, True, 'Поставить всё, что отмечено в настройках')
        self.b_clear = push('Убрать всё', self.clear_marks)
        lay.addLayout(row(self.b_marks, self.b_clear))
        self.list = W.QListWidget(minimumHeight=120)
        self.list.currentRowChanged.connect(lambda r: 0 <= r < len(self.els) and self.select(self.els[r]))
        self.list.itemChanged.connect(self.toggled)
        lay.addWidget(self.list)
        self.b_del = push('Удалить', self.remove, False, 'Удалить элемент из списка совсем')
        lay.addLayout(row(push('+ Текст', self.add_text), push('+ Логотип…', self.add_logo), self.b_del))
        self.props = W.QWidget()
        self.props.setLayout(W.QVBoxLayout())
        self.props.layout().setContentsMargins(0, 4, 0, 0)
        lay.addWidget(self.props)
        lay.addStretch()

        sp = W.QSplitter()
        for w in (left, self.view, right): sp.addWidget(w)
        sp.setHandleWidth(1)
        sp.setStretchFactor(1, 1)
        for i in range(3): sp.setCollapsible(i, False)
        sp.setSizes([280, 790, 372])
        self.setCentralWidget(sp)
        self.bar = W.QProgressBar(maximumWidth=220, textVisible=False)
        self.b_stop = push('Остановить', self.stop)
        self.l_size = W.QLabel()
        self.statusBar().addPermanentWidget(self.bar)
        self.statusBar().addPermanentWidget(self.b_stop)
        self.statusBar().addPermanentWidget(self.l_size)
        self.statusBar().setSizeGripEnabled(False)
        self.bar.hide(); self.b_stop.hide()
        self.resize(1440, 880)
        self.view.setFocus()

    def look(self):
        """Применить тему, шрифт и размер."""
        theme.apply(W.QApplication.instance(), self.cfg['theme'], self.cfg['ui_font'], self.cfg['ui_size'])
        for a in self.acts.values():
            if a.pic: a.setIcon(theme.icon(a.pic))
        for k, a in self.a_theme.items(): a.setChecked(k == self.cfg['theme'])
        self.view.setBackgroundBrush(QColor(theme.now['canvas']))
        big = self.cfg['ui_size'] + 6
        self.hint.setStyleSheet(f'color:{theme.now["text"]};font-size:{big}pt;background:transparent')

    def option(self, **k):
        self.cfg.put(**k)
        if k.keys() & {'theme', 'ui_font', 'ui_size'}: self.look()
        if 'profile' in k: self.cb_prof.setCurrentText(k['profile'])

    def settings(self):
        from settings import Settings
        Settings(self).exec()
        self.fill_buttons()
        self.fill_list()
        self.show_props()
        self.update_state()

    @property
    def info(self):
        return self.infos.get(self.work)

    def update_state(self):
        on, A, n = self.doc is not None, self.acts, len(self.doc) if self.doc is not None else 0
        free = on and not self.busy and not self.batch
        A['save'].setEnabled(free)
        A['close'].setEnabled(on)
        A['undo'].setEnabled(free and self.pos > 0)
        A['redo'].setEnabled(free and self.pos < len(self.hist) - 1)
        A['undo'].setText('Отменить: ' + self.hist[self.pos]['label'] if self.pos else 'Отменить')
        A['undo'].setToolTip(A['undo'].text() + ' (Ctrl+Z)')
        A['prev'].setEnabled(self.page > 0)
        A['next'].setEnabled(self.page < n - 1)
        for k in ('fit', 'bottom', 'plus', 'minus'): A[k].setEnabled(on)
        self.e_page.setEnabled(on)
        self.e_page.setText(str(self.page + 1) if on else '')
        self.l_page.setText(f' / {n} ' if on else ' ')
        self.hint.setVisible(not on)
        self.hint.setGeometry(self.view.rect())
        for b in self.tools: b.setEnabled(free)
        self.b_marks.setEnabled(on)
        self.b_clear.setEnabled(bool(self.on))
        i = self.info
        self.b_cmyk.setEnabled(bool(free and i and i['needs'] and self.profiles))
        self.b_embed.setEnabled(bool(free and i and i['fonts']['missing']))
        self.b_subset.setEnabled(bool(free and i and i['fonts']['full']))
        if not on:
            say(self.l_rgb, 'Откройте файл, программа проверит его на RGB.', 'muted')
            say(self.l_font, 'Здесь будет видно, все ли шрифты встроены.', 'muted')
            self.l_size.setText('')
        elif i is None:
            say(self.l_rgb, 'Проверяю…' if self.busy else 'Файл не проверен.', 'muted')
            say(self.l_font, 'Проверяю…' if self.busy else 'Файл не проверен.', 'muted')
        else:
            t = 'RGB нет.' if not i['needs'] else ('Есть RGB: ' if i['rgb'] else 'RGB нет. Найдено: ') + i['text'] + '.'
            if i['spots']: t += '\nПантоны: ' + ', '.join(i['spots']) + '.'
            say(self.l_rgb, t, 'ok' if not i['needs'] else 'bad' if i['rgb'] else 'warn')
            f = i['fonts']
            if f['missing']: say(self.l_font, f'Не встроены: {", ".join(f["missing"])}.', 'bad')
            elif not f['total']: say(self.l_font, 'Шрифтов в файле нет.', 'ok')
            elif f['full']: say(self.l_font, f'Все встроены ({f["total"]}). Целиком, со всеми буквами: {len(f["full"])}.', 'warn')
            else: say(self.l_font, f'Все встроены ({f["total"]}), только нужные буквы.', 'ok')
        if not self.profiles: say(self.l_rgb, 'CMYK-профили не найдены в Windows, перевод цвета недоступен.', 'bad')
        done = [h['label'] for h in self.hist[1:self.pos + 1]]
        self.l_done.setText('\n'.join([f'{k}. {t}' for k, t in enumerate(done, 1)][-6:]) if done else 'Пока ничего. Файл как был.' if on else 'Файл не открыт.')

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, lambda: self.hint.setGeometry(self.view.rect()))

    def fill_buttons(self):
        """Кнопки по группам: короткие рядом, длинные во всю ширину."""
        while self.box.count():
            w = self.box.takeAt(0).widget()
            if w:
                w.hide(); w.deleteLater()
        self.tools = []
        find = self.e_find.text().lower().split()
        groups = {}
        for b in self.store.items:
            if not b.get('hidden') and all(t in (b['group'] + ' ' + b['name']).lower() for t in find):
                groups.setdefault(b['group'], []).append(b)
        for g, bs in groups.items():
            box = W.QWidget()
            grid = W.QGridLayout(box)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(4)
            for c in range(6): grid.setColumnStretch(c, 1)
            grid.addWidget(label(g, 'head'), 0, 0, 1, 6)
            lines, fm = [[]], self.fontMetrics()
            for b in bs:
                need = fm.horizontalAdvance(b['name']) + 20
                span = 2 if need <= 76 else 3 if need <= 116 else 6
                if sum(n for _, n in lines[-1]) + span > 6: lines.append([])
                lines[-1].append((b, span))
            for y, line in enumerate(lines, 1):
                x = 0
                for b, span in line:
                    if span == 3 and len(line) == 1: span = 6
                    t = Tool(b['name'])
                    why = buttons.problem(b)
                    t.setToolTip(explain(b) if not why else f'{b["name"]}\nНе поддерживается: {why}')
                    t.clicked.connect(lambda *_, b=b: self.do(dict(do='quite', name=b['name'], steps=b['steps'])))
                    if not why: self.tools.append(t)
                    else: t.setEnabled(False)
                    grid.addWidget(t, y, x, 1, span)
                    x += span
            self.box.addWidget(box)
        if not groups:
            self.box.addWidget(label('Ничего не найдено.' if self.store.items else
                                     'Кнопок размеров пока нет. Их можно взять из Quite Imposing или из файла коллеги: Настройки → Кнопки размеров.', 'muted'))
        for b in self.tools: b.setEnabled(self.doc is not None and not self.busy)

    def fill_recent(self):
        self.m_recent.clear()
        for p in self.cfg['recent']:
            self.m_recent.addAction(p.replace('&', '&&'), lambda p=p: self.open(p))
        if not self.cfg['recent']: self.m_recent.addAction('Пусто').setEnabled(False)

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
        if not self.leave(): return
        if self.busy: self.stop()
        work = self.space.new()
        W.QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            shutil.copyfile(path, work)               # дальше работаем с копией: исходный файл свободен
            with fitz.open(work) as d:
                if d.needs_pass: raise ValueError('файл закрыт паролем')
                if not len(d): raise ValueError('в нём нет страниц')
            pikepdf.open(work).close()
        except Exception as e:
            W.QApplication.restoreOverrideCursor()
            try: os.remove(work)
            except OSError: pass
            return W.QMessageBox.warning(self, APP, f'Не удалось открыть файл: {e}')
        W.QApplication.restoreOverrideCursor()
        self.path, self.page, self.fitted, self.on, self.infos, self.cur = path, 0, True, set(), {}, None
        self.load(work)
        self.space.clear(keep=(work,))
        self.hist, self.pos = [], 0
        self.push('открыт')
        self.saved = self.mark()
        self.cb_prof.setCurrentText(self.cfg['profile'] or '')
        self.cfg.put(dir=os.path.dirname(path), recent=([path] + [p for p in self.cfg['recent'] if p != path])[:10])
        self.setWindowTitle(f'{os.path.basename(path)} — {APP}')
        self.fill_list()
        self.show_props()
        self.show_page()
        if self.cfg['start'] == 'marks': self.zoom_bottom()
        self.send('look', src=work)

    def load(self, work):
        """Показывать этот рабочий файл."""
        self.unload()
        self.work, self.doc, self.pike = work, fitz.open(work), pikepdf.open(work)
        self.page = min(self.page, len(self.doc) - 1)

    def unload(self):
        self.scene.clear()
        self.items, self.patch = {}, None
        if self.doc is not None: self.doc.close(); self.pike.close()
        self.work = self.doc = self.pike = None

    def close_file(self):
        if self.batch or not self.leave(): return
        if self.busy: self.stop()
        self.unload()
        self.path, self.hist, self.pos, self.page, self.on, self.cur, self.saved = None, [], 0, 0, set(), None, None
        self.space.clear()
        self.setWindowTitle(APP)
        self.fill_list(); self.show_props(); self.update_state()

    def go(self, d):
        if self.doc is None: return
        n = max(0, min(len(self.doc) - 1, self.page + d))
        if n != self.page:
            self.page = n
            self.show_page()
        self.update_state()

    # ---- изменения и отмена ----
    def mark(self):
        """Отпечаток готового результата, чтобы знать, есть ли несохранённое."""
        return self.work, json.dumps([e for e in self.els if e['id'] in self.on], sort_keys=True)

    def push(self, name, tag=''):
        """Запомнить состояние. Подряд идущие правки одного поля — одна запись."""
        if self.doc is None: return
        s = dict(work=self.work, on=set(self.on), els=copy.deepcopy(self.els), label=name)
        same = tag and self.last[0] == tag and time.time() - self.last[1] < 1.5 and self.pos == len(self.hist) - 1 and self.pos > 0
        self.hist = self.hist[:self.pos + (0 if same else 1)] + [s]
        self.pos = len(self.hist) - 1
        self.last = (tag, time.time())
        self.update_state()

    def step(self, d):
        if self.busy or not 0 <= self.pos + d < len(self.hist): return
        self.pos += d
        self.last = ('', 0)
        s = self.hist[self.pos]
        self.els, self.on = copy.deepcopy(s['els']), set(s['on'])
        self.cfg.put(elements=self.els)
        cur = self.cur and self.cur['id']
        self.cur = next((e for e in self.els if e['id'] == cur), None)
        if s['work'] != self.work: self.load(s['work'])
        self.show_page()
        self.fill_list()
        self.show_props()
        self.update_state()

    def leave(self):
        """Можно ли бросить текущий файл."""
        if self.busy and self.job['do'] == 'save':
            B = W.QMessageBox.StandardButton
            return W.QMessageBox.question(self, APP, 'Файл ещё записывается. Прервать?') == B.Yes
        if self.doc is None or self.mark() == self.saved: return True
        m = W.QMessageBox(W.QMessageBox.Icon.Question, APP, f'Сохранить изменения в «{os.path.basename(self.path)}»?', parent=self)
        m.setInformativeText('Готовый файл запишется под новым именем.')
        y = m.addButton('Сохранить как…', W.QMessageBox.ButtonRole.AcceptRole)
        n = m.addButton('Не сохранять', W.QMessageBox.ButtonRole.DestructiveRole)
        m.addButton('Отмена', W.QMessageBox.ButtonRole.RejectRole)
        m.exec()
        if m.clickedButton() is y: self.ask_save()    # окно остаётся, пока файл не записан
        return m.clickedButton() is n

    def do(self, act):
        """Изменить файл по кнопке."""
        if self.doc is None or self.busy or self.batch: return
        act.setdefault('name', '')
        self.send('act', src=self.work, dst=self.space.new(), acts=[act], name=self.stem(), tmp=self.space.dir)

    def stem(self):
        return os.path.splitext(os.path.basename(self.path))[0]

    def do_cmyk(self):
        self.do(dict(do='cmyk', profile=self.profiles.get(self.cb_prof.currentText()), black=self.cfg['black'] / 100))

    def put_marks(self):
        want = {e['id'] for e in self.els if e['enabled']}
        if not want: return W.QMessageBox.information(self, APP, 'В наборе ничего не отмечено. Настройки → Шкала и подписи.')
        if want <= self.on: return self.statusBar().showMessage('Набор уже стоит', 4000)
        self.on |= want
        self.draw_all()
        self.fill_list()
        self.push('Поставлен набор')

    def clear_marks(self):
        self.on = set()
        self.draw_all()
        self.fill_list()
        self.push('Убраны шкала и подписи')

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
        self.l_size.setText(f'{r.width / marks.MM:.0f} × {r.height / marks.MM:.0f} мм   ')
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
        if self.doc is not None:
            self.fitted = True
            self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self.sharp.start()

    def zoom(self, k):
        if self.doc is not None and .03 < self.view.transform().m11() * k < 60:
            self.view.scale(k, k)
            self.fitted = False
            self.sharp.start()

    def zoom_bottom(self):
        if self.doc is None: return
        w, h = self.size_pt
        self.fitted = False
        self.view.fitInView(QRectF(w / 2 - 170, h - 75, 400, 78), Qt.AspectRatioMode.KeepAspectRatio)
        self.sharp.start()

    def render_sharp(self):
        """Перерисовать видимую часть листа и элементы под текущее увеличение."""
        if self.doc is None: return
        self.l_zoom.setText(f'{self.view.transform().m11() * 72 / self.view.logicalDpiX():.0%}')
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
        return dict(name=self.stem(), number=self.page + 1, count=len(self.doc),
                    dims=dims, inks=inks)

    def draw_all(self):
        for it in self.items.values(): self.scene.removeItem(it)
        self.items = {}
        for el in self.els: self.draw(el)

    def draw(self, el):
        """(Пере)создать элемент на экране. Рисуется тем же кодом, что и в готовый файл."""
        if self.doc is None: return
        it = self.items.pop(el['id'], None)
        if it: self.scene.removeItem(it)
        if el['id'] not in self.on or not marks.applies(el, self.page + 1, len(self.doc)): return
        try:
            pdf = pikepdf.new()
            prof = self.profiles.get(self.cb_prof.currentText())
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
        self.items[el['id']] = it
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
        self.cfg.put(elements=self.els)
        self.push('Сдвиг: ' + el['name'])
    # ---- список элементов ----
    def fill_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        for el in self.els:
            i = W.QListWidgetItem(el['name'])
            i.setFlags(i.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            i.setCheckState(Qt.CheckState.Checked if el['id'] in self.on else Qt.CheckState.Unchecked)
            self.list.addItem(i)
        if self.cur is not None:
            self.list.setCurrentRow(next((k for k, e in enumerate(self.els) if e is self.cur), -1))
        self.list.blockSignals(False)
        self.list.setFixedHeight(min(260, max(60, self.list.sizeHintForRow(0) * max(1, len(self.els)) + 8)))

    def select(self, el):
        self.cur = el
        self.list.blockSignals(True)
        self.list.setCurrentRow(next(k for k, e in enumerate(self.els) if e is el))
        self.list.blockSignals(False)
        for it in self.items.values(): it.setSelected(it.el is el)
        self.show_props()

    def toggled(self, i):
        el = self.els[self.list.row(i)]
        on = i.checkState() == Qt.CheckState.Checked
        if self.doc is None:
            self.statusBar().showMessage('Сначала откройте файл', 4000)
            return self.fill_list()
        if (el['id'] in self.on) != on:
            (self.on.add if on else self.on.discard)(el['id'])
            self.draw(el)
            self.push(('Поставлено: ' if on else 'Убрано: ') + el['name'])

    def add(self, el):
        el.update(id=uuid.uuid4().hex, enabled=False)
        self.els.append(el)
        self.cur = el
        if self.doc is not None: self.on.add(el['id'])
        self.fill_list()
        self.draw(el)
        self.select(el)
        self.cfg.put(elements=self.els)
        self.push('Добавлено: ' + el['name'])

    def add_text(self):
        self.add(marks.new_text())

    def add_logo(self):
        p, _ = W.QFileDialog.getOpenFileName(self, 'Логотип', self.cfg.get('logo_dir', ''),
                                             'Картинки и PDF (*.pdf *.ai *.png *.jpg *.jpeg *.tif *.tiff *.bmp)')
        if p:
            self.cfg.put(logo_dir=os.path.dirname(p))
            self.add(marks.new_image(p))

    def remove(self):
        if self.cur is None: return
        name = self.cur['name']
        self.els[:] = [e for e in self.els if e is not self.cur]
        self.on.discard(self.cur['id'])
        self.cur = None
        self.draw_all()
        self.fill_list()
        self.show_props()
        self.cfg.put(elements=self.els)
        self.push('Удалено: ' + name)

    def reset(self):
        self.els = marks.default_elements()
        for e in self.els: e['id'] = uuid.uuid4().hex
        self.on, self.cur = set(), None
        self.draw_all()
        self.fill_list()
        self.show_props()
        self.cfg.put(elements=self.els)
        self.push('Исходный набор')

    # ---- настройки элемента ----
    def changed(self, key, v):
        self.cur[key] = v
        self.draw(self.cur)
        self.cfg.put(elements=self.els)
        if self.cur['id'] in self.on: self.push('Правка: ' + self.cur['name'], self.cur['id'] + key)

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
            return f.addRow(label('Выберите элемент в списке или на листе. На листе его можно двигать мышкой.', 'muted'))

        def num(key, lo, hi, step=1.0, suf='', dec=1):
            s = DSpin(minimum=lo, maximum=hi, singleStep=step, suffix=suf, decimals=dec)
            s.setValue(float(el[key]))
            s.setKeyboardTracking(False)
            s.valueChanged.connect(lambda v: self.changed(key, v))
            return s

        def combo(key, opts):
            c = Combo()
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
        f.addRow(label(el['name'], 'head'))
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
            c = FontCombo(el['font'])
            c.currentFontChanged.connect(lambda q: self.changed('font', q.family()))
            f.addRow('Шрифт', c)
            k = W.QCheckBox('Жирный')
            k.setChecked(bool(el['bold']))
            k.toggled.connect(lambda v: self.changed('bold', v))
            f.addRow('Размер', pair(num('size', 2, 500, 1, ' пт'), k))
        if t == 'text':
            c = Combo()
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
                    s = Spin(minimum=0, maximum=100, prefix=n + ' ')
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
            f.addRow(label('Ставится в масштабе 1:1: поля в 1–4 пикселя рекордера нельзя менять по размеру. Лишнее слева обрежет край листа.', 'muted'))
        f.addRow('От точки листа', combo('ref', REF))
        f.addRow('Точка элемента', combo('obj', REF))
        f.addRow('Сдвиг вправо, вверх', pair(num('dx', -3000, 3000, 1, ' мм'), num('dy', -3000, 3000, 1, ' мм')))
        if t != 'wedge':
            f.addRow('Поворот', num('rotation', -360, 360, 90, '°', 0))
        f.addRow('Страницы', combo('pages', PAGES))
        k = W.QCheckBox('Входит в набор')
        k.setToolTip('Ставится кнопкой «Поставить набор»')
        k.setChecked(bool(el['enabled']))
        k.toggled.connect(lambda v: (el.update(enabled=v), self.cfg.put(elements=self.els)))
        f.addRow(k)
    # ---- фоновая работа ----
    def end_worker(self):
        if self.proc is not None:
            self.proc.terminate()
            self.proc.join(3)
            self.conn.close()
        self.proc = self.conn = None

    def send(self, do, **k):
        if self.proc is None or not self.proc.is_alive():
            self.end_worker()
            self.conn, child = mp.Pipe()
            self.proc = mp.Process(target=core.worker, args=(child,), daemon=True)
            self.proc.start()
            child.close()
        self.jid += 1
        self.job = dict(k, do=do, id=self.jid)
        self.busy = True
        self.bar.setRange(0, 0); self.bar.show(); self.b_stop.show()
        self.statusBar().showMessage(dict(look='Проверяю файл…', act='Выполняю…', save='Записываю…')[do])
        self.conn.send(self.job)
        self.update_state()

    def asked(self):
        """Просьба закрыться от удаления программы."""
        s = self.srv.nextPendingConnection()

        def read():
            if s.canReadLine() and bytes(s.readLine()).strip() == b'quit': QTimer.singleShot(0, self.quit)
        s.readyRead.connect(read)
        s.disconnected.connect(s.deleteLater)
        read()

    def quit(self):
        self.saved = self.mark()
        self.stop()
        self.close()

    # ---- обновление ----
    def auto_update(self):
        if self.cfg['updates'] and time.time() - self.cfg.get('upd_time', 0) > 6 * 3600: self.look_update(False)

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
        if self.mark() != self.saved and self.doc is not None:
            return W.QMessageBox.information(self, APP, 'Сначала сохраните изменения в открытом файле.')
        if core.others():
            return W.QMessageBox.information(self, APP, 'Открыто ещё одно окно программы. Сохраните в нём файл и закройте его, потом нажмите «Обновить».')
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
                self.cfg.put(upd_time=time.time() if v is None else 0)
                self.new = v
                self.a_upd.setVisible(v is not None)
                if v:
                    self.b_upd.setText('Обновить до ' + v['version'])
                if loud:
                    if v: self.offer_update()
                    else: W.QMessageBox.information(self, APP, f'У вас последняя версия: {VERSION}.')
            elif what == 'ready' and v:
                try: updater.install(v)
                except OSError as e:
                    W.QMessageBox.warning(self, APP, f'Не удалось запустить установщик: {e}')
                    continue
                self.saved = self.mark()
                self.close()
                return
            elif what == 'error' and loud:
                W.QMessageBox.warning(self, APP, f'Обновление не получилось: {v}.')
    def check(self):
        self.check_news()
        if not self.poll.isActive(): return
        try:
            while self.conn is not None and self.conn.poll():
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
        dst = (self.job or {}).get('dst')
        self.end_worker()
        if self.busy and dst and os.path.exists(dst + '.part'):
            try: os.remove(dst + '.part')
            except OSError: pass
        self.batch, self.queue = None, []
        self.idle()
        self.statusBar().showMessage('Остановлено', 5000)

    def marks_act(self, els, profile):
        return dict(do='marks', elements=els, profile=self.profiles.get(profile))

    def folder(self, src):
        """Куда предлагать сохранять."""
        w = self.cfg['where']
        d = self.cfg['folder'] if w == 'fixed' else self.cfg.get('last', '') if w == 'last' else ''
        return d if d and os.path.isdir(d) else os.path.dirname(src)

    def ask_save(self):
        if self.doc is None or self.busy: return
        base = os.path.join(self.folder(self.path), self.stem() + self.cfg['suffix'] + '.pdf')
        p, _ = W.QFileDialog.getSaveFileName(self, 'Сохранить готовый PDF как', base, 'PDF (*.pdf)')
        if not p: return
        if os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(self.path)):
            return W.QMessageBox.warning(self, APP, 'Это исходный файл. Выберите другое имя, чтобы он остался целым.')
        self.cfg.put(last=os.path.dirname(p))
        els = [copy.deepcopy(e) for e in self.els if e['id'] in self.on]
        self.saving = self.mark()
        self.send('save', src=self.work, dst=p, acts=[self.marks_act(els, self.cb_prof.currentText())] if els else [], name=self.stem(), tmp=self.space.dir)

    def ask_batch(self):
        fs, _ = W.QFileDialog.getOpenFileNames(self, 'Выберите PDF', self.cfg.get('dir', ''), 'PDF (*.pdf)')
        if fs: self.run_batch(fs)

    def run_batch(self, files):
        from settings import Batch
        if self.busy: return self.statusBar().showMessage('Дождитесь конца обработки файла', 4000)
        d = Batch(self, files)
        if d.exec() != d.DialogCode.Accepted: return
        acts, out = d.result_acts()
        self.queue, self.batch = list(files), dict(out=out, acts=acts, ok=0, bad=[], warn=[], n=len(files))
        self.next_file()

    def next_file(self):
        if not self.queue:
            b, self.batch = self.batch, None
            self.update_state()
            t = f'Готово файлов: {b["ok"]} из {b["n"]}.'
            if b['bad']: t += '\n\nНе получилось:\n' + '\n'.join(b['bad'])
            if b['warn']: t += '\n\nОбратите внимание:\n' + '\n'.join(b['warn'])
            return self.tell(t, b['out'])
        src = self.queue.pop(0)
        name = os.path.splitext(os.path.basename(src))[0]
        stem, i = os.path.join(self.batch['out'], name + self.cfg['suffix']), 1
        dst = stem + '.pdf'
        while os.path.exists(dst):
            i += 1
            dst = f'{stem} ({i}).pdf'
        self.send('save', src=src, dst=dst, acts=self.batch['acts'], name=name, tmp=self.space.dir)

    def finished(self, good, res):
        job = self.job
        name = os.path.basename(job['src'])
        if self.batch:
            if good:
                self.batch['ok'] += 1
                self.batch['warn'] += [f'{name}: {w}' for w in res['warnings']]
            else:
                self.batch['bad'].append(f'{name}: {res}')
            return self.next_file()
        if not good:
            return W.QMessageBox.warning(self, APP, {'look': 'Проверить файл не удалось: ', 'act': 'Файл не изменён: ',
                                                     'save': 'Не удалось сохранить: '}[job['do']] + res)
        note = '\n'.join(w[:1].upper() + w[1:] for w in res['warnings'])
        if job['do'] == 'save':
            self.saved = self.saving
            t = 'Готово: ' + os.path.basename(job['dst'])
            return self.tell(t + ('\n\nОбратите внимание:\n' + note if note else ''), job['dst'], bool(note))
        new = job['dst'] if res['done'] else job['src']
        self.infos[new] = res['info']
        if job['do'] == 'act':
            if res['done']:
                self.load(new)
                self.show_page()
                self.push(res['done'][0])
                self.statusBar().showMessage('Готово: ' + res['done'][0], 6000)
            elif not note: note = 'Менять нечего, файл остался как был.'
            if note: W.QMessageBox.information(self, APP, note)
        for el in self.els:
            if el['type'] == 'seps': self.draw(el)
        self.update_state()

    def tell(self, text, target, loud=False):
        """Файл записан: показать, открыть или промолчать, как выбрано в настройках."""
        go = lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        if self.cfg['after'] != 'ask' and not loud and os.path.isfile(target):
            self.statusBar().showMessage(text, 10000)
            return go() if self.cfg['after'] == 'open' else None
        m = W.QMessageBox(W.QMessageBox.Icon.Information, APP, text, parent=self)
        o = m.addButton('Открыть', W.QMessageBox.ButtonRole.AcceptRole)
        m.addButton('Закрыть', W.QMessageBox.ButtonRole.RejectRole)
        m.exec()
        if m.clickedButton() is o: go()

    def closeEvent(self, e):
        if self.batch and W.QMessageBox.question(self, APP, 'Файлы ещё обрабатываются. Прервать и выйти?') != W.QMessageBox.StandardButton.Yes \
                or not self.batch and not self.leave():
            return e.ignore()
        self.poll.stop()
        if self.busy: self.stop()
        self.end_worker()
        self.srv.close()
        self.unload()
        self.space.close()
        super().closeEvent(e)


def start(args):
    app = W.QApplication(sys.argv[:1])
    app.setStyle('Fusion')
    app.setWindowIcon(QIcon(os.path.join(marks.ASSETS, 'icon.png')))
    win = Win()
    win.show()
    for a in args:
        if a.lower().endswith('.pdf') and os.path.exists(a):
            win.open(os.path.abspath(a))
            break
    return app, win
