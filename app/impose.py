"""Шаги Quite Imposing: размер страницы, обрезка и поля, поворот, лист, подложки, маска, надпись.

Параметры берутся такими, какими их записал сам Quite (qiplusmemory5.xml), и считаются по тем же правилам:
страница при смене размера центрируется, подрезка двигает только рамку, лист меньше страницы увеличивается.
Незнакомый параметр — отказ, а не догадка: на пластине ошибка дороже.
"""
import datetime
import os
import re
import pikepdf
from pikepdf import Array, Dictionary, Name
from marks import ALL_CS, MM, form, mul, page_box, page_rotation, rotated, text_path_ops, view_matrix

EPS = .02
EDGES = {'Left': 'слева', 'Right': 'справа', 'Top': 'сверху', 'Bottom': 'снизу'}
FONTS = {'TR': ('Times New Roman', False)}


class StepError(Exception):
    pass


def num(p, k, d=0.0):
    try:
        return float(p.get(k, d) or 0)
    except (TypeError, ValueError):
        raise StepError(f'непонятное значение {k}={p.get(k)!r}')


def on(p, k):
    return p.get(k, '0') not in ('0', '', None)


def mm(v):
    return f'{v / MM:.1f}'.rstrip('0').rstrip('.')


# ---------- проверка и описание ----------
def problem(cmd, p):
    """Почему шаг нельзя повторить точно; None — можно."""
    try:
        r = (p.get('Source') or {}).get('Range') or {} if isinstance(p.get('Source'), dict) else {}
        if r.get('RangeType', 'AllDoc') != 'AllDoc' or r.get('EvenOdd', 'Both') not in ('Both', 'Even', 'Odd'):
            return 'работает не со всеми страницами'
        if cmd == 'PageSizes':
            if p.get('WhatSize') != 'Custom' or p.get('Scale', 'None') != 'None' or p.get('Action', 'AllSame') != 'AllSame':
                return 'смена размера с масштабом'
            if p.get('Rotate', 'None') not in ('None', 'CW', 'CCW') or not num(p['FixedSize'], 'Width') or not num(p['FixedSize'], 'Height'):
                return 'незнакомая смена размера'
        elif cmd == 'TrimAndShift':
            if p.get('Shift', 'None') != 'None' or p.get('Normalise', 'No') != 'No':
                return 'сдвиг содержимого'
            if p.get('Trim', 'None') not in ('None', 'Bigger', 'Smaller') or p.get('TrimEdge', 'Left') not in EDGES:
                return 'незнакомая подрезка'
            num(p, 'TrimBy')
        elif cmd == 'PageTools':
            if p.get('Action') != 'RotatePages' or p.get('Orientation', 'All') != 'All' or p.get('Rotate') not in ('R0', 'R90', 'R180', 'R270'):
                return 'незнакомое действие со страницами'
        elif cmd == 'Nup':
            if any(on(p, k) for k in ('UseScale', 'UseMgn', 'CropMarks', 'Frames', 'Trim', 'EvenMirrorHorizontal', 'EvenMirrorVertical')) \
                    or p.get('DoubleSideMode', 'None') != 'None' or num(p, 'HSpace') or num(p, 'VSpace'):
                return 'раскладка с масштабом, полями, рамками или метками'
            g = p.get('Page') or {}
            if g.get('Type') == 'Background':
                if any(on(g, k) for k in ('From', 'To', 'Repeat')) or not g.get('Path'):
                    return 'фон из части файла'
            elif not num(g, 'Width') or not num(g, 'Height'):
                return 'не указан размер листа'
            if p.get('PageOrientation', 'Best') not in ('Best', 'Wide', 'Tall'):
                return 'незнакомая ориентация листа'
        elif cmd == 'StickOnPages':
            if p.get('ScaleMode', 'Fixed') != 'Fixed' or p.get('Range', 'AllDoc') not in ('AllDoc', 'SubDoc') or not p.get('Path'):
                return 'незнакомая накладка страниц'
            if p.get('Rotate', 'R0') not in ('R0', 'R90', 'R180', 'R270'):
                return 'незнакомый поворот накладки'
            for k in ('ScaleBy', 'XOff', 'YOff', 'FromPage', 'ToPage'): num(p, k)
        elif cmd == 'AddMaskingTape':
            if len(p.get('XYWHList', '').split()) % 4 or not p.get('XYWHList', '').split():
                return 'незнакомая маска'
            colour(p.get('MaskColour'), (0, 0, 0, 0))
        elif cmd == 'AddNumbers':
            if p.get('Font') not in FONTS or p.get('Rotate', 'R0') != 'R0' or p.get('EveryNPages', '1') != '1' or on(p, 'RegInk'):
                return 'незнакомый шрифт или вид надписи'
            colour(p.get('TextColour'), (0, 0, 0, 1))
        else:
            return f'команда {cmd}'
    except (StepError, KeyError, AttributeError, TypeError, ValueError) as e:
        return str(e) or 'незнакомые параметры'
    return None


def align_text(a):
    x, y = anchor(a)
    v, h = {0: 'снизу', .5: '', 1: 'сверху'}[y], {0: 'слева', .5: 'по центру', 1: 'справа'}[x]
    return (v + ' ' + h).strip()


def describe(cmd, p):
    f = lambda v: os.path.splitext(re.split(r'[\\/]', v)[-1])[0]
    if cmd == 'PageSizes':
        w, h = sheet(p['FixedSize'], p.get('FixedSizeOrientation'))
        return f'размер страницы {mm(w)} × {mm(h)} мм, по центру' + (', с поворотом если нужно' if p.get('Rotate', 'None') != 'None' else '')
    if cmd == 'TrimAndShift':
        return f'{"добавить" if p.get("Trim") == "Bigger" else "отрезать"} {mm(num(p, "TrimBy"))} мм {EDGES[p.get("TrimEdge")]}'
    if cmd == 'PageTools':
        return 'повернуть на ' + {'R0': '0°', 'R90': '90° влево', 'R180': '180°', 'R270': '90° вправо'}[p['Rotate']]
    if cmd == 'Nup':
        g = p['Page']
        s = f'на фон «{f(g["Path"])}»' if g.get('Type') == 'Background' else 'на лист {} × {} мм'.format(*map(mm, sheet(g, p.get('PageOrientation'))))
        return s + ', ' + align_text(p.get('SheetAlign', 'C'))
    if cmd == 'StickOnPages':
        o = [f'{mm(num(p, k))} мм' for k in ('XOff', 'YOff') if num(p, k)]
        return f'подложка «{f(p["Path"])}», {align_text(p.get("Align", "C"))}' + (', отступ ' + ' и '.join(o) if o else '')
    if cmd == 'AddMaskingTape':
        v = [float(x) for x in p['XYWHList'].split()]
        return f'плашка {mm(v[2])} × {mm(v[3])} мм, {align_text(p.get("Origin", "BL"))}'
    return 'надпись «' + ' '.join((p.get('Before', '') + p.get('After', '')).split()) + '»'


# ---------- мелочи ----------
def anchor(a):
    a = (a or 'C').upper()
    return 0 if 'L' in a else 1 if 'R' in a else .5, 1 if 'T' in a else 0 if 'B' in a else .5


def sheet(g, orient=None):
    w, h = num(g, 'Width'), num(g, 'Height')
    return (max(w, h), min(w, h)) if orient == 'Wide' else (min(w, h), max(w, h)) if orient == 'Tall' else (w, h)


def colour(t, default):
    """Цвет Quite → операторы заливки; второй результат — нужна ли краска All."""
    if not t:
        return ' '.join(f'{v:g}' for v in default) + ' k', False
    k, *v = t.split()
    v = [float(x) for x in v]
    if k == 'Registration':
        return f'/CSAll cs {v[0] if v else 1:g} scn', True
    if (k, len(v)) not in (('DeviceCMYK', 4), ('DeviceGray', 1), ('DeviceRGB', 3)):
        raise StepError(f'незнакомый цвет {t}')
    return ' '.join(f'{x:g}' for x in v) + {4: ' k', 1: ' g', 3: ' rg'}[len(v)], False


def cm(m):
    return ' '.join(f'{v:.5f}'.rstrip('0').rstrip('.') or '0' for v in m) + ' cm'


def view(page):
    return view_matrix(page_box(page), page_rotation(page))


def set_view(pdf, page, rect):
    """Новая видимая рамка, заданная в координатах видимой страницы. MediaBox только растёт, как у Quite."""
    m, _, _ = view(page)
    pts = [(x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]) for x, y in ((rect[0], rect[1]), (rect[2], rect[3]))]
    b = [min(pts[0][0], pts[1][0]), min(pts[0][1], pts[1][1]), max(pts[0][0], pts[1][0]), max(pts[0][1], pts[1][1])]
    if b[2] - b[0] < 1 or b[3] - b[1] < 1:
        raise StepError('после подрезки от страницы ничего не остаётся')
    a = page_box(page, 'media')
    page.obj.MediaBox = Array([round(v, 4) for v in (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))])
    page.obj.CropBox = Array([round(v, 4) for v in b])
    for k in ('/TrimBox', '/BleedBox', '/Thumb'):
        if k in page.obj:
            del page.obj[k]


def turn(page, ccw):
    page.obj.Rotate = (page_rotation(page) - ccw) % 360


def unbalanced(page):
    d = low = 0
    try:
        for ins in pikepdf.parse_content_stream(page, 'q Q'):
            d += 1 if str(ins.operator) == 'q' else -1
            low = min(low, d)
    except pikepdf.PdfError:
        return 0, 0
    return -low, d - low


def as_form(pdf, page):
    """Видимая часть страницы → форма, у которой левый нижний угол в нуле. Возвращает (форма, ширина, высота)."""
    if float(page.obj.get('/UserUnit', 1)) != 1:
        raise StepError('страница с масштабом UserUnit, такой файл сначала пересохраните')
    m, w, h = view(page)
    det = m[0] * m[3] - m[1] * m[2]
    inv = (m[3] / det, -m[1] / det, -m[2] / det, m[0] / det)
    inv += (-(m[4] * inv[0] + m[5] * inv[2]), -(m[4] * inv[1] + m[5] * inv[3]))
    before, after = unbalanced(page)
    c = page.obj.get('/Contents')
    parts = [c] if isinstance(c, pikepdf.Stream) else list(c) if c is not None else []
    data = b'q\n' * before + b'\n'.join(s.read_bytes() for s in parts) + b'\nQ' * after
    d = dict(Type=Name.XObject, Subtype=Name.Form, BBox=Array(page_box(page)), Matrix=Array([round(v, 6) for v in inv]),
             Resources=page.obj.get('/Resources') or page.resources)
    if '/Group' in page.obj:
        d['Group'] = page.obj.Group
    return pdf.make_indirect(pdf.make_stream(data, **d)), w, h


def add_over(pdf, page, items):
    """Поставить поверх страницы готовые куски: (операторы в видимых координатах, формы, нужна ли All)."""
    m, _, _ = view(page)
    res = page.obj.get('/Resources') or page.resources
    own = Dictionary({k: v for k, v in res.items()})
    xo = Dictionary({k: v for k, v in res.get('/XObject', Dictionary()).items()})
    ops = ''
    for text, forms, all_ink in items:
        r = Dictionary(XObject=Dictionary({k: v for k, v in forms.items()}))
        if all_ink:
            r.ColorSpace = Dictionary(CSAll=ALL_CS(pdf))
        _, w, h = view(page)
        f = pdf.make_indirect(form(pdf, text, [0, 0, w, h], r))
        i = len(xo.keys())
        while f'/Quite{i}' in xo:
            i += 1
        xo[f'/Quite{i}'] = f
        ops += f'q {cm(m)} /Quite{i} Do Q\n'
    own.XObject = xo
    before, after = unbalanced(page)
    page.obj.Resources = own
    page.contents_add(pdf.make_stream(b'q\n' * (before + 1)), prepend=True)
    page.contents_add(pdf.make_stream((' Q' * (after + 1) + '\n' + ops).encode()))


def fields(t, ctx):
    n = ctx['now']

    def rep(m):
        s = m[1]
        if s == 'Doc:FileName': return ctx['name'] + '.pdf'
        if s == 'Doc:NumPages': return str(ctx['count'])
        if s.startswith('Date:'): return n.strftime(s[5:])
        return m[0]
    return re.sub(r'\[([^\[\]]+)\]', rep, t)


# ---------- выполнение ----------
class Runner:
    def __init__(self, pdf, name, find, now=None):
        self.pdf, self.name, self.find = pdf, name, find
        self.now = now or datetime.datetime.now()
        self.files, self.warnings = {}, []

    def source(self, path):
        """Страницы подложки, один раз на файл."""
        if path not in self.files:
            real = self.find(path)
            if not real:
                raise StepError('не найдена подложка ' + re.split(r'[\\/]', path)[-1])
            try:
                with pikepdf.open(real) as src:
                    self.files[path] = [(self.pdf.copy_foreign(f), w, h) for f, w, h in (as_form(src, p) for p in src.pages)]
            except pikepdf.PdfError as e:
                raise StepError(f'подложка {os.path.basename(real)} не читается: {e}')
        return self.files[path]

    def run(self, steps, progress=lambda i, n: None):
        for i, s in enumerate(steps):
            progress(i, len(steps))
            why = problem(s['cmd'], s['p'])
            if why:
                raise StepError(why)
            getattr(self, s['cmd'])(s['p'])

    def pages(self, p):
        r = (p.get('Source') or {}).get('Range') or {} if isinstance(p.get('Source'), dict) else {}
        eo = r.get('EvenOdd', 'Both')
        return [(i, x) for i, x in enumerate(self.pdf.pages) if eo == 'Both' or (i % 2 == 0) == (eo == 'Odd')]

    def PageSizes(self, p):
        W, H = sheet(p['FixedSize'], p.get('FixedSizeOrientation'))
        for _, x in self.pages(p):
            _, w, h = view(x)
            if p.get('Rotate', 'None') != 'None' and (w - h) * (W - H) < 0:
                turn(x, 90 if p['Rotate'] == 'CCW' else -90)
                w, h = h, w
            set_view(self.pdf, x, [(w - W) / 2, (h - H) / 2, (w + W) / 2, (h + H) / 2])

    def TrimAndShift(self, p):
        if p.get('Trim', 'None') == 'None':
            return
        d = num(p, 'TrimBy') * (1 if p['Trim'] == 'Bigger' else -1)
        for _, x in self.pages(p):
            _, w, h = view(x)
            r = [0, 0, w, h]
            e = p['TrimEdge']
            i = {'Left': 0, 'Bottom': 1, 'Right': 2, 'Top': 3}[e]
            r[i] += d if i > 1 else -d
            set_view(self.pdf, x, r)

    def PageTools(self, p):
        for _, x in self.pages(p):
            turn(x, int(p['Rotate'][1:]))

    def Nup(self, p):
        pdf, g = self.pdf, p['Page']
        back = self.source(g['Path']) if g.get('Type') == 'Background' else None
        W, H = back[0][1:] if back else sheet(g, p.get('PageOrientation'))
        old = list(pdf.pages)
        if any(a.get('/Subtype') != '/Link' for x in old for a in x.obj.get('/Annots', []) if isinstance(a, Dictionary)):
            self.warnings.append('комментарии и поля форм на новый лист не переносятся')
        forms = [as_form(pdf, x) for x in old]
        fit = lambda a, b, lim: max(1, min(int((a + EPS) // b), int(lim) or 9999))
        A, D = num(p, 'FitAcross'), num(p, 'FitDown')
        ax, ay = anchor(p.get('SheetAlign', 'TL'))
        i, made = 0, 0
        while i < len(forms):
            _, w, h = forms[i]
            S, T = W, H
            if not back and p.get('PageOrientation', 'Best') == 'Best' and abs(W - H) > EPS:
                over = lambda a, b: max(w - a, 0) + max(h - b, 0)          # на сколько лист мал
                if (-over(H, W), fit(H, w, A) * fit(W, h, D)) > (-over(W, H), fit(W, w, A) * fit(H, h, D)):
                    S, T = H, W
            nx, ny = fit(S, w, A), fit(T, h, D)
            same = 1
            while same < nx * ny and i + same < len(forms) and abs(forms[i + same][1] - w) < .5 and abs(forms[i + same][2] - h) < .5:
                same += 1
            S, T = max(S, w), max(T, h)
            ops, xo = '', Dictionary()
            if back:
                xo.Back = back[made % len(back)][0]
                ops += 'q /Back Do Q\n'
            x0, y0 = (S - nx * w) * ax, (T - ny * h) * ay
            for k in range(same):
                xo[f'/P{k}'] = forms[i + k][0]
                ops += f'q {cm((1, 0, 0, 1, x0 + k % nx * w, y0 + (ny - 1 - k // nx) * h))} /P{k} Do Q\n'
            pdf.add_blank_page(page_size=(S, T))
            new = pdf.pages[-1].obj
            new.MediaBox = Array([0, 0, round(S, 4), round(T, 4)])
            new.Resources = Dictionary(XObject=xo)
            new.Contents = pdf.make_stream(ops.encode())
            gr = [f[0].Group for f in forms[i:i + same] if '/Group' in f[0]]
            if gr and '/CS' in gr[0]:
                new.Group = Dictionary(Type=Name.Group, S=Name.Transparency, CS=gr[0].CS)
            i, made = i + same, made + 1
        del pdf.pages[:len(old)]
        for k in ('/Outlines', '/Dests', '/PageLabels', '/OpenAction', '/StructTreeRoot', '/MarkInfo', '/AcroForm'):
            if k in pdf.Root:
                del pdf.Root[k]                 # ссылались на старые страницы

    def StickOnPages(self, p):
        src = self.source(p['Path'])
        if p.get('Range') == 'SubDoc':
            a, b = int(num(p, 'FromPage', 1)), int(num(p, 'ToPage', 1))
            src = src[max(a, 1) - 1:max(b, a, 1)]
            if not src:
                raise StepError('в подложке нет нужной страницы')
        k, ang = num(p, 'ScaleBy', 1) or 1, int(p.get('Rotate', 'R0')[1:])
        ax, ay = anchor(p.get('Align', 'BL'))
        dx, dy = num(p, 'XOff') * (-1 if ax == 1 else 1), num(p, 'YOff') * (-1 if ay == 1 else 1)
        for n, (_, x) in enumerate(self.pages(p)):
            f, sw, sh = src[n % len(src)]
            _, w, h = view(x)
            rm, ew, eh = rotated([0, 0, sw * k, sh * k], ang)
            m = mul(mul((k, 0, 0, k, 0, 0), rm), (1, 0, 0, 1, (w - ew) * ax + dx, (h - eh) * ay + dy))
            add_over(self.pdf, x, [(f'q {cm(m)} /S Do Q', {'/S': f}, False)])

    def AddMaskingTape(self, p):
        v = [float(t) for t in p['XYWHList'].split()]
        col, a = colour(p.get('MaskColour'), (0, 0, 0, 0))
        ax, ay = anchor(p.get('Origin', 'BL'))
        for _, x in self.pages(p):
            _, w, h = view(x)
            ops = col
            for dx, dy, rw, rh in zip(*[iter(v)] * 4):
                ops += f'\n{(w - rw) * ax + dx * (-1 if ax == 1 else 1):.4f} {(h - rh) * ay + dy * (-1 if ay == 1 else 1):.4f} {rw:.4f} {rh:.4f} re f'
            add_over(self.pdf, x, [(ops, {}, a)])

    def AddNumbers(self, p):
        col, a = colour(p.get('TextColour'), (0, 0, 0, 1))
        fam, bold = FONTS[p['Font']]
        ax, ay = anchor(p.get('Align', 'TL'))
        P = self.pages(p)
        for n, (i, x) in enumerate(P):
            ctx = dict(name=self.name, count=len(self.pdf.pages), now=self.now)
            no = '' if on(p, 'NoNum') else str(int(num(p, 'FirstNum', 1)) + n // max(int(num(p, 'RepeatNumber', 1)), 1) * int(num(p, 'AdvanceNumber', 1)))
            ops, tw = text_path_ops(fields(p.get('Before', ''), ctx) + no + fields(p.get('After', ''), ctx), fam, num(p, 'Size', 12), bold)
            if not ops:
                continue
            _, w, h = view(x)
            X = w * ax + num(p, 'XOff') * (-1 if ax == 1 else 1) - tw * ax           # вертикаль считается до базовой линии
            Y = h * ay + num(p, 'YOff') * (-1 if ay == 1 else 1)
            add_over(self.pdf, x, [(f'{col}\nq 1 0 0 1 {X:.4f} {Y:.4f} cm {ops} f Q', {}, a)])
