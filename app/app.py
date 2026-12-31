"""PDF на пластину: кнопки Quite Imposing, клин CTP, подписи, шрифты и перевод RGB → CMYK."""
import hashlib
import json
import multiprocessing as mp
import os
import sys
import traceback

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')      # до numpy: иначе каждый процесс просит у Windows сотни лишних МБ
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
    rep, inks, depth = engine.analyze(path, step)
    with fitz.open(path) as doc:
        f = fonts.summary(doc)
    return dict(text=rep.text(), needs=rep.needs, rgb=rep.has_rgb, spots=rep.spots, inks=inks, depth=depth, fonts=f)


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


def painter(conn):
    """Рисует страницы, см. pool.py. Задание: (вид, файл, страница, …), None — отпустить файл. Ответ None: страница не рисуется.
    page: ширина и высота в точках экрана → (высота, ширина, точки RGB).
    inks: то же → (высота, ширина, краски, пантоны и их цвета, None).
    sheet: увеличение и что поставлено на лист → то же, последним файл, который рисовали."""
    import ctypes
    import fitz
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)      # не мешать окну и обработке
    fitz.TOOLS.mupdf_display_errors(False)
    doc = path = None

    def paint(kind, _, page, *a):
        if kind == 'page':
            w, h = a
            r = doc[page].rect
            p = doc[page].get_pixmap(matrix=fitz.Matrix(w / r.width, h / r.height), alpha=False)
            return p.height, p.width, p.samples
        import seps
        if kind == 'inks':
            w, h = a
            pg = doc[page]
            found = seps.spots(pg)
            return h, w, seps.planes(pg, found[0], (0, 0, w, h), w / pg.rect.width, h / pg.rect.height).tobytes(), found[1], found[2], None
        z, extra = a
        if extra is None: return sheet(doc, page, z) + (None,)
        import engine
        engine.page_file(path, page, colours=seps.spots(doc[page])[2], **extra)
        with fitz.open(extra['dst']) as d: return sheet(d, 0, z) + (extra['dst'],)

    def sheet(d, page, z):
        import seps
        pg = d[page]
        found = seps.spots(pg)
        a = seps.planes(pg, found[0], (pg.rect * fitz.Matrix(z, z)).irect, z, z)
        return a.shape[0], a.shape[1], a.tobytes(), found[1], found[2]

    while True:
        try:
            k = conn.recv()
        except EOFError:
            return
        if doc is not None and (k is None or k[1] != path):
            doc.close()
            doc = path = None
        if k is None: continue
        try:
            if doc is None: doc, path = fitz.open(k[1]), k[1]
            r = paint(*k)
        except Exception:
            r = None
        conn.send(r)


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
