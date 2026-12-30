"""Проверка действий с условиями: логика, окно редактора, запуск, отмена, пакет: python test_actions.py [папка снимков]"""
import os, sys, time, tempfile, json, copy
if __name__ == '__main__':
    home = os.environ['PLATEMARKS_HOME'] = tempfile.mkdtemp(); os.environ['PLATEMARKS_QUITE'] = tempfile.mkdtemp()
    out = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(); sys.argv = sys.argv[:1]
    import fitz, pikepdf, buttons, rules, marks, convert, engine
    from pikepdf import Array, Dictionary, Name
    fails, said, asked = [], [], []

    def ok(n, c, i=''):
        print('OK  ' if c else 'FAIL', n, i); c or fails.append(n)
    MM = marks.MM; T = tempfile.mkdtemp()

    def sheet(name, rgb=False, spot=False, w=700, h=500, pages=1):
        p = pikepdf.new(); o = os.path.join(T, name + '.pdf')
        for _ in range(pages): p.add_blank_page(page_size=(w * MM, h * MM))
        g = p.pages[0]; g.Resources = Dictionary(ColorSpace=Dictionary(P=Array([Name.Separation, Name('/PANTONE 485 C'), Name.DeviceCMYK, Dictionary(FunctionType=2, Domain=[0, 1], C0=[0] * 4, C1=[0, .95, 1, 0], N=1)])))
        g.Contents = p.make_stream(b'0 0 0 1 k 300 300 50 50 re f' + (b' 1 0 0 rg 400 300 50 50 re f' if rgb else b'') + (b' /P cs 1 scn 500 300 50 50 re f' if spot else b'')); p.save(o); p.close(); return o
    # ---- условия
    F = dict(name='Заказ 12 Чай', folder='D:\\Клиенты\\Чай', rgb=True, spots=[], ink=['Black', 'PANTONE 485 C'], nspots=1, fonts=[], width=700.2, height=500.0, pages=3)
    C = lambda what, op, value='': dict(what=what, op=op, value=value)
    for c, want in ((C('name', 'starts', 'заказ'), 1), (C('name', 'starts', 'чай'), 0), (C('name', 'starts', 'чай; ЗАКАЗ 1'), 1), (C('name', 'has', '12'), 1), (C('name', 'ends', 'Чаи\u0306'), 1),
                    (C('name', 'is', 'заказ 12 чай'), 1), (C('name', 'nstarts', 'чай'), 1), (C('name', 'nhas', 'чай;кофе'), 0), (C('folder', 'has', 'клиенты'), 1), (C('rgb', 'yes'), 1), (C('rgb', 'no'), 0),
                    (C('spots', 'yes'), 0), (C('spots', 'no'), 1), (C('ink', 'has', 'pantone 485'), 1), (C('ink', 'nhas', 'pantone'), 0), (C('ink', 'nhas', 'gold'), 1), (C('width', '=', 700), 1), (C('width', '>', 700), 0),
                    (C('width', '>=', 700), 1), (C('width', '<', 701), 1), (C('height', '!=', 500), 0), (C('pages', '>', 2), 1), (C('pages', '<=', 2), 0)):
        r = rules.test(c, F.get); ok('условие: ' + rules.say_cond(c), r == bool(want), '' if r == bool(want) else str(r))
    ok('миллиметры словами', rules.say_cond(C('width', '>', 900)) == 'ширина листа больше 900 мм', rules.say_cond(C('width', '>', 900)))
    two = [C('rgb', 'yes'), C('pages', '=', 1)]; N = lambda conds, then, els=(), mode='all': {'do': 'if', 'mode': mode, 'conds': conds, 'then': list(then), 'else': list(els)}
    ok('все / хотя бы одно', not rules.answer(N(two, []), F.get) and rules.answer(N(two, [], mode='any'), F.get))
    ok('испорченные действия отбрасываются', [a['name'] for a in rules.clean([dict(name='а', steps=[dict(do='rm')]), dict(name='б', steps=[N([C('pages', '=', 'x')], [])]), 5, dict(name='в', steps=[dict(do='embed')]), dict(name='г', steps=[dict(do='say')])])] == ['в'] and rules.clean(None) == [])
    ok('примеры правильные', len(rules.clean([dict(name=n, steps=s) for n, s in rules.examples()])) == 2)
    # ---- движок
    P = convert.cmyk_profiles(); prof = P.get(convert.default_profile(P)); els = marks.default_elements()
    for k, e in enumerate(els): e['id'] = str(k)
    mine = dict(marks.new_text(), id='мой', name='Метка заказчика', enabled=False, size=60.0); els.append(mine)
    b700 = buttons.size_button('800-600', 800, 600); env = dict(els=els, on=[], items=[b700], profiles=P, profile=prof, black=.15, folder=T)
    put = lambda *ids: dict(do='put', marks=[dict(id=i, name='') for i in ids])

    def play(src, steps, **k):
        o = os.path.join(T, 'вых.pdf'); r = engine.run(src, o, [dict(do='play', name='Д', steps=steps, env=dict(env, **k))], os.path.basename(src)[:-4], lambda p: None, T); r['file'] = o; return r
    rgb, plain, spot = sheet('ЗАКАЗ 5', rgb=True), sheet('обычный'), sheet('пантон', spot=True, pages=2)
    chain = [N([C('rgb', 'yes')], [dict(do='cmyk', profile='')], [dict(do='say', text='уже CMYK')]), N([C('rgb', 'yes')], [dict(do='stop', text='не вышло')]), N([C('name', 'starts', 'ЗАКАЗ')], [put('мой')], [dict(do='put', marks=None)])]
    r = play(rgb, chain); ok('RGB → CMYK по условию, второе условие видит новый файл', r['done'] == ['RGB → CMYK'] and not engine.analyze(r['file'])[0].needs and r['on'] == ['мой'], str(r['log']))
    r = play(plain, chain); ok('без RGB другая ветка', r['done'] == [] and r['warnings'] == ['уже CMYK'] and r['on'] == list('012345'), str(r['log']))
    r = play(plain, [dict(do='size', button=dict(b700, name='старое имя')), N([C('width', '=', 800)], [put('0')])]); ok('кнопка размера найдена по содержанию, ширина уже новая', r['on'] == ['0'] and r['done'] == ['800-600'])
    r = play(plain, [dict(do='size', button=dict(b700, steps=[dict(cmd='x', p={})]))]); ok('кнопка размера найдена по имени', r['done'] == ['800-600'])
    r = play(plain, [put('0'), dict(do='unput'), put('мой')], burn=True); d = fitz.open(r['file']); px = d[0].get_pixmap(clip=(850, 600, 1200, 800)); ok('в пакете свой элемент записан в файл', min(px.samples) < 100); d.close()
    for steps, want in (([dict(do='size', button=dict(group='x', name='нету', steps=[]))], 'нет кнопки размера'), ([put('пропал')], 'больше нет'), ([N([C('name', 'has', ' ; ')], [])], 'не заполнено'),
                        ([N([C('rgb', 'no')], [dict(do='stop', text='Стоп машина')])], 'Стоп машина'), ([N([C('rgb', 'yes')], [], [dict(do='cmyk', profile='нет такого')])], 'нет профиля')):
        os.path.exists(os.path.join(T, 'вых.pdf')) and os.remove(os.path.join(T, 'вых.pdf'))
        try: play(plain, steps); ok('отказ: ' + want, False)
        except engine.PdfError as e: ok('отказ: ' + want, want in str(e) and not os.path.exists(os.path.join(T, 'вых.pdf')), str(e))
    ok('рабочие файлы убраны', not [n for n in os.listdir(T) if n.endswith(('.step', '.part'))])
    # ---- окно
    buttons.Store(home).change([b700]); json.dump(dict(elements=els, warn_spots=False), open(os.path.join(home, 'settings.json'), 'w'))
    import app as A
    from PyQt6 import QtWidgets as W
    from PyQt6.QtCore import Qt, QMimeData, QPointF
    from PyQt6.QtGui import QDragMoveEvent, QDropEvent
    from PyQt6.QtTest import QTest
    q, w = A.main(); import editor, settings as S, window as V

    def wait(cond, t=60):
        e = time.time() + t
        while time.time() < e and not cond(): QTest.qWait(30)
        return cond()
    ready = lambda: (wait(lambda: not w.busy), QTest.qWait(60), wait(lambda: not w.busy))[2]
    MB = W.QMessageBox; MB.warning = lambda *a: said.append('WARN ' + str(a[2])); MB.information = lambda *a: said.append(str(a[2])); MB.question = lambda *a: (asked.append(a[2]), MB.StandardButton.Yes)[1]
    w.open(rgb); ready(); E = editor.Editor(w); E.show(); QTest.qWait(100)
    E.new('Проба', []); acts = w.cfg['actions']; root = acts[0]['steps']

    def drop(what, item=None, part=.5):
        """Бросить шаг мышкой: настоящие события Qt, как при переносе."""
        m = QMimeData(); m.setData(editor.STEP, what.encode()); t = E.tree; v = t.viewport()
        if item is None: pos = QPointF(60, v.height() - 6)
        else: z = t.visualItemRect(item); pos = QPointF(z.left() + 30, z.top() + z.height() * part)
        A_, B_, M_ = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        t.dragMoveEvent(QDragMoveEvent(pos.toPoint(), A_, m, B_, M_)); t.dropEvent(QDropEvent(pos, A_, m, B_, M_)); QTest.qWait(40)
    row = lambda text, k=0: E.tree.findItems(text, Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive)[k]
    shape = lambda box: [(n['do'], shape(n['then']), shape(n['else'])) if n['do'] == 'if' else n['do'] for n in box]
    drop('if'); ok('условие брошено в пустое действие', shape(root) == [('if', [], [])]); ok('незаполненное видно', 'не заполнено' in E.note.text() and not E.b_try.isEnabled(), E.note.text())
    drop('cmyk', row('Если')); drop('put', row('Иначе')); drop('over'); ok('шаги внутрь, в «Иначе» и в конец', shape(root) == [('if', ['cmyk'], ['put']), 'over'], str(shape(root)))
    drop('embed', row('Чёрный оверпринт'), .02); drop('subset', row('Перевести'), .98); ok('вставка выше и ниже строки', shape(root) == [('if', ['cmyk', 'subset'], ['put']), 'embed', 'over'], str(shape(root)))
    E.tree.moving = root[2]; drop('*', row('Перевести'), .02); ok('перенос шага в условие', shape(root) == [('if', ['over', 'cmyk', 'subset'], ['put']), 'embed'], str(shape(root)))
    E.tree.moving = root[0]; drop('*', row('Перевести'), .02); ok('условие нельзя положить в себя', shape(root) == [('if', ['over', 'cmyk', 'subset'], ['put']), 'embed'])
    E.tree.setCurrentItem(row('Subset')); E.remove(); E.tree.setCurrentItem(row('Чёрный')); E.move_step(1); E.add('say'); ok('удалить, ниже, двойной щелчок', shape(root) == [('if', ['cmyk', 'over', 'say'], ['put']), 'embed'], str(shape(root)))
    E.box.itemAt(0).widget().findChild(W.QPlainTextEdit).setPlainText('Был RGB'); ok('текст шага', root[0]['then'][2]['text'] == 'Был RGB')
    # условие в правой колонке: имя → RGB
    E.tree.setCurrentItem(row('Если')); pan = lambda: E.box.itemAt(0).widget(); e = pan().findChild(W.QLineEdit); QTest.keyClicks(e, 'Z'); ok('набор с клавиатуры', root[0]['conds'][0]['value'] == 'Z'); e.setText('ЗАКАЗ'); e.textEdited.emit('ЗАКАЗ'); ok('условие по имени', root[0]['conds'] == [C('name', 'starts', 'ЗАКАЗ')] and row('Если').text(0) == 'Если имя файла начинается на «ЗАКАЗ»', row('Если').text(0))
    next(b for b in pan().findChildren(W.QPushButton) if 'Условие' in b.text()).click(); QTest.qWait(40); c = [x for x in pan().findChildren(V.Combo) if x.findData('rgb') >= 0][-1]; c.setCurrentIndex(c.findData('rgb')); QTest.qWait(40)
    ok('второе условие: RGB', root[0]['conds'][1] == C('rgb', 'yes'), str(root[0]['conds'])); ok('правая колонка не обрезана', pan().minimumSizeHint().width() <= 320, str(pan().minimumSizeHint().width()))
    ok('записано на диск', rules.clean(V.Config.read()['actions']) == acts and len(acts) == 1)
    # проба не меняет файл
    m0, n0 = w.mark(), len(w.hist); E.b_try.click(); ready(); ok('проба показывает ход и не меняет файл', 'да' in E.note.text() and 'Перевести' in E.note.text() and (w.mark(), len(w.hist)) == (m0, n0), E.note.text().replace('\n', ' | ')); E.grab().save(os.path.join(out, 'editor.png'))
    E.key.setKeySequence(V.QKeySequence('Ctrl+Alt+Shift+A')); E.set_key(); ok('занятые клавиши не отдаются', 'занято' in E.note.text() and 'key' not in acts[0]); E.key.setKeySequence(V.QKeySequence('Ctrl+Alt+Shift+8')); E.set_key(); E.close(); w.after_dialog()
    # запуск кнопкой, клавишами, отмена
    said.clear(); next(t for t in w.tools if t.full == 'Проба').click(); ready(); ok('кнопка действия', not w.info['rgb'] and w.hist[-1]['label'] == 'Проба' and len(w.hist) == 2 and said == ['Был RGB'], str(said) + w.l_rgb.text())
    w.step(-1); ok('отменяется одним шагом', w.info['rgb'] and not w.on); w.activateWindow(); w.view.setFocus(); QTest.keySequence(w, V.QKeySequence('Ctrl+Alt+Shift+8')); ready(); ok('клавиши действия', w.hist[-1]['label'] == 'Проба' and w.pos == 1); w.step(-1)
    w.fill_actions(); ok('меню «Действия»', [a.text() for a in w.m_acts.actions()][0].startswith('Проба'))
    only = dict(name='Метка', auto=False, steps=[N([C('name', 'starts', 'ЗАКАЗ')], [put('мой')], [dict(do='stop', text='Не заказ')])]); acts.append(only); w.play(only); ready(); ok('только шкала: одна запись, файл тот же', w.on == {'мой'} and len(w.items) == 1 and w.hist[-1]['label'] == 'Метка' and w.hist[-1]['work'] == w.hist[0]['work'])
    said.clear(); w.play(only); ready(); ok('второй раз менять нечего', len(said) == 1 and 'Менять нечего' in said[0] and len(w.hist) == 2, str(said))
    # свой элемент, не входящий в набор, попадает в готовый файл
    dst = os.path.join(T, 'готово.pdf'); W.QFileDialog.getSaveFileName = lambda *a, **k: (dst, ''); w.tell = lambda t, d, loud=False: said.append(t); said.clear(); w.ask_save(); wait(lambda: bool(said)); d = fitz.open(dst); ok('свой элемент записан в готовый файл', min(d[0].get_pixmap(clip=(850, 600, 1200, 800)).samples) < 100); d.close()
    # при открытии
    said.clear(); w.open(plain); ready(); ok('без галочки при открытии ничего не меняется', not w.on and len(w.hist) == 1 and not said)
    only['auto'] = acts[0]['auto'] = True; w.open(rgb); ready(); ok('при открытии по очереди оба действия', [h['label'] for h in w.hist] == ['открыт', 'Проба', 'Метка'] and w.on == {'мой'}, str([h['label'] for h in w.hist])); w.saved = w.mark()
    said.clear(); w.open(plain); ready(); ok('остановка при открытии: файл не изменён', w.on == set(els[k]['id'] for k in range(6)) and said == ['WARN Файл не изменён: Не заказ'], f'{w.on} {said}'); w.saved = w.mark(); only['auto'] = acts[0]['auto'] = False
    # пакет
    D = tempfile.mkdtemp()

    def run(b): b.dir = D; b.act.setCurrentIndex(b.act.findText('Метка')); b.grab().save(os.path.join(out, 'batch-act.png')); assert not b.size.isEnabled() and b.go.isEnabled(); return b.DialogCode.Accepted
    S.Batch.exec = run; said.clear(); w.run_batch([rgb, plain]); wait(lambda: bool(said)); ok('пакет: действие смотрит на имя каждого файла', said and '1 из 2' in said[0] and 'Не заказ' in said[0] and os.listdir(D) == ['ЗАКАЗ 5_plate.pdf'], str(said) + str(os.listdir(D)))
    d = fitz.open(os.path.join(D, 'ЗАКАЗ 5_plate.pdf')); ok('пакет: шкала в файле', min(d[0].get_pixmap(clip=(850, 600, 1200, 800)).samples) < 100); d.close()
    # копия и название элемента
    w.open(plain); ready(); w.select(w.els[1]); w.copy_el(); ok('копия элемента', len(w.els) == 8 and w.cur['name'].endswith('(2)') and w.cur['id'] != w.els[1]['id'] and w.on == {w.cur['id']}); w.rename('Шкала для ЗАКАЗ'); ok('название элемента', w.list.item(7).text() == 'Шкала для ЗАКАЗ'); w.grab().save(os.path.join(out, 'main.png'))
    print('ИТОГ', fails or 'всё прошло'); sys.stdout.flush(); w.saved = w.mark(); w.close(); os._exit(len(fails))
