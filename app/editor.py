"""Окно «Действия»: цепочки шагов с условиями. Шаги перетаскиваются мышкой, всё записывается сразу."""
import copy
from PyQt6.QtCore import QMimeData, QSize, Qt, QTimer
from PyQt6.QtGui import QKeySequence
from PyQt6 import QtWidgets as W
import buttons
import rules
from window import APP, Combo, DSpin, Spin, explain, label, push, row, say

STEP = 'application/x-plate-step'
VIEW = W.QAbstractItemView


class Palette(W.QListWidget):
    """Список шагов, из которого их накидывают в действие."""
    def __init__(self, ed):
        super().__init__()
        self.setDragDropMode(self.DragDropMode.DragOnly)
        for do, name in rules.STEPS:
            i = W.QListWidgetItem(name, self)
            i.setData(Qt.ItemDataRole.UserRole, do)
            i.setSizeHint(QSize(120, self.fontMetrics().height() + 14))
        self.itemDoubleClicked.connect(lambda i: ed.add(i.data(Qt.ItemDataRole.UserRole)))
        self.setToolTip('Перетащите шаг в действие или щёлкните по нему дважды')

    def mimeData(self, items):
        m = QMimeData()
        m.setData(STEP, items[0].data(Qt.ItemDataRole.UserRole).encode())
        return m


class Tree(W.QTreeWidget):
    """Шаги действия. Порядок хранится не в строках, а в самом действии: после переноса дерево рисуется заново."""
    def __init__(self, ed):
        super().__init__(headerHidden=True, rootIsDecorated=False)
        self.ed = ed
        self.setObjectName('steps')
        self.setIndentation(26)
        self.setItemsExpandable(False)
        self.setWordWrap(True)
        self.setDragDropMode(self.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)

    def mimeTypes(self):
        return [STEP]

    def mimeData(self, items):
        m = QMimeData()
        m.setData(STEP, b'*')
        self.moving = items[0].node
        return m

    def supportedDropActions(self):
        return Qt.DropAction.CopyAction

    def dropEvent(self, e):
        what = bytes(e.mimeData().data(STEP)).decode()
        at, where = self.itemAt(e.position().toPoint()), self.dropIndicatorPosition()
        e.setDropAction(Qt.DropAction.CopyAction)     # иначе Qt сам удалит перенесённую строку
        e.accept()
        self.setState(self.State.NoState)
        self.viewport().update()
        QTimer.singleShot(0, lambda: self.ed.drop(self.moving if what == '*' else rules.new_step(what), at, where))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Delete: self.ed.remove()
        else: super().keyPressEvent(e)


def holds(node, box):
    """Лежит ли список box внутри этого шага."""
    return node['do'] == 'if' and any(node[k] is box or any(holds(n, box) for n in node[k]) for k in ('then', 'else'))


class Editor(W.QDialog):
    def __init__(self, win, name=None):
        super().__init__(win)
        self.win, self.acts, self.cur = win, win.cfg['actions'], None
        self.setWindowTitle('Действия')
        self.resize(1180, 680)
        win.cfg.put(elements=win.els)                 # у элементов должны быть постоянные номера: на них ссылаются шаги
        out = W.QHBoxLayout(self)
        out.setContentsMargins(16, 14, 16, 14)
        out.setSpacing(14)

        def column(title, width=0):
            w = W.QWidget()
            if width: w.setFixedWidth(width)
            v = W.QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(8)
            if title: v.addWidget(label(title, 'head'))
            out.addWidget(w, 0 if width else 1)
            return v
        # действия
        v = column('Действия', 220)
        self.list = W.QListWidget()
        self.list.setWordWrap(True)
        self.list.currentRowChanged.connect(self.pick)
        v.addWidget(self.list, 1)
        b = push('Новое', lambda: None, True)
        m = W.QMenu(b)
        m.addAction('Пустое', lambda: self.new('Новое действие', []))
        m.addSeparator()
        for t, steps in rules.examples(): m.addAction('Пример: ' + t, lambda t=t, s=steps: self.new(t, copy.deepcopy(s)))
        b.setMenu(m)
        self.b_copy = push('Копия', lambda: self.new(self.cur['name'], copy.deepcopy(self.cur['steps'])))
        v.addLayout(row(b, self.b_copy))
        self.b_up, self.b_down, self.b_drop = push('Выше', lambda: self.shift(-1)), push('Ниже', lambda: self.shift(1)), push('Удалить', self.drop_action)
        v.addLayout(row(self.b_up, self.b_down, self.b_drop))
        # шаги
        v = column('Что можно добавить', 220)
        self.palette = Palette(self)
        v.addWidget(self.palette, 1)
        v.addWidget(label('Перетащите шаг в действие или щёлкните дважды.', 'muted'))
        # само действие
        v = column('')
        self.e_name = W.QLineEdit(placeholderText='Название действия')
        self.e_name.textEdited.connect(self.renamed)
        v.addWidget(self.e_name)
        self.c_auto = W.QCheckBox('Запускать сразу при открытии файла')
        self.c_auto.clicked.connect(lambda x: (self.cur.update(auto=x), self.keep()))
        self.key = W.QKeySequenceEdit()
        self.key.setMaximumSequenceLength(1)
        self.key.setClearButtonEnabled(True)
        self.key.setFixedWidth(170)
        self.key.editingFinished.connect(self.set_key)
        r = row(self.c_auto, label('Клавиши', '', False), self.key)
        r.insertStretch(1)
        v.addLayout(r)
        self.tree = Tree(self)
        self.tree.currentItemChanged.connect(lambda *_: self.show_props())
        v.addWidget(self.tree, 1)
        self.b_sup, self.b_sdown = push('Шаг выше', lambda: self.move_step(-1)), push('Шаг ниже', lambda: self.move_step(1))
        self.b_sdel, self.b_try = push('Удалить шаг', self.remove), push('Проба на открытом файле', self.trial, False,
                                                                       'Показать, какие условия сработают. Файл в окне не изменится')
        v.addLayout(row(self.b_sup, self.b_sdown, self.b_sdel, self.b_try))
        self.note = label('', 'muted')
        v.addWidget(self.note)
        # настройки шага
        v = column('Настройка шага', 320)
        self.box = W.QVBoxLayout()
        v.addLayout(self.box, 1)
        v.addLayout(row(push('Закрыть', self.accept, True)))
        self.fill(next((k for k, a in enumerate(self.acts) if a['name'] == name), 0))

    # ---- список действий ----
    def keep(self):
        self.win.cfg.put(actions=self.acts)

    def fill(self, at):
        self.list.blockSignals(True)
        self.list.clear()
        for a in self.acts: self.list.addItem(a['name'])
        self.list.setCurrentRow(min(at, len(self.acts) - 1))
        self.list.blockSignals(False)
        self.pick(self.list.currentRow())

    def pick(self, k):
        self.cur = a = self.acts[k] if 0 <= k < len(self.acts) else None
        for w in (self.b_copy, self.b_drop, self.e_name, self.c_auto, self.key, self.tree, self.palette): w.setEnabled(a is not None)
        self.b_up.setEnabled(k > 0)
        self.b_down.setEnabled(0 <= k < len(self.acts) - 1)
        self.e_name.setText(a['name'] if a else '')
        self.c_auto.setChecked(bool(a and a['auto']))
        self.key.setKeySequence(QKeySequence(a.get('key', '') if a else ''))
        self.draw(a['steps'][0] if a and a['steps'] else None)

    def new(self, name, steps):
        names, k, base = {a['name'] for a in self.acts}, 2, name
        while name in names: name, k = f'{base} ({k})', k + 1
        self.acts.append(dict(name=name, auto=False, steps=steps))
        self.keep()
        self.fill(len(self.acts) - 1)

    def shift(self, d):
        k = self.list.currentRow()
        self.acts[k], self.acts[k + d] = self.acts[k + d], self.acts[k]
        self.keep()
        self.fill(k + d)

    def drop_action(self):
        if W.QMessageBox.question(self, APP, f'Удалить действие «{self.cur["name"]}»?') == W.QMessageBox.StandardButton.Yes:
            k = self.list.currentRow()
            del self.acts[k]
            self.keep()
            self.fill(max(0, k - 1))

    def renamed(self, t):
        self.cur['name'] = t.strip() or 'Без названия'
        self.list.currentItem().setText(self.cur['name'])
        self.keep()

    def set_key(self):
        if self.cur is None: return
        s = self.key.keySequence()
        busy = None if s.isEmpty() else self.win.key_owner(s, self.cur)
        if busy:
            self.key.setKeySequence(QKeySequence(self.cur.get('key', '')))
            return say(self.note, f'{s.toString()} уже занято: «{busy}».', 'bad')
        self.cur.pop('key', None)
        if not s.isEmpty(): self.cur['key'] = s.toString()
        self.keep()

    # ---- дерево шагов ----
    def draw(self, cur=None):
        """Нарисовать шаги заново. У строки: node — шаг, box — где он лежит, into — куда положить брошенное на неё."""
        self.tree.blockSignals(True)
        self.tree.clear()
        F, base = Qt.ItemFlag, Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDropEnabled

        def line(parent, node, box, into, text=''):
            i = W.QTreeWidgetItem(parent, [text])
            i.node, i.box, i.into = node, box, into
            i.setFlags(base | F.ItemIsSelectable | F.ItemIsDragEnabled if node else base)
            if node is not None and node is cur: self.tree.setCurrentItem(i)
            return i

        def walk(parent, box):
            for n in box:
                i = line(parent, n, box, n['then'] if n['do'] == 'if' else None)
                if n['do'] == 'if':
                    walk(i, n['then'])
                    if not n['then']: line(i, None, None, n['then'], '(перетащите сюда шаги)')
                    walk(e := line(parent, None, None, n['else'], 'Иначе'), n['else'])
                    if not n['else']: line(e, None, None, n['else'], '(ничего не делать)')
        if self.cur: walk(self.tree, self.cur['steps'])
        self.tree.expandAll()
        self.tree.blockSignals(False)
        self.words()
        self.show_props()

    def words(self):
        """Подписи строк: шаг словами, незаполненное красным."""
        w, bad = self.win, None
        it = W.QTreeWidgetItemIterator(self.tree)
        from theme import now
        from PyQt6.QtGui import QColor
        while it.value():
            i = it.value()
            if i.node:
                why = rules.problem(i.node, w.store.items, w.els, w.profiles)
                bad = bad or why
                i.setText(0, rules.describe(i.node, w.store.items, w.els))
                i.setToolTip(0, why or '')
                i.setForeground(0, QColor(now['bad' if why else 'text']))
                f = i.font(0)
                f.setBold(i.node['do'] == 'if')
                i.setFont(0, f)
            elif i.text(0) != 'Иначе': i.setForeground(0, QColor(now['off']))
            else:
                f = i.font(0)
                f.setBold(True)
                i.setFont(0, f)
            it += 1
        steps = bool(self.cur and self.cur['steps'])
        self.b_try.setEnabled(steps and not bad and w.doc is not None and not w.busy)
        if bad: say(self.note, 'Пока не выполнится: ' + bad + '.', 'bad')
        elif not self.acts: say(self.note, 'Нажмите «Новое»: можно начать с примера.', 'muted')
        elif not steps: say(self.note, 'Перетащите сюда шаги из списка слева.', 'muted')
        else: say(self.note, 'Кнопка этого действия стоит в левой панели окна.' if w.doc is not None else
                  'Откройте файл в главном окне, тогда здесь можно сделать пробу.', 'muted')

    def changed(self):
        self.keep()
        self.words()

    def picked(self):
        i = self.tree.currentItem()
        return (i.node, i.box) if i is not None and i.node else (None, None)

    def put(self, node, box, at):
        """Поставить шаг в список box на место at; если он уже есть в действии, перенести."""
        if holds(node, box): return
        old = self.owner(node, self.cur['steps'])
        if old is not None:
            k = next(k for k, n in enumerate(old) if n is node)
            del old[k]
            if old is box and k < at: at -= 1
        box.insert(at, node)
        self.keep()
        self.draw(node)

    def owner(self, node, box):
        for n in box:
            if n is node: return box
            if n['do'] == 'if':
                r = next((r for r in (self.owner(node, n[k]) for k in ('then', 'else')) if r is not None), None)
                if r is not None: return r

    def drop(self, node, i, where):
        """Шаг брошен на строку i или рядом с ней."""
        if self.cur is None: return
        P = VIEW.DropIndicatorPosition
        if i is None: return self.put(node, self.cur['steps'], len(self.cur['steps']))
        if i.node is node: return
        if i.node is None:                            # «Иначе» или подсказка в пустой ветке
            if where == P.AboveItem and i.text(0) == 'Иначе':
                p = i.parent() or self.tree.invisibleRootItem()
                then = p.child(p.indexOfChild(i) - 1).node['then']
                return self.put(node, then, len(then))
            return self.put(node, i.into, 0 if where == P.BelowItem else len(i.into))
        if i.into is not None and where != P.AboveItem:
            return self.put(node, i.into, 0 if where == P.BelowItem else len(i.into))
        k = next(k for k, n in enumerate(i.box) if n is i.node)
        self.put(node, i.box, k + (where != P.AboveItem))

    def add(self, do):
        """Двойной щелчок в списке шагов: после выбранного, а в пустое условие внутрь."""
        if self.cur is None: return
        n, box = self.picked()
        i, step = self.tree.currentItem(), rules.new_step(do)
        if n is None: box, k = (i.into, len(i.into)) if i is not None else (self.cur['steps'], len(self.cur['steps']))
        elif n['do'] == 'if' and not n['then']: box, k = n['then'], 0
        else: k = next(k for k, x in enumerate(box) if x is n) + 1
        self.put(step, box, k)

    def move_step(self, d):
        n, box = self.picked()
        if n is None: return
        k = next(k for k, x in enumerate(box) if x is n)
        if 0 <= k + d < len(box):
            box[k], box[k + d] = box[k + d], box[k]
            self.keep()
            self.draw(n)

    def remove(self):
        n, box = self.picked()
        if n is None: return
        if n['do'] == 'if' and (n['then'] or n['else']) and \
                W.QMessageBox.question(self, APP, 'Удалить условие вместе с шагами внутри?') != W.QMessageBox.StandardButton.Yes: return
        k = next(k for k, x in enumerate(box) if x is n)
        del box[k]
        self.keep()
        self.draw(box[min(k, len(box) - 1)] if box else None)

    # ---- проба ----
    def trial(self):
        say(self.note, 'Пробую…', 'muted')
        self.b_try.setEnabled(False)
        self.win.trial = self.tried
        self.win.play(self.cur, dry=True)

    def tried(self, good, res):
        self.b_try.setEnabled(True)
        t = '\n'.join(res['log'] + ['Предупреждение: ' + w for w in res['warnings']]) if good else 'Остановится, файл не изменится: ' + res
        say(self.note, 'Проба, файл не изменён:\n' + (t or 'Ничего не сделано.') if good else t, 'ok' if good else 'warn')

    # ---- настройка выбранного шага ----
    def show_props(self):
        while self.box.count():
            w = self.box.takeAt(0).widget()
            if w:
                w.hide(); w.deleteLater()
        n, box = self.picked()
        k = next((k for k, x in enumerate(box) if x is n), 0) if n else 0
        self.b_sup.setEnabled(n is not None and k > 0)
        self.b_sdown.setEnabled(n is not None and k < len(box) - 1)
        self.b_sdel.setEnabled(n is not None)
        w = W.QWidget()
        v = W.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.box.addWidget(w)
        if n is None: v.addWidget(label('Выберите шаг в действии.', 'muted'))
        else:
            v.addWidget(label(rules.TITLE[n['do']]))
            getattr(self, 'p_' + n['do'], lambda n, v: None)(n, v)
        v.addStretch()

    def p_if(self, n, v):
        c = Combo()
        c.addItem('Верны все условия', 'all'); c.addItem('Верно хотя бы одно', 'any')
        c.setCurrentIndex(c.findData(n['mode']))
        c.currentIndexChanged.connect(lambda *_: (n.update(mode=c.currentData()), self.changed()))
        c.setVisible(len(n['conds']) > 1)
        v.addWidget(c)
        area = W.QWidget()
        lay = W.QVBoxLayout(area)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(10)
        for q in n['conds']: lay.addWidget(self.cond(n, q))
        lay.addStretch()
        sc = W.QScrollArea(widgetResizable=True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setObjectName('side')
        sc.setWidget(area)
        v.addWidget(sc, 100)

        def more():
            n['conds'].append(rules.new_cond())
            self.changed(); self.show_props()
        v.addWidget(push('+ Условие', more))
        if any(rules.WHAT[q['what']][1] == 'text' for q in n['conds']):
            v.addWidget(label('Несколько вариантов пишите через точку с запятой: подойдёт любой. Большие и маленькие буквы не различаются.', 'muted'))
        if any(q['what'] in ('width', 'height') for q in n['conds']): v.addWidget(label('Размер берётся с первой страницы, допуск 0,5 мм.', 'muted'))

    def cond(self, n, q):
        w = W.QWidget()
        v = W.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        a = Combo()
        for k, (t, _) in rules.WHAT.items(): a.addItem(t, k)
        a.setCurrentIndex(a.findData(q['what']))
        kind = rules.WHAT[q['what']][1]

        def what(*_):
            new = rules.WHAT[a.currentData()][1]
            if new != kind: q.update(op=rules.OPS[new][0][0], value=dict(text='', num=1, yes='')[new])
            q['what'] = a.currentData()
            self.changed()
            QTimer.singleShot(0, self.show_props)
        a.currentIndexChanged.connect(what)

        def gone():
            n['conds'][:] = [x for x in n['conds'] if x is not q]
            self.changed()
            QTimer.singleShot(0, self.show_props)
        x = push('✕', gone, False, 'Убрать условие')
        x.setFixedWidth(34)
        v.addLayout(row(a, x))
        o = Combo()
        for k, t in rules.OPS[kind]: o.addItem(t, k)
        o.setCurrentIndex(o.findData(q['op']))
        o.currentIndexChanged.connect(lambda *_: (q.update(op=o.currentData()), self.changed()))
        if kind == 'text':
            e = W.QLineEdit(q['value'], placeholderText='например, ЗАКАЗ; ORDER' if q['what'] == 'name' else '')
            e.textEdited.connect(lambda t: (q.update(value=t), self.changed()))
        elif kind == 'num':
            e = DSpin(minimum=0, maximum=99999, decimals=1 if q['what'] in ('width', 'height') else 0)
            e.setValue(q['value'])
            e.valueChanged.connect(lambda t: (q.update(value=t), self.changed()))
        v.addWidget(o) if kind == 'yes' else v.addLayout(row(o, e))
        return w

    def p_put(self, n, v):
        c = Combo()
        c.addItem('Набор из настроек', 0); c.addItem('Выбрать здесь', 1)
        c.setCurrentIndex(int(n['marks'] is not None))

        def mode(*_):
            n['marks'] = [dict(id=e['id'], name=e['name']) for e in self.win.els if e['enabled']] if c.currentData() else None
            self.changed()
            QTimer.singleShot(0, self.show_props)
        c.currentIndexChanged.connect(mode)
        v.addWidget(c)
        L = W.QListWidget()
        have = [e['id'] for e in rules.find_marks(n, self.win.els)[0]]
        for e in self.win.els:
            i = W.QListWidgetItem(e['name'], L)
            i.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            i.setCheckState(Qt.CheckState.Checked if e['id'] in have else Qt.CheckState.Unchecked)
        L.setEnabled(n['marks'] is not None)

        def ticked(*_):
            n['marks'] = [dict(id=e['id'], name=e['name']) for k, e in enumerate(self.win.els) if L.item(k).checkState() == Qt.CheckState.Checked]
            self.changed()
        L.itemChanged.connect(ticked)
        L.setMinimumHeight(220)
        v.addWidget(L, 100)
        v.addWidget(label('Нужна другая шкала или подпись? В главном окне справа возьмите элемент, нажмите «Копия», '
                          'поменяйте текст, место и название. Он появится в этом списке.', 'muted'))

    def p_size(self, n, v):
        c = Combo()
        c.addItem('Выберите кнопку…', None)
        now = rules.find_button(n, self.win.store.items)
        for b in self.win.store.items:
            if not buttons.problem(b): c.addItem(f'{b["group"]}: {b["name"]}', b)
            if b is now: c.setCurrentIndex(c.count() - 1)
        about = label(explain(now) if now else '', 'muted')

        def go(*_):
            b = c.currentData()
            n['button'] = dict(group=b['group'], name=b['name'], steps=b['steps']) if b else None
            about.setText(explain(b) if b else '')
            self.changed()
        c.currentIndexChanged.connect(go)
        v.addWidget(c)
        v.addWidget(about)

    def p_cmyk(self, n, v):
        c = Combo()
        c.addItem('Профиль, выбранный в окне', '')
        for p in self.win.profiles: c.addItem(p, p)
        c.setCurrentIndex(max(0, c.findData(n['profile'])))
        c.currentIndexChanged.connect(lambda *_: (n.update(profile=c.currentData()), self.changed()))
        v.addWidget(c)
        v.addWidget(label('Если переводить нечего, шаг пропускается.', 'muted'))

    def p_over(self, n, v):
        s = Spin(minimum=50, maximum=100, suffix=' % K', prefix='от ')
        s.setValue(int(n['least']))
        s.valueChanged.connect(lambda x: (n.update(least=x), self.changed()))
        v.addWidget(s)
        v.addWidget(label('Включает оверпринт чистому чёрному. Составной чёрный и картинки не меняются.', 'muted'))

    def p_say(self, n, v):
        e = W.QPlainTextEdit(n['text'])
        e.setFixedHeight(90)
        e.textChanged.connect(lambda: (n.update(text=e.toPlainText()), self.changed()))
        v.addWidget(e)
        v.addWidget(label('Показать это сообщение и продолжить.' if n['do'] == 'say' else
                          'Показать это сообщение и прекратить. Всё, что действие успело сделать, отменится, готовый файл не запишется.', 'muted'))

    p_stop = p_say

    def p_embed(self, n, v):
        v.addWidget(label('Берёт недостающие шрифты из Windows, если ширина букв совпадает.', 'muted'))

    def p_subset(self, n, v):
        v.addWidget(label('Оставляет во встроенных шрифтах только использованные буквы.', 'muted'))

    def p_unput(self, n, v):
        v.addWidget(label('Убирает с листа всё, что поставлено программой. То, что было в самом файле, не трогает.', 'muted'))
