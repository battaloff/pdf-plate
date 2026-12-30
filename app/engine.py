"""Обработка файла целиком: проверка → CMYK → разметка → запись."""
import io
import os
import shutil
import datetime
import fitz
import pikepdf
import convert
import fonts
import impose
import marks
import numpy as np
import over
import rules
from PIL import Image


class PdfError(Exception):
    pass


def open_pair(path):
    try:
        return pikepdf.open(path), fitz.open(path)
    except pikepdf.PasswordError:
        raise PdfError('Файл закрыт паролем. Снимите защиту и откройте снова.')
    except Exception as e:
        raise PdfError(f'Файл не открывается как PDF: {e}')


def analyze(path, progress=None):
    pdf, doc = open_pair(path)
    with pdf:
        w = convert.Worker(pdf, doc, progress=progress)
        w.run()
        inks = w.page_inks
    doc.close()
    return w.rep, inks


def write(pdf, path):
    how = dict(compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.preserve)
    try:
        pdf.save(path, **how)
    except Exception as e:
        if 'XMP' not in str(e):
            raise
        pdf.save(path, fix_metadata_version=False, **how)       # испорченное описание файла печати не мешает


def process(src, dst, elements, to_cmyk=True, profile=None, black=.15, progress=None, now=None, name=None, at=None):
    """Исходный файл не меняется. Возвращает отчёт. name — имя для подписей, если src это рабочая копия,
    at — (номер, всего страниц), если в src только одна страница большого файла."""
    if os.path.abspath(src).lower() == os.path.abspath(dst).lower():
        raise PdfError('Нельзя записать результат поверх исходного файла. Выберите другое имя.')
    progress = progress or (lambda *a: None)
    pdf, doc = open_pair(src)
    tmp = dst + '.part'
    try:
        with pdf:
            color = convert.Color(profile) if profile else None
            if to_cmyk and color is None:
                raise PdfError('Не выбран CMYK-профиль.')
            w = convert.Worker(pdf, doc, color, convert=bool(to_cmyk), black=black, progress=progress)
            rep = w.run()
            mk = marks.Maker(pdf, color.image if color else None)
            now = now or datetime.datetime.now()
            name = name or os.path.splitext(os.path.basename(src))[0]
            count = len(pdf.pages)
            for i, page in enumerate(pdf.pages):
                marks.stamp_page(pdf, page, *(at or (i + 1, count)), elements, mk, name, w.inks(i), w.page_depth[i], now)
            if to_cmyk:
                pdf.remove_unreferenced_resources()
            write(pdf, tmp)
        os.replace(tmp, dst)
    finally:
        doc.close()
        if os.path.exists(tmp):
            os.remove(tmp)
    return rep


def one(act, src, dst, name, find, progress):
    """Одно действие. Возвращает (что сделано, предупреждения); None — менять было нечего, dst не создан."""
    do = act['do']
    if do in ('cmyk', 'marks'):
        rep = process(src, dst, act.get('elements', []), do == 'cmyk', act.get('profile'), act.get('black', .15), progress, name=name)
        return 'RGB → CMYK' if do == 'cmyk' else 'Шкала и подписи', rep.warnings
    if do == 'subset':
        try:
            got = fonts.subset(src, dst, progress)
        except ValueError as e:
            raise PdfError(f'Шрифты не тронуты: {e}.')
        return ('Subset: ' + ', '.join(got) if got else None), []
    pdf, doc = open_pair(src)
    try:
        with pdf:
            if do == 'embed':
                got, bad = fonts.embed(pdf, doc)
                if got: write(pdf, dst)
                return ('Встроены шрифты: ' + ', '.join(got) if got else None), bad
            if do == 'over':
                o = over.Overprint(pdf, act['least'], progress)
                n = o.run()
                if n: write(pdf, dst)
                return (f'Оверпринт чёрного: {n}' if n else None), \
                    ['есть чёрный в RGB, он не тронут: сначала переведите файл в CMYK'] if o.rgb else []
            r = impose.Runner(pdf, name, find)
            try:
                r.run(act['steps'], progress)
            except impose.StepError as e:
                raise PdfError(f'«{act["name"]}»: {e}.')
            write(pdf, dst)
            return act['name'], r.warnings
    finally:
        doc.close()


class Run:
    """Действия по порядку: файл переходит от шага к шагу, разметка копится и ставится последней."""
    def __init__(self, src, name, find, tmp, progress):
        self.cur, self.name, self.find, self.tmp, self.progress = src, name, find, tmp, progress
        self.done, self.warn, self.log, self.on, self.made, self.known = [], [], [], None, [], {}

    def warned(self, ws):
        self.warn += [x for x in ws if x not in self.warn]

    def act(self, a):
        t = os.path.join(self.tmp, f'{os.getpid()}-{len(self.made)}.step')
        self.made.append(t)
        d, w = one(a, self.cur, t, self.name, self.find, self.progress)
        self.warned(w)
        if d:
            self.done.append(d)
            self.cur = t
            keep = {'over': ('rgb', 'needs', 'spots', 'nspots', 'ink', 'fonts', 'pages', 'width', 'height'), 'embed': ('rgb', 'needs', 'spots', 'nspots', 'ink')}
            self.known = {k: v for k, v in self.known.items() if k in keep.get({'subset': 'embed'}.get(a['do'], a['do']), ())}
        return d

    def fact(self, k):
        """Признак файла, какой он сейчас, после уже сделанных шагов."""
        if k == 'name': return self.name
        if k == 'folder': return self.env['folder']
        f = self.known
        if k in ('rgb', 'needs', 'spots', 'nspots', 'ink') and 'rgb' not in f:
            rep, inks = analyze(self.cur, self.progress)
            f.update(rgb=rep.has_rgb, needs=rep.needs, spots=rep.spots, nspots=len(rep.spots), ink=sorted({n for p in inks for n in p} | set(rep.spots)))
        elif k not in f:
            with fitz.open(self.cur) as d:
                r = d[0].rect
                f.update(pages=len(d), width=r.width / marks.MM, height=r.height / marks.MM)
                if k == 'fonts': f['fonts'] = fonts.summary(d)['missing']
        return f[k]

    def walk(self, nodes):
        e = self.env
        for a in nodes:
            do, text = a['do'], rules.describe(a, e['items'], e['els'])
            if do == 'if':
                yes = rules.answer(a, self.fact)
                self.log.append(f'{text}: {"да" if yes else "нет"}')
                self.walk(a['then'] if yes else a['else'])
                continue
            if do == 'stop': raise PdfError(a['text'].strip())
            if do == 'say': self.warned([a['text'].strip()])
            elif do == 'put':
                self.on += [m['id'] for m in rules.find_marks(a, e['els'])[0] if m['id'] not in self.on]
            elif do == 'unput': self.on = []
            else:
                if do == 'size':
                    b = rules.find_button(a, e['items'])
                    a = dict(do='quite', name=b['name'], steps=b['steps'])
                elif do == 'cmyk': a = dict(do='cmyk', profile=e['profiles'][a['profile']] if a['profile'] else e['profile'], black=e['black'])
                elif do == 'over': a = dict(do='over', least=a['least'] / 100)
                if do == 'cmyk' and not self.fact('needs') or not self.act(a): text += ' (менять нечего)'
            self.log.append(text)

    def play(self, a):
        """Действие с условиями. env: els, on, items, profiles, profile, black, folder, burn."""
        self.env = e = a['env']
        why = rules.trouble(a['steps'], e['items'], e['els'], e['profiles'])
        if why: raise PdfError(f'действие «{a["name"]}»: {why}.')
        self.on = list(e['on'])
        self.walk(a['steps'])
        if e.get('burn') and self.on:                  # пакет: шкала и подписи пишутся в файл, в окне они остаются подвижными
            self.act(dict(do='marks', elements=[m for m in e['els'] if m['id'] in self.on], profile=e['profile']))


def run(src, dst, acts, name, find=lambda p: None, tmp=None, progress=None):
    """Действия по порядку, результат в dst. Рабочие файлы лежат в tmp. Возвращает dict(done, warnings, log, on)."""
    if os.path.abspath(src).lower() == os.path.abspath(dst).lower():
        raise PdfError('Нельзя записать результат поверх исходного файла. Выберите другое имя.')
    r = Run(src, name, find, tmp or os.path.dirname(dst), progress or (lambda *a: None))
    try:
        for a in acts:
            (r.play if a['do'] == 'play' else r.act)(a)
        shutil.copyfile(r.cur, dst + '.part')
        os.replace(dst + '.part', dst)
    finally:
        for t in r.made + [dst + '.part']:
            if os.path.exists(t): os.remove(t)
    return dict(done=r.done, warnings=r.warn, log=r.log, on=r.on)


# ---------- показ: формы и места с RGB ----------
def single(src, page, dst):
    """Одна страница отдельным файлом."""
    with pikepdf.open(src) as a, pikepdf.new() as b:
        b.pages.append(a.pages[page])
        write(b, dst)


def spot_colours(pdf, doc):
    """Запасной цвет каждого пантона в CMYK, чтобы показать его на экране."""
    w = convert.Worker(pdf, doc)
    w.run()
    out = {}
    for n, o in w.spot_cs.items():
        try:
            c = w.cs(o[2])
            v = [float(x) for x in convert.fn_eval(o[3], 1.0)]
            if c.kind == 'gray': v = [0, 0, 0, 1 - v[0]]
            elif c.kind == 'lab': v = [v[0] / 100] * 3
            if len(v) == 3:
                k = 1 - max(v)
                v = [1 - x - k for x in v] + [k]
            out[n] = tuple(min(max(x, 0), 1) for x in v)
        except Exception:
            continue
    return out


def page_file(src, page, count, elements, profile, name, dst):
    """Страница с тем, что поставлено на лист, — для цветоделения. Возвращает цвета пантонов."""
    t = dst + '.one'
    try:
        single(src, page, t)
        process(t, dst, elements, False, profile, name=name, at=(page + 1, count))
    finally:
        if os.path.exists(t): os.remove(t)
    pdf, doc = open_pair(dst)
    with pdf, doc:
        return spot_colours(pdf, doc)


class Paint:
    """Вместо профиля: любой RGB становится одним и тем же цветом."""
    def __init__(self, v):
        self.v = v

    def image(self, im, icc=None):
        return Image.new('CMYK', im.size, tuple(int(x * 255) for x in self.v))

    def rgb(self, v, icc=None):
        return self.v

    lab = rgb


def rgb_mask(src, page, dst, side=1600):
    """Где на странице видно RGB: она дважды красится в разные цвета, отличие и есть RGB. Возвращает долю листа."""
    t, shots = dst + '.one', []
    try:
        single(src, page, t)
        for v in ((0, 0, 0, 0), (0, 1, 0, 0)):
            pdf, doc = open_pair(t)
            with pdf, doc:
                convert.Worker(pdf, doc, Paint(v), convert=True, black=None).run()
                b = io.BytesIO()
                pdf.save(b)
            with fitz.open('pdf', b.getvalue()) as d:
                k = side / max(d[0].rect.width, d[0].rect.height)
                p = d[0].get_pixmap(matrix=fitz.Matrix(k, k), alpha=False)
                shots.append(np.frombuffer(p.samples, np.uint8).reshape(p.height, p.width, 3).astype(int))
    finally:
        if os.path.exists(t): os.remove(t)
    hit = np.abs(shots[0] - shots[1]).max(axis=2) > 12
    a = np.zeros(hit.shape + (4,), np.uint8)
    a[hit] = (255, 0, 160, 120)
    a[~hit] = (20, 20, 20, 150)
    Image.fromarray(a, 'RGBA').save(dst, 'PNG')
    return float(hit.mean())
