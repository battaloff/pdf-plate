"""Проверка окна без участия человека: python test_app.py [pdf] [папка снимков]"""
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
    ok('настройки 1.2.0 читаются', w.cfg['black'] == 20 and len(w.els) == 6 and all(e['id'] for e in w.els))
    w.grab().save(os.path.join(out, 'ui0.png'))
    # открытие ничего не меняет и не занимает файл
    w.open(src); ok('проверка файла', ready() and w.info is not None, w.l_rgb.text() + ' | ' + w.l_font.text())
    ok('при открытии ничего не ставится', not w.on and not w.items and w.mark() == w.saved and len(w.hist) == 1)
    os.rename(src, src + '.x'); os.rename(src + '.x', src); ok('исходный файл свободен', open(src, 'rb').read() == before)
    ok('RGB найден, кнопка доступна', w.info['rgb'] and w.b_cmyk.isEnabled()); old = mm()
    # кнопки по одной и отмена
    ok('чужая команда недоступна', len(w.tools) == 1)
    w.tools[0].click(); ok('кнопка размера', ready() and mm() == (700, 500) and w.hist[-1]['label'] == '700-500', str(mm()))
    w.b_cmyk.click(); ready(); ok('RGB → CMYK по кнопке', not w.info['rgb'] and not w.b_cmyk.isEnabled(), w.l_rgb.text())
    if w.info['fonts']['missing']:
        w.b_embed.click(); ready(); ok('шрифты встроены', not w.info['fonts']['missing'], w.l_font.text() + ' ' + str(said)); said.clear()
    if w.info['fonts']['full']: w.b_subset.click(); ready(); ok('subset', not w.info['fonts']['full'], w.l_font.text())
    n = len(w.hist); w.b_marks.click(); ok('набор поставлен', len(w.items) >= 4 and len(w.hist) == n + 1, str(len(w.items)))
    QTest.qWait(300); w.grab().save(os.path.join(out, 'ui1.png'))
    while w.pos: w.step(-1)
    ok('отмена до исходного', mm() == old and w.info['rgb'] and not w.items and w.mark() == w.saved)
    while w.pos < len(w.hist) - 1: w.step(1)
    ok('повтор', mm() == (700, 500) and not w.info['rgb'] and len(w.items) >= 4 and w.mark() != w.saved)
    # перетащить текст мышкой
    w.add_text(); el = w.cur; w.fit(); QTest.qWait(300); it = w.items[el['id']]
    p0 = w.view.mapFromScene(it.sceneBoundingRect().center()); v = w.view.viewport()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=p0)
    for i in range(1, 9): QTest.mouseMove(v, p0 + (QPointF(80, -50) * i / 8).toPoint()); QTest.qWait(15)
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=p0 + QPointF(80, -50).toPoint()); QTest.qWait(200)
    k = w.view.transform().m11() * marks.MM
    ok('перетаскивание меняет сдвиг', abs(el['dx'] - 80 / k) < 3 and abs(el['dy'] - 50 / k) < 3, f"{el['dx']} {el['dy']} ждали {80/k:.1f} {50/k:.1f}")
    n = len(w.hist)
    for t in ('З', 'За', 'Заказ №125'): w.changed('text', t)
    ok('набор текста — одна запись в отмене', len(w.hist) == n + 1); w.step(-1); ok('отмена правки текста', w.cur['text'] == 'Текст'); w.step(1)
    ok('свой текст не попал в набор', not w.cur['enabled'])
    for sc in w.findChildren(W.QScrollArea): ok('панель не обрезана', sc.widget().minimumSizeHint().width() <= sc.viewport().width(), f'{sc.widget().minimumSizeHint().width()} в {sc.viewport().width()}')
    # сохранение
    real, w.tell = w.tell, lambda t, d, loud=False: said.append(t)
    dst = os.path.join(out, 'ui_out.pdf'); W.QFileDialog.getSaveFileName = lambda *a, **k: (dst, '')
    if os.path.exists(dst): os.remove(dst)
    said.clear(); w.acts['save'].trigger(); ok('сохранение', wait(lambda: bool(said)) and os.path.exists(dst), str(said)); ok('после сохранения изменений нет', w.mark() == w.saved)
    with pikepdf.open(dst) as p: b = marks.page_box(p.pages[0]); ok('размер готового файла', [round((b[2] - b[0]) / marks.MM), round((b[3] - b[1]) / marks.MM)] == [700, 500])
    ok('Ctrl+Shift+S назначено', 'Ctrl+Shift+S' in [s.toString() for s in w.acts['save'].shortcuts()])
    W.QFileDialog.getSaveFileName = lambda *a, **k: (src, ''); said.clear(); w.ask_save(); ok('исходник защищён', said and 'исходный' in said[0] and open(src, 'rb').read() == before)
    # несохранённое: отмена закрытия оставляет окно
    w.clear_marks(); leave, w.leave = w.leave, lambda: False; w.close(); ok('несохранённое не теряется', w.isVisible() and w.doc is not None); w.leave = leave
    w.saved = w.mark()
    # ошибки и пакет
    d = tempfile.mkdtemp(); bad = os.path.join(d, 'битый.pdf'); open(bad, 'w').write('не pdf')
    said.clear(); w.open(bad); ok('битый файл не роняет окно', said and w.path == src and w.doc is not None)
    acts = dict(size=1, **{k: 1 for k in ('cmyk', 'embed', 'subset', 'marks')})
    def run(b):
        b.dir = d; b.size.setCurrentIndex(1); [c.setChecked(True) for c in b.c.values()]; b.grab().save(os.path.join(out, 'batch.png')); return b.DialogCode.Accepted
    S.Batch.exec = run; said.clear(); w.run_batch([src, bad, src]); wait(lambda: bool(said))
    ok('пакет: 2 готово, 1 с понятной ошибкой', said and '2 из 3' in said[0] and 'битый' in said[0], str(said)); print('   ', os.listdir(d))
    with pikepdf.open(os.path.join(d, os.path.basename(src)[:-4] + '_plate.pdf')) as p: b = marks.page_box(p.pages[0]); ok('пакет: размер листа', [round((b[2] - b[0]) / marks.MM), round((b[3] - b[1]) / marks.MM)] == [700, 500])
    w.do_cmyk(); w.stop(); ok('остановка', not w.busy); w.open(src); ok('после остановки работает', ready() and w.info is not None)
    # настройки: каждая страница, темы
    for th in ('light', 'dark'):
        w.option(theme=th); s = S.Settings(w); s.show()
        for i in range(s.pages.count()): s.nav.setCurrentRow(i); QTest.qWait(40); s.grab().save(os.path.join(out, f'set-{th}-{i}.png'))
        s.close(); w.grab().save(os.path.join(out, f'ui-{th}.png'))
    w.option(theme='dark', ui_size=11, suffix='_x'); ok('настройки записаны', V.Config(w.profiles)['ui_size'] == 11 and V.Config(w.profiles)['suffix'] == '_x' and 'to_cmyk' not in V.Config.read())
    w.store.export(os.path.join(d, 'b.plate')); w.store.change([size]); w.store.load(os.path.join(d, 'b.plate')); ok('кнопки в файл и обратно', len(w.store.items) == 2)
    # второе окно — отдельный процесс, --quit закрывает его
    import subprocess
    pr = subprocess.Popen([sys.executable, A.__file__, src]); ok('второе окно открывается', wait(lambda: len(A.others()) == 1, 40)); QTest.qWait(1500)
    code = f"import sys; sys.path.insert(0, {os.path.dirname(os.path.abspath(A.__file__))!r}); import app; app.others = lambda: [app.PIPE + '{pr.pid}']; app.quit_running()"
    subprocess.run([sys.executable, '-c', code]); ok('--quit закрывает окно', wait(lambda: pr.poll() is not None, 10) and not A.others())
    # обновление: найдено → скачано → проверено → передано установщику
    import updater, http.server, threading, functools, hashlib
    srv = tempfile.mkdtemp(); body = os.urandom(3_000_000); open(os.path.join(srv, 'PDF-plate-setup.exe'), 'wb').write(body)
    man = lambda v, h: open(os.path.join(srv, 'latest.json'), 'w').write(json.dumps(dict(version=v, file='PDF-plate-setup.exe', sha256=h, size=len(body), notes='')))
    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    hs = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(H, directory=srv)); threading.Thread(target=hs.serve_forever, daemon=True).start()
    updater.BASE = f'http://127.0.0.1:{hs.server_port}/'; good = hashlib.sha256(body).hexdigest()
    said.clear(); ran = []; updater.install = ran.append
    # раздел «Обновление»: список версий и возврат на прошлую
    N = A.sys.modules['version'].VERSION; updater.LIST = updater.BASE + 'list.json'; updater.FILES = updater.BASE
    rel = lambda v, **k: dict(tag_name='v' + v, published_at='2026-12-30T08:00:00Z', body='что нового в ' + v, assets=[dict(name='PDF-plate-setup.exe', size=len(body), digest='sha256:' + good)], **k)
    open(os.path.join(srv, 'list.json'), 'w').write(json.dumps([rel('1.0.1'), rel(N), rel('98.0', draft=True), rel('чужой'), dict(rel('1.0.2'), assets=[])]))
    os.mkdir(os.path.join(srv, 'v1.0.1')); open(os.path.join(srv, 'v1.0.1', 'PDF-plate-setup.exe'), 'wb').write(body)
    s = S.Settings(w); s.show(); ok('без спроса в сеть не ходит', not s.asked); s.nav.setCurrentRow(6); wait(lambda: s.vers.count() > 0, 10)
    ok('список версий', [s.vers.item(i).version['version'] for i in range(s.vers.count())] == [N, '1.0.1'] and 'последняя' in s.l_ver.text() and s.b_ver.text() == 'Уже стоит' and not s.b_ver.isEnabled(), s.l_ver.text())
    s.vers.setCurrentRow(1); ok('выбрана прошлая', s.b_ver.text() == 'Вернуться на 1.0.1' and s.b_ver.isEnabled() and '1.0.1' in s.notes.toPlainText()); s.grab().save(os.path.join(out, 'versions.png'))
    asks = []; real_exec, real_clicked, real_close = MB.exec, MB.clickedButton, w.close; MB.exec = lambda m: asks.append(m.text()); MB.clickedButton = lambda m: m.buttons()[0]; w.close = lambda: None
    saved, w.saved = w.saved, w.mark(); s.b_ver.click(); ok('прошлая версия скачана и передана установщику', wait(lambda: bool(ran), 20) and open(ran[0], 'rb').read() == body and 'Вернуться' in asks[0] and not s.isVisible(), str(asks)); w.saved = saved
    MB.exec, MB.clickedButton, w.close = real_exec, real_clicked, real_close; ran.clear(); updater.LIST = updater.BASE + 'нет'.encode().hex(); s = S.Settings(w, 6); s.show(); ok('нет списка — понятная ошибка', wait(lambda: 'не получен' in s.l_ver.text(), 10), s.l_ver.text()); s.close()
    man(A.sys.modules['version'].VERSION, good); w.look_update(True); wait(lambda: bool(said)); ok('та же версия: обновлять нечего', 'последняя' in said[0], str(said))
    man('99.0', '0' * 64); w.look_update(False); ok('новая версия показана', wait(lambda: w.new is not None, 10) and w.a_upd.isVisible())
    said.clear(); w.load_update(); wait(lambda: bool(said), 20); ok('подменённый файл не запускается', not ran and 'контрольная' in said[0], str(said))
    tmp = w.space.dir; w.put_marks(); w.offer_update(); ok('обновление не теряет несохранённое', 'Сначала сохраните' in said[-1]); w.saved = w.mark()
    man('99.0', good); w.new = None; w.look_update(False); wait(lambda: w.new is not None, 10); w.load_update()
    ok('обновление скачано и программа вышла', wait(lambda: bool(ran), 20) and open(ran[0], 'rb').read() == body and not w.isVisible() and not w.poll.isActive())
    ok('рабочие копии убраны', not os.path.exists(tmp)); ok('исходник цел', open(src, 'rb').read() == before)
    print('ИТОГ', fails or 'всё прошло'); sys.stdout.flush(); os._exit(len(fails))
