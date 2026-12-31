"""Проверка показа красок, RGB, оверпринта, групп и горячих клавиш: python test_show.py [pdf] [папка снимков]"""
import os, sys, time, tempfile, json
if __name__ == '__main__':
    home = os.environ['PLATEMARKS_HOME'] = tempfile.mkdtemp(); os.environ['PLATEMARKS_QUITE'] = tempfile.mkdtemp()
    out = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp()
    if len(sys.argv) > 1: src = os.path.abspath(sys.argv[1])
    else:                                             # свой образец: RGB-плашка и текст невстроенным шрифтом
        import fitz
        src = os.path.join(out, 'образец.pdf'); d = fitz.open(); p = d.new_page(width=600, height=400)
        p.draw_rect((20, 20, 60, 60), color=None, fill=(1, 0, 0)); p.insert_text((20, 300), 'RGB'); d.new_page(width=600, height=400); d.save(src); d.close()
    before = open(src, 'rb').read(); sys.argv = sys.argv[:1]
    import buttons
    size = buttons.size_button('700-500', 700, 500); bad_b = dict(group='СВОИ', name='чужая', steps=[dict(cmd='Booklet', p={})])
    buttons.Store(home).change([size, bad_b])
    json.dump(dict(to_cmyk=True, tray_told=True, black=20, elements=__import__('marks').default_elements()), open(os.path.join(home, 'settings.json'), 'w'))   # настройки 1.2.0
    import app as A
    from PyQt6 import QtWidgets as W
    from PyQt6.QtCore import Qt, QPointF
    from PyQt6.QtTest import QTest
    import pikepdf
    q, w = A.main()
    import settings as S, window as V, marks
    fails, said, asked = [], [], []

    def ok(n, c, i=''):
        print('OK  ' if c else 'FAIL', n, i); c or fails.append(n)

    def wait(cond, t=60):
        e = time.time() + t
        while time.time() < e and not cond(): QTest.qWait(30)
        return cond()
    ready = lambda: wait(lambda: not w.busy)
    MB = W.QMessageBox
    MB.warning = lambda *a: said.append('WARN ' + str(a[2])); MB.information = lambda *a: said.append(str(a[2]))
    MB.question = lambda *a: (asked.append(a[2]), MB.StandardButton.Yes)[1]
    mm = lambda: tuple(round(v / marks.MM) for v in w.size_pt)
    d = tempfile.mkdtemp(); w.open(src); ready()
    w.saved = w.mark()
    # краски: пантон, оверпринт, цветоделение, RGB на листе
    from pikepdf import Array, Dictionary, Name
    spot = os.path.join(d, 'пантон.pdf'); p = pikepdf.new(); p.add_blank_page(page_size=(600, 400)); p.add_blank_page(page_size=(600, 400))
    p.pages[0].Resources = Dictionary(ColorSpace=Dictionary(P=Array([Name.Separation, Name('/PANTONE 485 C'), Name.DeviceCMYK, Dictionary(FunctionType=2, Domain=[0, 1], C0=[0] * 4, C1=[0, .95, 1, 0], N=1)])))
    p.pages[0].Contents = p.make_stream(b'1 0 0 0 k 0 0 600 200 re f /P cs 1 scn 0 200 300 200 re f 0 0 0 1 k 100 50 100 100 re f 1 0 0 rg 400 250 100 100 re f'); p.save(spot); p.close()
    shown = []; real_note, w.spots_note = w.spots_note, lambda: shown.append(list(w.info['spots']))
    w.open(spot); ready(); ok('предупреждение о пантонах', shown == [['PANTONE 485 C']])
    w.cfg['warn_spots'] = False; w.open(spot); ready(); ok('предупреждение отключается', len(shown) == 1); w.spots_note = real_note
    plate = lambda x, y: [int(round(v / 2.55)) for v in w.flat[int(w.flat.shape[0] * y / 400), int(w.flat.shape[1] * x / 600)]]
    w.acts['plates'].trigger(); shows = lambda: wait(lambda: not w.busy and w.cover is not None and not w.again.isActive(), 20)
    ok('цветоделение включилось', shows() and w.extra[1].names[4:] == ['PANTONE 485 C'] and w.acts['plates'].isChecked())
    ok('краски на своих формах', plate(50, 100) == [0, 0, 0, 0, 100] and plate(50, 300) == [100, 0, 0, 0, 0] and plate(150, 300) == [0, 0, 0, 100, 0], str(plate(150, 300)))
    w.probe(QPointF(50, 100)); ok('проценты под мышкой', w.inks.topLevelItem(4).text(1) == '100 %' and '100' in w.l_sum.text(), w.l_sum.text())
    w.ink_solo(w.inks.topLevelItem(4), 0); QTest.qWait(300); im = w.cover.pixmap().toImage(); c = lambda x, y: im.pixelColor(int(im.width() * x / 600), int(im.height() * y / 400)).lightness()
    ok('одна краска — как плёнка', c(50, 100) == 0 and c(50, 300) == 255 and w.b_all.isEnabled()); w.grab().save(os.path.join(out, 'plates.png')); w.ink_set(set())
    w.acts['over'].trigger(); ready(); ok('чёрный оверпринт', 'Оверпринт' in w.hist[-1]['label'] and shows() and plate(150, 300) == [100, 0, 0, 100, 0], str(plate(150, 300)))
    w.put_marks(); QTest.qWait(400); ok('подписи видны на формах', shows() and w.flat[..., 3].sum() > 0 and all(not i.isVisible() for i in w.items.values()))
    w.zoom_bottom(); w.zoom(4); QTest.qWait(500); ok('крупный вид форм', w.fine is not None); w.fit(); w.go(1); ok('другая страница', shows() and w.extra[0][2] == 1); w.go(-1); shows()
    w.acts['plates'].trigger(); ok('обычный вид вернулся', w.mode is None and w.cover is None and all(i.isVisible() for i in w.items.values()))
    w.acts['rgb'].trigger(); ok('RGB подсвечен', shows()); im = w.cover.pixmap().toImage(); at = lambda x, y: im.pixelColor(int(im.width() * x / 600), int(im.height() * y / 400)).red()
    ok('подсвечено только RGB', at(450, 100) == 255 and at(50, 300) < 60, f'{at(450, 100)} {at(50, 300)}'); w.acts['rgb'].trigger()
    w.cfg['over_auto'] = True; w.saved = w.mark(); w.open(spot); ready(); QTest.qWait(200); ready(); ok('оверпринт сразу при открытии', len(w.hist) == 2 and w.pos == 1); w.step(-1); ok('и его можно отменить', w.pos == 0); w.cfg['over_auto'] = False
    # группы и горячие клавиши
    f = next(x for x in w.findChildren(V.Fold) if x.name == 'СВОИ' and not x.isHidden()); f.head.click(); ok('группа сворачивается', f.body.isHidden() and 'СВОИ' in V.Config.read()['folded']); w.fill_buttons()
    f = [x for x in w.findChildren(V.Fold) if x.name == 'СВОИ'][-1]; ok('и остаётся свёрнутой', f.body.isHidden()); w.e_find.setText('700'); f = [x for x in w.findChildren(V.Fold) if x.name == 'СВОИ'][-1]; ok('поиск раскрывает', not f.body.isHidden()); w.e_find.clear()
    w.activateWindow(); w.view.setFocus(); QTest.keySequence(w, V.QKeySequence('Ctrl+Alt+Shift+A')); ok('Ctrl+Alt+Shift+A ставит набор', len(w.on) >= 6, str(len(w.on))); w.step(-1)
    s = S.Settings(w, 4); s.fill_keys('over'); s.kedit.setKeySequence(V.QKeySequence('Ctrl+Alt+Shift+A')); s.set_key(); ok('занятое сочетание не отдаётся', 'уже занято' in s.l_key.text(), s.l_key.text())
    s.kedit.setKeySequence(V.QKeySequence('Ctrl+Alt+Shift+B')); s.set_key(); ok('своё сочетание', w.acts['over'].shortcut().toString() == 'Ctrl+Alt+Shift+B' and V.Config.read()['keys'] == {'over': 'Ctrl+Alt+Shift+B'}); s.put_key(None); ok('как было', not w.acts['over'].shortcuts())
    s.fill_keys(w.store.items[0]); s.kedit.setKeySequence(V.QKeySequence('Ctrl+Alt+Shift+7')); s.set_key(); s.close(); QTest.keySequence(w, V.QKeySequence('Ctrl+Alt+Shift+7')); ready(); ok('клавиши у кнопки размера', w.hist[-1]['label'] == '700-500', w.hist[-1]['label']); w.saved = w.mark()
    # то же на русской раскладке: настоящее нажатие Windows
    import ctypes; u = ctypes.windll.user32; u.LoadKeyboardLayoutW.restype = ctypes.c_void_p; ru = u.LoadKeyboardLayoutW('00000419', 0); u.GetKeyboardLayout.restype = ctypes.c_void_p; was = u.GetKeyboardLayout(0)
    if ru and u.ActivateKeyboardLayout(ctypes.c_void_p(ru), 0):
        QTest.qWait(50); st = (ctypes.c_ubyte * 256)()
        for k in (0x10, 0x11, 0x12, 0xA0, 0xA2, 0xA4): st[k] = 0x80
        n = len(w.on); u.SetKeyboardState(st); u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        u.SendMessageW(int(w.winId()), 0x104, 0x41, (1 << 29) | (0x1E << 16) | 1); u.SetKeyboardState((ctypes.c_ubyte * 256)()); QTest.qWait(100)
        print('    русская раскладка: было', n, 'стало', len(w.on)); u.ActivateKeyboardLayout(ctypes.c_void_p(was), 0)
    # лента миниатюр
    import fitz; L = w.strip; done = lambda: wait(lambda: not w.pool.busy() and not L.soon.isActive(), 40); middle = w.view.parentWidget()
    many = os.path.join(d, 'много.pdf'); p = fitz.open()
    for i in range(300): g = p.new_page(width=600, height=400 if i % 2 else 800); g.draw_rect(g.rect, color=None, fill=(i % 3 == 0, i % 3 == 1, i % 3 == 2))
    p.save(many); p.close(); w.saved = w.mark(); t = time.time(); w.open(many); t = time.time() - t; ready(); done()
    tone = lambda n: L.picture(n).toImage().pixelColor(9, 9).getRgb()[:3]
    ok('миниатюры снизу', L.isVisible() and L.count() == 300 and L.y() > w.view.y() and [tone(n) for n in range(3)] == [(255, 0, 0), (0, 255, 0), (0, 0, 255)], f'открыт за {t:.1f} с')
    ok('рисуются только видимые', 5 < len(L.cache) < 120, str(len(L.cache))); ok('форма страницы', L.thumbs[0][0] < L.thumbs[0][1] and L.thumbs[1][0] > L.thumbs[1][1], str(L.thumbs[:2]))
    ok('лист целиком над лентой', w.view.geometry().bottom() < L.y() and w.view.mapFromScene(w.sheet.rect()).boundingRect().height() <= w.view.viewport().height())
    QTest.mouseClick(L.viewport(), Qt.MouseButton.LeftButton, pos=L.visualItemRect(L.item(2)).center()); ok('щелчок открывает страницу', w.page == 2 and w.e_page.text() == '3')
    QTest.keyClick(L, Qt.Key.Key_Right); ok('стрелка листает', w.page == 3); w.go(246); done(); ok('лента идёт за страницей', w.page == 249 and L.currentRow() == 249 and L.viewport().rect().intersects(L.visualItemRect(L.item(249))) and bool(L.picture(249)))
    w.grab().save(os.path.join(out, 'strip-bottom.png')); b = L.horizontalScrollBar(); b.setValue(0); done(); w.option(strip='top'); QTest.qWait(100); done(); ok('миниатюры сверху', L.y() < w.view.y() and V.Config.read()['strip'] == 'top' and w.a_strip['strip', 'top'].isChecked())
    w.grab().save(os.path.join(out, 'strip-top.png')); h = L.height(); w.option(strip_size='big'); ok('крупнее', L.height() > h); w.option(strip_size='mid')
    w.go(-249); w.do(dict(do='quite', name=size['name'], steps=size['steps'])); ready(); done(); ok('после изменения миниатюры новые', L.key(0)[1] == w.work and L.key(0) in L.cache and L.thumbs[0] == L.thumbs[1] and L.toolTip() == '' and '700 × 500' in L.item(0).toolTip(), L.item(0).toolTip())
    n = len(L.cache); w.step(-1); QTest.qWait(80); ok('отмена берёт готовые', not L.want and len(L.cache) == n and tone(1) == (0, 255, 0))
    w.view.setFocus(); QTest.keySequence(w, V.QKeySequence('F4')); ok('F4 прячет', not L.isVisible() and not w.strip_line.isVisible() and not w.acts['strip'].isChecked()); QTest.keySequence(w, V.QKeySequence('F4')); done(); ok('F4 возвращает', L.isVisible() and bool(L.picture(0)))
    s = S.Settings(w, 0); c = next(x for x in s.findChildren(V.Combo) if x.findData('off') >= 0); ok('место в настройках', c.currentData() == 'top'); c.setCurrentIndex(c.findData('off')); ok('настройка прячет', not L.isVisible()); c.setCurrentIndex(c.findData('bottom')); ok('настройка ставит вниз', L.isVisible() and L.y() > w.view.y()); s.close()
    w.pool.end(); L.want.clear(); w.want.clear(); L.cache.clear(); w.pool.kick(); w.pool.slots[0].proc.terminate(); ok('упавший процесс не мешает', wait(lambda: len(L.cache) > 5, 30) and done() and sum(v is False for v in L.cache.values()) == 1, str(len(L.cache)))
    # краски на миниатюрах: на 1-й Cyan, на 2-й пантон, на 3-й чёрный и другой пантон
    three = os.path.join(d, 'три.pdf'); p = pikepdf.new(); sp = lambda n, *c: Array([Name.Separation, Name('/' + n), Name.DeviceCMYK, Dictionary(FunctionType=2, Domain=[0, 1], C0=[0] * 4, C1=list(c), N=1)])
    for body in (b'1 0 0 0 k', b'/P cs 1 scn', b'0 0 0 1 k 0 0 300 400 re f /Q cs 1 scn 300 0 300 400 re f 0 0 0 0 k 0 0 0 0 re f'):
        p.add_blank_page(page_size=(600, 400)); g = p.pages[-1]; g.Resources = Dictionary(ColorSpace=Dictionary(P=sp('PANTONE 485 C', 0, .95, 1, 0), Q=sp('Varnish', .5, 0, 0, 0)))
        g.Contents = p.make_stream(body + (b'' if b're' in body else b' 0 0 600 400 re f'))
    p.save(three); p.close(); w.saved = w.mark(); w.open(three); ready(); done(); full = lambda n: L.picture(n).toImage(); at = lambda n, x=.25: (lambda m: m.pixelColor(int(m.width() * x), m.height() // 2).lightness())(full(n)); plain = [full(n) for n in range(3)]
    w.acts['plates'].trigger(); shows(); done(); ok('миниатюры по краскам', L.by_inks() and len([k for k in L.cache if k[0] == 'inks' and k[1] == w.work]) == 3)
    w.ink_solo(next(w.inks.topLevelItem(i) for i in range(w.inks.topLevelItemCount()) if w.inks.topLevelItem(i).text(0) == 'Black'), 0); QTest.qWait(50); n = len(L.cache)
    ok('один чёрный на всех страницах', [at(0), at(1), at(2), at(2, .75)] == [255, 255, 0, 255] and len(L.cache) == n, str([at(0), at(1), at(2), at(2, .75)])); w.grab().save(os.path.join(out, 'strip-plates.png'))
    w.ink_set({'Cyan', 'Magenta', 'Yellow', 'Black', 'Varnish'}); ok('один пантон: видно, на какой он странице', [at(0), at(1), at(2), at(2, .75)] == [255, 0, 255, 255], str([at(0), at(1), at(2), at(2, .75)]))
    w.acts['strip_inks'].trigger(); done(); ok('выключатель: миниатюры обычные', w.mode == 'plates' and not L.by_inks() and [full(n) for n in range(3)] == plain and V.Config.read()['strip_inks'] is False and not w.acts['strip_inks'].isChecked())
    s = S.Settings(w, 0); c = next(x for x in s.findChildren(W.QCheckBox) if 'миниатюрах' in x.text()); ok('галочка в настройках', not c.isChecked()); c.setChecked(True); done(); ok('включается обратно', L.by_inks() and at(1) == 0 and w.acts['strip_inks'].isChecked()); s.close()
    ok('соседний лист готов заранее', wait(lambda: w.sheet_key(1) in w.sheets, 20)); w.go(1); ok('листается без ожидания', w.cover is not None and w.extra[0][2] == 1 and 'PANTONE 485 C' in w.extra[1].names)
    w.put_marks(); ok('со шкалой соседние тоже', shows() and w.extra[0][3] != '[]' and wait(lambda: w.sheet_key(2) in w.sheets and w.sheet_key(0) in w.sheets, 20)); w.go(-1); ok('шкала на форме', w.cover is not None and w.flat[..., 3].any())
    e = w.cb_prof.currentIndex(); same = w.extra[1].profile; w.cb_prof.setCurrentIndex((e + 1) % w.cb_prof.count()); ok('другой профиль', w.cb_prof.count() < 2 or shows() and w.extra[1].profile != same); w.cb_prof.setCurrentIndex(e); shows()
    w.acts['plates'].trigger(); done(); ok('обычный вид: обычные миниатюры', [full(n) for n in range(3)] == plain); ok('рисующих процессов немного', len(w.pool.slots) <= 4)
    p = w.pool.slots; w.acts['plates'].trigger(); w.pool.end(); w.want.clear(); L.want.clear(); w.sheets.clear(); w.drop_extra(); w.refresh(); [x.proc.terminate() for x in p if x.job and x.job[0] == 'sheet']; bad = len(said); ok('упала страница: сказано, вид обычный', wait(lambda: w.mode is None, 20) and len(said) == bad + 1 and 'не рисуется' in said[-1], str(said[-1:])); w.sheets.clear()
    one = os.path.join(d, 'одна.pdf'); p = fitz.open(); p.new_page(); p.save(one); p.close(); w.saved = w.mark(); w.open(one); ready(); ok('одна страница — ленты нет', not L.isVisible() and L.count() == 0)
    w.open(many); w.close_file(); ok('файл закрыт — ленты нет', not L.isVisible())
    w.saved = w.mark(); w.open(src); ready()
    ok('исходник цел', open(src, 'rb').read() == before)
    print('ИТОГ', fails or 'всё прошло'); sys.stdout.flush(); w.saved = w.mark(); w.close(); os._exit(len(fails))
