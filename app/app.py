"""PDF на пластину: кнопки Quite Imposing, клин CTP, подписи, шрифты и перевод RGB → CMYK."""
import hashlib
import json
import multiprocessing as mp
import os
import sys
import traceback

APP = 'PDF на пластину'
HOME = os.environ.get('PLATEMARKS_HOME') or os.path.join(os.environ.get('APPDATA', '.'), 'PDF-plate')
CFG = os.path.join(HOME, 'settings.json')
PIPE = 'PDF-plate-' + hashlib.sha256(os.path.normcase(os.path.abspath(HOME)).encode()).hexdigest()[:16] + '-'


# ---------- открытые окна программы (каждое — свой процесс) ----------
def others():
    """Имена каналов других открытых окон."""
    return [n for n in os.listdir('\\\\.\\pipe\\') if n.startswith(PIPE) and n != PIPE + str(os.getpid())]


def quit_running():
    """Закрыть все окна программы и дождаться выхода (нужно при удалении)."""
    import ctypes
    from ctypes import wintypes
    from PyQt6.QtNetwork import QLocalSocket
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    for n in others():
        h = k.OpenProcess(0x00100000, False, int(n[len(PIPE):]))
        s = QLocalSocket()
        s.connectToServer(n)
        if s.waitForConnected(500):
            s.write(b'quit\n')
            s.waitForBytesWritten(1000)
        if h:
            k.WaitForSingleObject(wintypes.HANDLE(h), 10000)
            k.CloseHandle(wintypes.HANDLE(h))


# ---------- отдельный процесс: проверка и запись не подвешивают окно ----------
def look(path, step):
    import engine
    import fitz
    import fonts
    rep, inks = engine.analyze(path, step)
    with fitz.open(path) as doc:
        f = fonts.summary(doc)
    return dict(text=rep.text(), needs=rep.needs, rgb=rep.has_rgb, spots=rep.spots, inks=inks, fonts=f)


def worker(conn):
    import buttons
    import engine
    while True:
        try:
            job = conn.recv()
        except EOFError:
            return
        step = lambda i, n: conn.send(('step', job['id'], i, n))
        try:
            if job['do'] == 'plates':
                conn.send(('done', job['id'], engine.page_file(job['src'], job['page'], job['count'], job['elements'], job['profile'],
                                                               job['name'], job['dst'])))
                continue
            if job['do'] == 'rgb':
                conn.send(('done', job['id'], engine.rgb_mask(job['src'], job['page'], job['dst'])))
                continue
            res = dict(done=[], warnings=[])
            if job['do'] != 'look':
                res = engine.run(job['src'], job['dst'], job['acts'], job['name'], buttons.Store(HOME).find, job.get('tmp'), step)
            if job['do'] != 'save' and not job.get('dry'):
                res['info'] = look(job['dst'] if res['done'] else job['src'], step)
            conn.send(('done', job['id'], res))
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


def thumbs(conn):
    """Процесс миниатюр: лента просит страницу, в ответ ширина, высота, шаг строки и точки. None — отпустить файл."""
    import ctypes
    import fitz
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)      # не мешать окну и обработке
    fitz.TOOLS.mupdf_display_errors(False)
    doc = path = None
    while True:
        try:
            k = conn.recv()
        except EOFError:
            return
        if doc is not None and (k is None or k[0] != path):
            doc.close()
            doc = path = None
        if k is None: continue
        try:
            if doc is None: doc, path = fitz.open(k[0]), k[0]
            pg = doc[k[1]]
            p = pg.get_pixmap(matrix=fitz.Matrix(k[2] * k[4] / pg.rect.width, k[3] * k[4] / pg.rect.height), alpha=False)
            conn.send((p.width, p.height, p.stride, bytes(p.samples)))
        except Exception:
            conn.send((0, 0, 0, None))


def main():
    from window import start
    return start(sys.argv[1:])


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
    app, win = main()
    sys.exit(app.exec())
