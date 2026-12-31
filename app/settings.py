"""Окно настроек и выбор действий для нескольких файлов. Настройки действуют сразу, без «ОК»."""
import copy
import os
import sys
from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6 import QtWidgets as W
import buttons
import convert
import rules
import strip
import updater
from version import VERSION
from window import APP, THEMES, Combo, DSpin, FontCombo, Spin, explain, label, push, row, say


def choice(opts, now, fn):
    c = Combo()
    for v, t in opts: c.addItem(t, v)
    c.setCurrentIndex(max(0, c.findData(now)))
    c.currentIndexChanged.connect(lambda *_: fn(c.currentData()))
    return c


class Settings(W.QDialog):
    def __init__(self, win, page=0):
        super().__init__(win)
        self.win, self.cfg = win, win.cfg
        self.setWindowTitle('Настройки')
        self.resize(780, 560)
        lay = W.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.nav = W.QListWidget(objectName='nav')
        self.nav.setFixedWidth(180)
        self.pages = W.QStackedWidget()
        for name, make in (('Вид', self.view), ('Цвет', self.colour), ('Кнопки размеров', self.sizes), ('Шкала и подписи', self.marks),
                           ('Горячие клавиши', self.keys),
                           ('Сохранение', self.saving), ('Обновление', self.update_page), ('Программа', self.program)):
            i = W.QListWidgetItem(name, self.nav)
            i.setSizeHint(QSize(150, self.fontMetrics().height() + 18))
            w = W.QWidget()
            v = W.QVBoxLayout(w)
            v.setContentsMargins(22, 18, 22, 12)
            v.setSpacing(10)
            h = label(name, 'head')
            f = h.font()
            f.setPointSize(self.cfg['ui_size'] + 4)
            h.setFont(f)
            v.addWidget(h)
            make(v)
            self.pages.addWidget(w)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(page)
        right = W.QVBoxLayout()
        right.addWidget(self.pages, 1)
        b = push('Закрыть', self.accept, True)
        r = row(b)
        r.insertStretch(0)
        r.setContentsMargins(22, 0, 22, 16)
        right.addLayout(r)
        lay.addWidget(self.nav)
        lay.addLayout(right, 1)

    @staticmethod
    def form(v):
        f = W.QFormLayout()
        f.setSpacing(10)
        f.setFieldGrowthPolicy(f.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        v.addLayout(f)
        return f

    # ---- вид ----
    def view(self, v):
        f = self.form(v)
        f.addRow('Тема', choice(THEMES, self.cfg['theme'], lambda x: self.win.option(theme=x)))
        c = FontCombo(self.cfg['ui_font'])
        c.currentFontChanged.connect(lambda q: self.win.option(ui_font=q.family()))
        f.addRow('Шрифт программы', c)
        s = Spin(minimum=8, maximum=14, suffix=' пт')
        s.setValue(self.cfg['ui_size'])
        s.valueChanged.connect(lambda x: self.win.option(ui_size=x))
        f.addRow('Размер шрифта', s)
        f.addRow('При открытии показать', choice([('sheet', 'Весь лист'), ('marks', 'Низ листа крупно, где шкала')], self.cfg['start'],
                                                 lambda x: self.win.option(start=x)))
        v.addWidget(W.QFrame(objectName='line'))
        f = self.form(v)
        f.addRow('Миниатюры страниц', choice([*strip.PLACES, ('off', 'Не показывать')], self.cfg['strip'] if self.cfg['strip_on'] else 'off',
                                             lambda x: self.win.option(strip_on=False) if x == 'off' else self.win.option(strip=x, strip_on=True)))
        f.addRow('Размер миниатюр', choice([(k, n) for k, n, _ in strip.SIZES], self.cfg['strip_size'], lambda x: self.win.option(strip_size=x)))
        k = W.QCheckBox('Показывать цветоделение и на миниатюрах')
        k.setChecked(bool(self.cfg['strip_inks']))
        k.toggled.connect(lambda x: self.win.option(strip_inks=x))
        v.addWidget(k)
        v.addWidget(label('Лента видна, когда в файле больше одной страницы. Показать или скрыть её: F4.', 'muted'))
        v.addStretch()

    # ---- цвет ----
    def colour(self, v):
        f = self.form(v)
        P = self.win.profiles
        c = choice([(p, p) for p in P], self.cfg['profile'], lambda x: self.win.option(profile=x))
        c.setEnabled(bool(P))
        f.addRow('Профиль по умолчанию', c)
        s = Spin(minimum=0, maximum=40, suffix=' %')
        s.setValue(int(self.cfg['black']))
        s.valueChanged.connect(lambda x: self.win.option(black=x))
        f.addRow('Чёрный RGB → K100, до', s)
        v.addWidget(label('Текст и вектор, где R, G и B не выше этого значения, станут чистым чёрным K=100. '
                          'Для отдельного файла профиль можно сменить в правой панели, на настройку это не влияет.', 'muted'))
        v.addWidget(W.QFrame(objectName='line'))
        f = self.form(v)
        o = Spin(minimum=50, maximum=100, suffix=' % K')
        o.setValue(int(self.cfg['over']))
        o.valueChanged.connect(lambda x: self.win.option(over=x))
        f.addRow('Чёрный оверпринт, от', o)
        for key, t in (('over_auto', 'Включать чёрный оверпринт сразу при открытии файла'), ('warn_spots', 'Предупреждать о пантонах при открытии файла')):
            k = W.QCheckBox(t)
            k.setChecked(bool(self.cfg[key]))
            k.toggled.connect(lambda x, key=key: self.win.option(**{key: x}))
            v.addWidget(k)
        if not P:
            v.addWidget(label('CMYK-профили не найдены в Windows.', 'bad'))
        elif not any(p in P for p in convert.GOOD):
            v.addWidget(label('На этом ПК нет Coated FOGRA39 или ISO Coated v2. Проверьте, что выбран нужный профиль: от него зависит цвет.', 'warn'))
        v.addStretch()

    # ---- кнопки размеров ----
    def sizes(self, v):
        v.addWidget(label('Галочка — кнопка видна на панели. Двойной щелчок — переименовать.', 'muted'))
        self.tree = W.QTreeWidget(headerHidden=True, rootIsDecorated=False)
        self.tree.setIndentation(14)
        v.addWidget(self.tree, 1)
        self.fill_tree()
        self.tree.itemChanged.connect(self.edited)
        v.addLayout(row(push('Новый размер…', self.new_size), push('Выше', lambda: self.move_button(-1)), push('Ниже', lambda: self.move_button(1)),
                        push('Удалить', self.drop)))
        q = push('Взять из Quite Imposing', self.from_quite)
        q.setEnabled(buttons.available())
        v.addLayout(row(q, push('Сохранить в файл…', self.export), push('Загрузить из файла…', self.load)))
        self.l_miss = label('', 'warn')
        v.addWidget(self.l_miss)
        self.missing()

    def missing(self):
        m = self.win.store.missing()
        self.l_miss.setText('Не найдены подложки: ' + ', '.join(m) if m else '')
        self.l_miss.setVisible(bool(m))

    def fill_tree(self, cur=None):
        self.tree.blockSignals(True)
        self.tree.clear()
        top = {}
        for b in self.win.store.items:
            if b['group'] not in top:
                g = top[b['group']] = W.QTreeWidgetItem(self.tree, [b['group']])
                g.setFlags(Qt.ItemFlag.ItemIsEnabled)
                g.setExpanded(True)
            i = W.QTreeWidgetItem(top[b['group']], [b['name']])
            i.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
            i.setCheckState(0, Qt.CheckState.Unchecked if b.get('hidden') else Qt.CheckState.Checked)
            i.setToolTip(0, explain(b) if not buttons.problem(b) else 'Не поддерживается: ' + buttons.problem(b))
            i.button = b
            if b is cur: self.tree.setCurrentItem(i)
        self.tree.blockSignals(False)

    def keep(self, items, cur=None):
        try: self.win.store.change(items)
        except OSError as e: W.QMessageBox.warning(self, APP, f'Не удалось записать кнопки: {e}')
        self.fill_tree(cur)
        self.missing()

    def edited(self, i, _):
        b, name = i.button, i.text(0).strip()
        b['name'] = name or b['name']
        b['hidden'] = i.checkState(0) != Qt.CheckState.Checked
        if not name: i.setText(0, b['name'])
        try: self.win.store.change(self.win.store.items)
        except OSError as e: W.QMessageBox.warning(self, APP, f'Не удалось записать кнопки: {e}')

    def picked(self):
        return getattr(self.tree.currentItem(), 'button', None)

    def move_button(self, d):
        b, L = self.picked(), list(self.win.store.items)
        if b is None: return
        same = [k for k, x in enumerate(L) if x['group'] == b['group']]
        k = next(n for n, i in enumerate(same) if L[i] is b)
        if 0 <= k + d < len(same):
            L[same[k]], L[same[k + d]] = L[same[k + d]], L[same[k]]
            self.keep(L, b)

    def drop(self):
        b = self.picked()
        if b is not None and W.QMessageBox.question(self, APP, f'Удалить кнопку «{b["name"]}»?') == W.QMessageBox.StandardButton.Yes:
            self.keep([x for x in self.win.store.items if x is not b])

    def new_size(self):
        d = W.QDialog(self)
        d.setWindowTitle('Новый размер')
        f = W.QFormLayout(d)
        w, h = (DSpin(minimum=10, maximum=5000, decimals=1, suffix=' мм') for _ in range(2))
        w.setValue(700); h.setValue(500)
        n = W.QLineEdit(placeholderText='например, 700-500')
        f.addRow('Ширина', w); f.addRow('Высота', h); f.addRow('Название', n)
        f.addRow(label('Страница встанет по центру, без масштаба: лишнее обрежется, недостающее станет полем.', 'muted'))
        f.addRow(push('Добавить', d.accept, True))
        if d.exec() == d.DialogCode.Accepted:
            b = buttons.size_button(n.text().strip() or f'{w.value():g}-{h.value():g}', w.value(), h.value())
            self.keep(self.win.store.items + [b], b)

    def from_quite(self):
        if self.win.store.items and W.QMessageBox.question(
                self, APP, 'Взять кнопки из Quite Imposing заново? Переименования и порядок вернутся как в Quite. '
                'Скрытые кнопки и ваши размеры останутся.') != W.QMessageBox.StandardButton.Yes: return
        try: self.win.store.from_quite()
        except (ValueError, OSError) as e: return W.QMessageBox.warning(self, APP, f'Не получилось: {e}')
        self.fill_tree(); self.missing()

    def export(self):
        p, _ = W.QFileDialog.getSaveFileName(self, 'Сохранить кнопки', 'Кнопки размеров.plate', 'Кнопки (*.plate)')
        if p:
            try: self.win.store.export(p)
            except OSError as e: W.QMessageBox.warning(self, APP, f'Не удалось записать: {e}')

    def load(self):
        p, _ = W.QFileDialog.getOpenFileName(self, 'Загрузить кнопки', '', 'Кнопки (*.plate)')
        if not p or self.win.store.items and W.QMessageBox.question(self, APP, 'Заменить все нынешние кнопки кнопками из файла?') \
                != W.QMessageBox.StandardButton.Yes: return
        try: self.win.store.load(p)
        except (ValueError, OSError) as e: return W.QMessageBox.warning(self, APP, f'Не получилось: {e}')
        self.fill_tree(); self.missing()

    # ---- шкала и подписи ----
    def marks(self, v):
        v.addWidget(label('Что ставит кнопка «Поставить набор». Тексты, шрифты и место каждого элемента меняются в правой панели окна.', 'muted'))
        self.set = W.QListWidget()
        v.addWidget(self.set, 1)
        self.fill_set()
        self.set.itemChanged.connect(self.set_changed)
        v.addLayout(row(push('Вернуть набор как в PitStop', self.reset)))

    def fill_set(self):
        self.set.blockSignals(True)
        self.set.clear()
        for e in self.win.els:
            i = W.QListWidgetItem(e['name'])
            i.setFlags(i.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            i.setCheckState(Qt.CheckState.Checked if e['enabled'] else Qt.CheckState.Unchecked)
            self.set.addItem(i)
        self.set.blockSignals(False)

    def set_changed(self, i):
        self.win.els[self.set.row(i)]['enabled'] = i.checkState() == Qt.CheckState.Checked
        self.cfg.put(elements=self.win.els)

    def reset(self):
        if W.QMessageBox.question(self, APP, 'Вернуть исходный набор? Ваши правки, тексты и логотипы из списка пропадут.') \
                == W.QMessageBox.StandardButton.Yes:
            self.win.reset()
            self.fill_set()

    # ---- горячие клавиши ----
    def keys(self, v):
        v.addWidget(label('Выберите команду и нажмите сочетание. Его можно дать и действию, и любой кнопке размера.', 'muted'))
        self.ktree = W.QTreeWidget(headerHidden=True, rootIsDecorated=False, columnCount=2)
        self.ktree.header().setStretchLastSection(True)
        v.addWidget(self.ktree, 1)
        self.kedit = W.QKeySequenceEdit()
        self.kedit.setMaximumSequenceLength(1)
        self.kedit.setClearButtonEnabled(True)
        self.b_key = push('Назначить', self.set_key, True)
        v.addLayout(row(self.kedit, self.b_key, push('Убрать', lambda: self.put_key('')), push('Как было', lambda: self.put_key(None))))
        self.l_key = label('', 'bad')
        v.addWidget(self.l_key)
        self.ktree.currentItemChanged.connect(lambda i, _: (self.kedit.setKeySequence(QKeySequence(i.text(1) if i else '')), self.l_key.setText('')))
        self.fill_keys()

    def fill_keys(self, at=None):
        self.ktree.clear()
        q = W.QTreeWidgetItem(self.ktree, ['Команды'])
        A = self.win.acts
        for k, a in A.items():
            i = W.QTreeWidgetItem(q, [a.tip if k in ('undo', 'redo') else a.text().rstrip('…'), a.shortcut().toString()])
            i.what = k
            if k == at: self.ktree.setCurrentItem(i)
        groups = {}
        for b in self.cfg['actions'] + self.win.store.items:
            if 'auto' not in b and buttons.problem(b): continue
            g = b.get('group', 'Действия')
            if g not in groups: groups[g] = W.QTreeWidgetItem(self.ktree, [g])
            i = W.QTreeWidgetItem(groups[g], [b['name'], b.get('key', '')])
            i.what = b
            if b is at: self.ktree.setCurrentItem(i)
        for i in [q, *groups.values()]:
            i.setFlags(Qt.ItemFlag.ItemIsEnabled)
            i.setExpanded(True)
        self.ktree.setColumnWidth(0, 330)

    def set_key(self):
        s = self.kedit.keySequence()
        if s.isEmpty(): return
        what = getattr(self.ktree.currentItem(), 'what', None)
        busy = self.win.key_owner(s, what)
        if busy: return self.l_key.setText(f'{s.toString()} уже занято: «{busy}». Сначала уберите его там.')
        self.put_key(s.toString())

    def put_key(self, t):
        """t: сочетание, пусто — без клавиш, None — как было изначально."""
        what = getattr(self.ktree.currentItem(), 'what', None)
        if what is None: return self.l_key.setText('Сначала выберите команду в списке.')
        self.l_key.setText('')
        if isinstance(what, str):
            keys = dict(self.cfg['keys'])
            keys.pop(what, None)
            if t is not None: keys[what] = t
            self.cfg.put(keys=keys)
            self.win.set_keys()
        else:
            what.pop('key', None)
            if t: what['key'] = t
            if 'auto' in what: self.cfg.put(actions=self.cfg['actions'])
            else: self.keep(self.win.store.items)
            self.win.fill_buttons()
        self.fill_keys(what)

    # ---- сохранение ----
    def saving(self, v):
        f = self.form(v)
        e = W.QLineEdit(self.cfg['suffix'])
        e.setMaxLength(40)
        e.setPlaceholderText('ничего')

        def suffix():
            t = ''.join(c for c in e.text() if c not in '\\/:*?"<>|')
            if t != e.text(): e.setText(t)
            self.win.option(suffix=t)
        e.editingFinished.connect(suffix)
        f.addRow('Добавлять к имени файла', e)
        self.b_dir = push('', self.pick_dir)

        def where(x):
            self.win.option(where=x)
            self.show_dir()
            if x == 'fixed' and not self.cfg['folder']: self.pick_dir()
        f.addRow('Предлагать папку', choice([('same', 'Где лежит исходный файл'), ('last', 'Куда сохраняли в прошлый раз'), ('fixed', 'Всегда эту:')],
                                            self.cfg['where'], where))
        f.addRow('', self.b_dir)
        self.show_dir()
        f.addRow('После сохранения', choice([('ask', 'Показать сообщение'), ('open', 'Сразу открыть готовый файл'), ('none', 'Ничего')],
                                            self.cfg['after'], lambda x: self.win.option(after=x)))
        v.addWidget(label('Исходный файл программа не меняет и не занимает: она работает с его копией.', 'muted'))
        v.addStretch()

    def show_dir(self):
        self.b_dir.setText(self.cfg['folder'] or 'Выбрать папку…')
        self.b_dir.setEnabled(self.cfg['where'] == 'fixed')

    def pick_dir(self):
        d = W.QFileDialog.getExistingDirectory(self, 'Папка для готовых файлов', self.cfg['folder'])
        if d: self.win.option(folder=d)
        self.show_dir()

    # ---- обновление ----
    def update_page(self, v):
        self.l_ver = label(f'Сейчас стоит {VERSION}.')
        v.addWidget(self.l_ver)
        self.vers = W.QListWidget()
        self.vers.setFixedWidth(210)
        self.notes = W.QPlainTextEdit(readOnly=True)
        v.addLayout(row(self.vers, self.notes), 1)
        self.vers.currentItemChanged.connect(lambda *_: self.pick_version())
        self.b_ver = push('', self.set_version, True)
        self.b_ver.setEnabled(False)
        self.b_ver.setText('Поставить')
        self.b_ver.setMinimumWidth(self.fontMetrics().horizontalAdvance('Вернуться на 10.10.10') + 40)
        r = row(self.b_ver, push('Проверить сейчас', self.ask_versions))
        r.addStretch()
        v.addLayout(r)
        k = W.QCheckBox('Проверять обновления при запуске')
        k.setChecked(bool(self.cfg['updates']))
        k.toggled.connect(lambda x: self.win.option(updates=x))
        v.addWidget(k)
        self.asked = False
        me = self.pages.count()
        self.pages.currentChanged.connect(lambda i: i == me and not self.asked and self.ask_versions())

    def ask_versions(self):
        """Список спрашиваем у GitHub, только когда открыли этот раздел."""
        self.asked = True
        say(self.l_ver, f'Сейчас стоит {VERSION}. Узнаю, какие версии есть…', '')
        self.win.versions(self.got_versions)

    def got_versions(self, found, error):
        if error: return say(self.l_ver, f'Сейчас стоит {VERSION}. Список версий не получен: {error}.', 'bad')
        self.vers.clear()
        new = bool(found) and updater.parse(found[0]['version']) > updater.parse(VERSION)
        for k, m in enumerate(found):
            here = m['version'] == VERSION
            t = m['version'] + (', стоит сейчас' if here else ', новая' if new and not k else '')
            i = W.QListWidgetItem(t + '\n' + '.'.join(reversed(m['date'].split('-'))), self.vers)
            i.version = m
            if here or new and not k:
                f = i.font()
                f.setBold(True)
                i.setFont(f)
            if here: self.vers.setCurrentItem(i)
        if new: self.vers.setCurrentRow(0)
        say(self.l_ver, f'Сейчас стоит {VERSION}. ' + (f'Есть новая: {found[0]["version"]}.' if new else 'Это последняя версия.'), 'warn' if new else 'ok')
        self.pick_version()

    def pick_version(self):
        m = getattr(self.vers.currentItem(), 'version', None)
        n = m and updater.parse(m['version'])
        self.notes.setPlainText(m['notes'].strip() if m else '')
        self.b_ver.setEnabled(bool(m) and n != updater.parse(VERSION))
        self.b_ver.setText('Поставить' if not m else 'Уже стоит' if n == updater.parse(VERSION) else
                           ('Обновить до ' if n > updater.parse(VERSION) else 'Вернуться на ') + m['version'])

    def set_version(self):
        if self.win.offer_update(self.vers.currentItem().version): self.accept()

    # ---- программа ----
    def program(self, v):
        v.addWidget(label('Открывать PDF этой программой', 'head'))
        v.addWidget(label('Windows разрешает выбрать это только вам. Откроются параметры Windows: найдите .pdf и выберите «PDF на пластину».', 'muted'))
        b = push('Сделать программой по умолчанию…', lambda: os.startfile('ms-settings:defaultapps?registeredAppUser=PDF-plate'))
        b.setEnabled(getattr(sys, 'frozen', False))
        r = row(b)
        r.addStretch()
        v.addLayout(r)
        v.addStretch()


class Batch(W.QDialog):
    """Что сделать с несколькими файлами. Выбор запоминается."""
    def __init__(self, win, files):
        super().__init__(win)
        self.win, self.dir = win, win.folder(files[0])
        was = win.cfg['batch']
        self.setWindowTitle('Несколько файлов')
        self.setMinimumWidth(460)
        v = W.QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(10)
        v.addWidget(label(f'Файлов: {len(files)}. Что с ними сделать?', 'head'))
        self.act = Combo()
        self.act.addItem('Без действия, выбрать шаги ниже', None)
        for a in win.cfg['actions']: self.act.addItem(a['name'], a)
        self.act.setCurrentIndex(max(0, self.act.findText(was.get('act', ''))) if was.get('act') else 0)
        self.act.setEnabled(bool(win.cfg['actions']))
        self.act.currentIndexChanged.connect(lambda *_: self.refresh())
        self.size = Combo()
        self.size.addItem('Не менять размер', None)
        for b in win.store.items:
            if not b.get('hidden') and not buttons.problem(b): self.size.addItem(f'{b["group"]}: {b["name"]}', b)
        self.size.setCurrentIndex(max(0, self.size.findText(was.get('size', ''))))
        self.prof = Combo()
        self.prof.addItems(list(win.profiles))
        self.prof.setCurrentText(win.cfg['profile'] or '')
        f = W.QFormLayout()
        f.addRow('Действие', self.act)
        f.addRow('Размер', self.size)
        v.addLayout(f)
        self.c = {}
        for k, t in (('cmyk', 'Перевести RGB в CMYK'), ('over', 'Чёрный оверпринт'), ('embed', 'Встроить недостающие шрифты'), ('subset', 'Subset: только нужные буквы'),
                     ('marks', 'Поставить шкалу и подписи (набор)')):
            self.c[k] = W.QCheckBox(t)
            self.c[k].setChecked(bool(was.get(k)))
            self.c[k].toggled.connect(self.refresh)
            v.addWidget(self.c[k])
            if k == 'cmyk': v.addWidget(self.prof)
        if not win.profiles: self.c['cmyk'].setChecked(False)
        self.size.currentIndexChanged.connect(self.refresh)
        self.why = label('', 'bad')
        v.addWidget(self.why)
        self.b_dir = push('', self.pick)
        v.addWidget(self.b_dir)
        self.go = push('Начать', self.accept, True)
        v.addLayout(row(push('Отмена', self.reject), self.go))
        self.refresh()

    def refresh(self, *_):
        w, a = self.win, self.act.currentData()
        bad = a and (rules.trouble(a['steps'], w.store.items, w.els, w.profiles) or not a['steps'] and 'в нём нет шагов')
        self.why.setText(f'Действие пока не выполнится: {bad}.' if bad else '')
        self.why.setVisible(bool(bad))
        self.size.setEnabled(not a)
        for k, c in self.c.items(): c.setEnabled(not a and (k != 'cmyk' or bool(w.profiles)))
        self.prof.setEnabled(self.c['cmyk'].isChecked() or bool(a))
        self.b_dir.setText('Папка для готовых: ' + self.fontMetrics().elidedText(self.dir, Qt.TextElideMode.ElideMiddle, 300))
        self.go.setEnabled(not bad and bool(a or self.size.currentIndex() > 0 or any(c.isChecked() for c in self.c.values())))

    def pick(self):
        self.dir = W.QFileDialog.getExistingDirectory(self, 'Папка для готовых файлов', self.dir) or self.dir
        self.refresh()

    def result_acts(self):
        w, on = self.win, {k: c.isChecked() for k, c in self.c.items()}
        a = self.act.currentData()
        w.cfg.put(batch=dict(on, size=self.size.currentText(), act=a['name'] if a else ''))
        if a:
            return [dict(do='play', name=a['name'], steps=a['steps'], env=w.env([], self.prof.currentText(), folder='', burn=True))], self.dir
        acts, b = [], self.size.currentData()
        if b: acts.append(dict(do='quite', name=b['name'], steps=b['steps']))
        if on['cmyk']: acts.append(dict(do='cmyk', profile=w.profiles.get(self.prof.currentText()), black=w.cfg['black'] / 100))
        if on['over']: acts.append(dict(do='over', least=w.cfg['over'] / 100))
        for k in ('embed', 'subset'):
            if on[k]: acts.append(dict(do=k))
        if on['marks']: acts.append(w.marks_act([copy.deepcopy(e) for e in w.els if e['enabled']], self.prof.currentText()))
        return acts, self.dir
