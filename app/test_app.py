"""Проверка окна без участия человека: python test_app.py <pdf> <папка снимков>"""
import os, sys, time, tempfile, multiprocessing as mp
if __name__ == '__main__':
    os.environ['PLATEMARKS_HOME'] = tempfile.mkdtemp()
    out = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp()
    if len(sys.argv) > 1: src = os.path.abspath(sys.argv[1])
    else:                                             # свой образец: RGB-плашка и текст
        import fitz
        src = os.path.join(out, 'образец.pdf'); d = fitz.open(); p = d.new_page(width=600, height=400)
        p.draw_rect((20, 20, 60, 60), color=None, fill=(1, 0, 0)); p.insert_text((20, 300), 'RGB'); d.save(src); d.close()
    sys.argv = sys.argv[:1]
    import app as A
    from PyQt6 import QtWidgets as W
    from PyQt6.QtCore import Qt, QPointF
    from PyQt6.QtTest import QTest
    q, w = A.main()
    fails = []

    def ok(n, c, i=''):
        print('OK  ' if c else 'FAIL', n, i); c or fails.append(n)

    def wait(cond, t=60):
        e = time.time() + t
        while time.time() < e and not cond(): QTest.qWait(30)
        return cond()
    w.grab().save(os.path.join(out, 'ui0.png'))
    w.open(src); ok('проверка файла завершилась', wait(lambda: w.info is not None)); print('   ', w.l_rgb.text())
    QTest.qWait(500); w.grab().save(os.path.join(out, 'ui1.png'))
    ok('элементы на листе', len(w.items) >= 5, str(len(w.items)))
    w.select(w.els[1]); w.zoom_bottom(); QTest.qWait(600); w.grab().save(os.path.join(out, 'ui2.png'))
    # перетащить текст мышкой
    w.fit(); QTest.qWait(400)
    w.add_text(); el = w.cur; it = w.items[id(el)]; QTest.qWait(200)
    p0 = w.view.mapFromScene(it.sceneBoundingRect().center()); v = w.view.viewport()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=p0)
    for i in range(1, 9): QTest.mouseMove(v, p0 + (QPointF(80, -50) * i / 8).toPoint()); QTest.qWait(15)
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=p0 + QPointF(80, -50).toPoint()); QTest.qWait(200)
    k = w.view.transform().m11() * A.sys.modules['marks'].MM
    side = w.props.parentWidget(); sc = side.parentWidget()
    ok('панель не обрезана', side.minimumSizeHint().width() <= sc.width(), f'{side.minimumSizeHint().width()} в {sc.width()}')
    ok('перетаскивание меняет сдвиг', abs(el['dx'] - 80 / k) < 3 and abs(el['dy'] - 50 / k) < 3, f"{el['dx']} {el['dy']} ждали {80/k:.1f} {50/k:.1f}")
    el['text'] = 'Заказ №125\nТираж 5000'; el['size'] = 40; w.draw(el); w.show_props(); QTest.qWait(200); w.grab().save(os.path.join(out, 'ui3.png'))
    said = []; w.tell = lambda t, d: said.append(t); W.QMessageBox.warning = lambda *a: said.append('WARN ' + str(a[-1]))
    dst = os.path.join(out, 'ui_out.pdf'); W.QFileDialog.getSaveFileName = lambda *a, **k: (dst, '')
    if os.path.exists(dst): os.remove(dst)
    w.ask_save(); ok('сохранение', wait(lambda: bool(said)) and os.path.exists(dst), str(said))
    W.QFileDialog.getSaveFileName = lambda *a, **k: (src, ''); said.clear(); w.ask_save(); ok('исходник защищён', said and 'исходный' in said[0])
    d = tempfile.mkdtemp(); bad = os.path.join(d, 'битый.pdf'); open(bad, 'w').write('не pdf')
    said.clear(); W.QFileDialog.getExistingDirectory = lambda *a, **k: d; w.run_batch([src, bad, src]); wait(lambda: bool(said))
    ok('пакет: 2 готово, 1 с понятной ошибкой', said and '2 из 3' in said[0] and 'битый' in said[0], str(said)); print('   ', os.listdir(d))
    said.clear(); w.open(bad); ok('битый файл не роняет окно', said and w.path == src)
    w.send('process', src=src, dst=os.path.join(d, 'x.pdf'), **w.settings()); w.stop(); ok('остановка', not w.busy and not os.path.exists(os.path.join(d, 'x.pdf.part')))
    w.open(src); ok('после остановки работает', wait(lambda: w.info is not None))
    # трей: крестик прячет, вторая копия будит, работа идёт и в спрятанном окне
    notes = []; w.note = lambda t, click=None, warn=False: notes.append(t); q.quit = lambda: None
    w.close(); ok('крестик прячет в трей', not w.isVisible() and w.poll.isActive() and w.tray.isVisible())
    ok('в трее рабочий процесс выключен', w.proc is None); ok('подсказка о трее один раз', len(notes) == 1)
    w.close(); w.show(); w.close(); ok('подсказка не повторяется', len(notes) == 1)
    import subprocess
    code = f"import sys; sys.path.insert(0, {os.path.dirname(os.path.abspath(A.__file__))!r}); import app; print(app.tell_running('show', {src!r}))"
    pr = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE); wait(lambda: pr.poll() is not None, 20)
    ok('вторая копия открывает окно первой', wait(lambda: w.isVisible(), 5) and pr.stdout.read().strip() == str(os.getpid()).encode())
    ok('и передаёт ей файл', wait(lambda: w.info is not None and w.path == src, 20))
    del w.tell; notes.clear(); big = os.path.join(d, 'из трея.pdf'); w.send('process', src=src, dst=big, **w.settings()); w.close()
    ok('запись в трее доходит до конца', wait(lambda: bool(notes), 30) and os.path.exists(big) and 'Готово' in notes[0], str(notes)); w.show()
    # обновление: найдено → скачано → проверено → передано установщику
    import updater, http.server, threading, functools, hashlib, json
    srv = tempfile.mkdtemp(); body = os.urandom(3_000_000); open(os.path.join(srv, 'PDF-plate-setup.exe'), 'wb').write(body)
    man = lambda v, h: open(os.path.join(srv, 'latest.json'), 'w').write(json.dumps(dict(version=v, file='PDF-plate-setup.exe', sha256=h, size=len(body), notes='')))
    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    hs = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(H, directory=srv)); threading.Thread(target=hs.serve_forever, daemon=True).start()
    updater.BASE = f'http://127.0.0.1:{hs.server_port}/'; good = hashlib.sha256(body).hexdigest()
    W.QMessageBox.information = lambda *a: said.append(str(a[-1])); said.clear(); ran = []; updater.install = ran.append
    man(A.sys.modules['version'].VERSION, good); w.look_update(True); wait(lambda: bool(said)); ok('та же версия: обновлять нечего', 'последняя' in said[0], str(said))
    man('99.0', '0' * 64); w.look_update(False); ok('новая версия показана', wait(lambda: w.new is not None, 10) and w.a_upd.isVisible())
    said.clear(); w.load_update(); wait(lambda: bool(said), 20); ok('подменённый файл не запускается', not ran and 'контрольная' in said[0], str(said))
    man('99.0', good); w.new = None; w.look_update(False); wait(lambda: w.new is not None, 10); w.load_update()
    ok('обновление скачано и программа вышла', wait(lambda: bool(ran), 20) and open(ran[0], 'rb').read() == body and not w.isVisible() and not w.poll.isActive() and not w.tray.isVisible())
    print('ИТОГ', fails or 'всё прошло'); sys.stdout.flush(); os._exit(len(fails))
