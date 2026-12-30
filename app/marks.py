"""Элементы, которые ставятся на лист: клин CTP, линейка, текст, названия красок, логотип.

Каждый элемент — отдельный Form XObject, на страницу он попадает только сдвигом (и поворотом),
поэтому клин сохраняет свои пиксели один в один.
Названия привязок и подстановок те же, что в PitStop.
"""
import io
import os
import sys
import datetime
import pikepdf
from pikepdf import Name, Array, Dictionary

MM = 72 / 25.4
HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')

# (доля ширины, доля высоты) от левого нижнего угла
_app = None
ANCHORS = {'LL': (0, 0), 'B': (.5, 0), 'LR': (1, 0), 'L': (0, .5), 'C': (.5, .5), 'R': (1, .5),
           'UL': (0, 1), 'T': (.5, 1), 'UR': (1, 1)}
BOXES = {'crop': '/CropBox', 'trim': '/TrimBox', 'media': '/MediaBox', 'bleed': '/BleedBox'}
PROCESS = {'Cyan': (1, 0, 0, 0), 'Magenta': (0, 1, 0, 0), 'Yellow': (0, 0, 1, 0), 'Black': (0, 0, 0, 1)}


def default_elements():
    """Точно тот набор, что в «ADD FILE NAME ON PLATES +MM NEW»."""
    text = dict(type='text', font='Yu Gothic UI', bold=True, color='ALL', tint=70, rotation=0, box='crop',
                pages='all', enabled=True)
    seps = dict(type='seps', font='Yu Gothic UI', bold=True, rotation=0, box='crop', pages='all', enabled=True,
                obj='LR', ref='LR', dx=-15.0)
    graf = dict(rotation=0, box='crop', pages='all', enabled=True)
    return [
        dict(graf, type='wedge', name='Шкала CTP', obj='LR', ref='B', dx=-50.0, dy=10.0),
        dict(text, name='Имя файла, дата, страница', size=8.0, obj='LL', ref='B', dx=-45.0, dy=10.0,
             text='POLITEXT   %Current Document Name%  %Date%   %Time%   Page - %Page Number%   '),
        dict(text, name='Страниц, дата, размер', size=20.0, obj='LL', ref='LL', dx=3.0, dy=0.0,
             text='%Page Count% p // %Date% // %Page Number% //  %Page Box Dimensions;box=Crop%  '),
        dict(seps, name='Названия красок (в цвете)', size=8.0, dy=10.0, mode='color', spots_only=False),
        dict(seps, name='Пантоны (крупно, чёрным)', size=20.0, dy=0.0, mode='black', spots_only=True),
        dict(graf, type='ruler', name='Линейка 10 мм', obj='LR', ref='LR', dx=0.0, dy=10.0),
    ]


def new_text():
    return dict(type='text', name='Свой текст', text='Текст', font='Arial', bold=False, size=14.0, color=[0, 0, 0, 100],
                tint=100, rotation=0, box='crop', pages='all', enabled=True, obj='C', ref='C', dx=0.0, dy=0.0)


def new_image(path):
    return dict(type='image', name='Логотип: ' + os.path.basename(path), path=path, width=40.0, rotation=0, box='crop',
                pages='all', enabled=True, obj='C', ref='C', dx=0.0, dy=0.0)


# ---------- страница ----------
def page_box(page, kind='crop'):
    """Рамка страницы в пунктах [x0, y0, x1, y1], пересечённая с MediaBox."""
    def norm(a):
        a = [float(v) for v in a]
        return [min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3])]
    media = norm(page.mediabox)
    box = norm({'crop': page.cropbox, 'media': page.mediabox, 'trim': page.trimbox,
                'bleed': page.obj.get('/BleedBox', page.cropbox)}[kind])
    r = [max(box[0], media[0]), max(box[1], media[1]), min(box[2], media[2]), min(box[3], media[3])]
    return r if r[2] > r[0] and r[3] > r[1] else media


def page_rotation(page):
    node, rot = page.obj, 0
    for _ in range(50):
        if '/Rotate' in node:
            rot = int(node.Rotate)
            break
        if '/Parent' not in node:
            break
        node = node.Parent
    return rot % 360


def view_matrix(box, rot):
    """Матрица «видимая страница (0,0 — левый нижний угол) → координаты PDF» и видимый размер."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if rot == 90:
        return (0, 1, -1, 0, x1, y0), h, w
    if rot == 180:
        return (-1, 0, 0, -1, x1, y1), w, h
    if rot == 270:
        return (0, -1, 1, 0, x0, y1), h, w
    return (1, 0, 0, 1, x0, y0), w, h


def mul(a, b):
    """Сначала a, потом b."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def rotated(bbox, angle):
    """Поворот бокса; возвращает (матрица, w, h), левый нижний угол результата — в нуле."""
    import math
    t = math.radians(angle)
    c, s = round(math.cos(t), 10), round(math.sin(t), 10)
    pts = [(x * c - y * s, x * s + y * c) for x in (bbox[0], bbox[2]) for y in (bbox[1], bbox[3])]
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    return (c, s, -s, c, -x0, -y0), max(p[0] for p in pts) - x0, max(p[1] for p in pts) - y0


def position(el, size, page_wh):
    """Левый нижний угол элемента на видимой странице, пт."""
    ox, oy = ANCHORS[el['obj']]
    rx, ry = ANCHORS[el['ref']]
    return (page_wh[0] * rx + el['dx'] * MM - size[0] * ox, page_wh[1] * ry + el['dy'] * MM - size[1] * oy)


def applies(el, number, count):
    return {'all': True, 'first': number == 1, 'last': number == count, 'odd': number % 2 == 1,
            'even': number % 2 == 0}[el.get('pages', 'all')]


# ---------- текст ----------
def expand(text, ctx):
    now = ctx.get('now') or datetime.datetime.now()
    rep = {'%Current Document Name%': ctx['name'], '%Date%': now.strftime('%d.%m.%Y'), '%Time%': now.strftime('%H:%M:%S'),
           '%Page Number%': str(ctx['number']), '%Page Count%': str(ctx['count'])}
    for k, v in rep.items():
        text = text.replace(k, v)
    for k, box in (('Crop', 'crop'), ('Trim', 'trim'), ('Media', 'media'), ('Bleed', 'bleed')):
        tag = f'%Page Box Dimensions;box={k}%'
        if tag in text:
            w, h = ctx['dims'][box]
            text = text.replace(tag, f'{w / MM:.1f} x {h / MM:.1f} mm'.replace('.0 ', ' '))
    return text


def text_path_ops(text, family, size, bold=True):
    """Текст кривыми: (операторы контура, ширина). Базовая линия — y=0."""
    from PyQt6.QtGui import QFont, QFontMetricsF, QGuiApplication, QPainterPath
    global _app
    if QGuiApplication.instance() is None:
        _app = QGuiApplication(sys.argv[:1])
    em = 1000
    f = QFont(family)
    f.setPixelSize(em)
    f.setBold(bool(bold))
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    path = QPainterPath()
    path.addText(0, 0, f, text)
    k = size / em
    n = lambda v: f'{v * k:.4f}'.rstrip('0').rstrip('.')
    out, i, opened = [], 0, False
    while i < path.elementCount():
        e = path.elementAt(i)
        t = e.type.value if hasattr(e.type, 'value') else int(e.type)
        if t == 0:
            if opened:
                out.append('h')
            out.append(f'{n(e.x)} {n(-e.y)} m'); opened = True
        elif t == 1:
            out.append(f'{n(e.x)} {n(-e.y)} l')
        elif t == 2:
            b, c = path.elementAt(i + 1), path.elementAt(i + 2)
            out.append(f'{n(e.x)} {n(-e.y)} {n(b.x)} {n(-b.y)} {n(c.x)} {n(-c.y)} c')
            i += 2
        i += 1
    if opened:
        out.append('h')
    return ' '.join(out).replace('-0 ', '0 '), QFontMetricsF(f).horizontalAdvance(text) * k


def ALL_CS(pdf):
    return Array([Name.Separation, Name.All, Name.DeviceCMYK,
                  Dictionary(FunctionType=2, Domain=[0, 1], C0=[0, 0, 0, 0], C1=[1, 1, 1, 1], N=1)])


ASC, DESC = .88, .22   # постоянная высота строки: базовая линия не прыгает от букв «у», «р», «g»


def form(pdf, content, bbox, res=None):
    s = pdf.make_stream(content if isinstance(content, bytes) else content.encode('latin1'))
    s.Type, s.Subtype = Name.XObject, Name.Form
    s.BBox = Array([round(float(v), 4) for v in bbox])
    s.Resources = res if res is not None else Dictionary()
    return s


class Maker:
    """Создаёт формы для одного выходного PDF; клин и логотип вставляются один раз на весь файл."""

    def __init__(self, pdf, to_cmyk=None):
        self.pdf, self.cache, self.to_cmyk = pdf, {}, to_cmyk

    def make(self, el, ctx):
        """(form, bbox) либо None, если рисовать нечего."""
        t = el['type']
        if t in ('wedge', 'ruler', 'image'):
            key = (t, el.get('path'), el.get('width'))
            if key not in self.cache:
                self.cache[key] = self.asset(t) if t != 'image' else self.image(el)
            return self.cache[key]
        if t == 'text':
            return self.text(el, expand(el['text'], ctx))
        return self.seps(el, ctx.get('inks') or [])

    def asset(self, t):
        with pikepdf.open(os.path.join(ASSETS, t + '.pdf')) as src:
            p = src.pages[0]
            bbox = [float(v) for v in p.mediabox]
            f = self.pdf.copy_foreign(src.make_indirect(p.as_form_xobject()))
        return f, bbox

    def text(self, el, text):
        lines = text.split('\n')
        size, lead, parts, width = el['size'], el['size'] * 1.2, [], 0
        for i, line in enumerate(lines):
            ops, w = text_path_ops(line, el['font'], size, el.get('bold'))
            width = max(width, w)
            if ops:
                parts.append(f'q 1 0 0 1 0 {lead * (len(lines) - 1 - i):.4f} cm {ops} f Q')
        if not parts:
            return None
        res = Dictionary()
        if el['color'] == 'ALL':
            res.ColorSpace = Dictionary(CSAll=ALL_CS(self.pdf))
            col = f'/CSAll cs {el.get("tint", 100) / 100:g} scn'
        else:
            col = ' '.join(f'{v / 100:g}' for v in el['color']) + ' k'
        return (form(self.pdf, col + '\n' + '\n'.join(parts), b := [0, -DESC * size, width, lead * (len(lines) - 1) + ASC * size],
                     res), b)

    def seps(self, el, inks):
        size, x, parts, cs = el['size'], 0, [], Dictionary()
        for i, (name, obj) in enumerate(inks):
            if name in PROCESS:
                if el.get('spots_only'):
                    continue
                col = ' '.join(map(str, PROCESS[name])) + ' k'
            else:
                cs[f'/S{i}'] = self.pdf.copy_foreign(obj) if not obj.is_owned_by(self.pdf) and obj.is_indirect else obj
                col = f'/S{i} cs 1 scn'
            ops, w = text_path_ops(name, el['font'], size, el.get('bold'))
            if el.get('mode') == 'black':          # чёрным + плашка самой краски, чтобы имя было и на её форме
                parts.append(f'q {col} {x:.4f} 0 {size * .7:.4f} {size * .7:.4f} re f Q')
                x += size * .9
                col = '0 0 0 1 k'
            parts.append(f'q {col} 1 0 0 1 {x:.4f} 0 cm {ops} f Q')
            x += w + size * .6
        if not parts:
            return None
        b = [0, -DESC * size, x - size * .6, ASC * size]
        return form(self.pdf, '\n'.join(parts), b, Dictionary(ColorSpace=cs)), b

    def image(self, el):
        path, w = el['path'], el['width'] * MM
        if os.path.splitext(path)[1].lower() in ('.pdf', '.ai'):
            with pikepdf.open(path) as src:
                p = src.pages[0]
                box = page_box(p, 'trim')
                f = self.pdf.copy_foreign(src.make_indirect(p.as_form_xobject()))
            k = w / (box[2] - box[0])
            b = [0, 0, w, (box[3] - box[1]) * k]
            return form(self.pdf, f'q {k:.6f} 0 0 {k:.6f} {-box[0] * k:.4f} {-box[1] * k:.4f} cm /L Do Q', b,
                        Dictionary(XObject=Dictionary(L=f))), b
        from PIL import Image
        im = Image.open(path)
        icc, alpha = im.info.get('icc_profile'), None
        if im.mode in ('P', 'PA', 'LA', 'RGBA'):
            im = im.convert('RGBA')
            alpha = im.getchannel('A')
            im = im.convert('RGB')
            if alpha.getextrema()[0] == 255:
                alpha = None
        if im.mode in ('1', 'L', 'I;16', 'I', 'F'):
            im, cs = im.convert('L'), Name.DeviceGray
        elif im.mode == 'CMYK':
            cs = Name.DeviceCMYK
        else:
            im, cs = self.to_cmyk(im.convert('RGB'), icc), Name.DeviceCMYK
        s = self.pdf.make_stream(im.tobytes(), Type=Name.XObject, Subtype=Name.Image, Width=im.width, Height=im.height,
                                 ColorSpace=cs, BitsPerComponent=8)
        if alpha is not None:
            s.SMask = self.pdf.make_stream(alpha.tobytes(), Type=Name.XObject, Subtype=Name.Image, Width=im.width,
                                           Height=im.height, ColorSpace=Name.DeviceGray, BitsPerComponent=8)
        h = w * im.height / im.width
        b = [0, 0, w, h]
        return form(self.pdf, f'q {w:.4f} 0 0 {h:.4f} 0 0 cm /I Do Q', b, Dictionary(XObject=Dictionary(I=s))), b


def place(page, el, made, name, number):
    """Операторы вставки формы на страницу."""
    f, bbox = made
    vm, w, h = view_matrix(page_box(page, el.get('box', 'crop')), page_rotation(page))
    rm, ew, eh = rotated(bbox, el.get('rotation', 0))
    x, y = position(el, (ew, eh), (w, h))
    m = mul(mul(rm, (1, 0, 0, 1, x, y)), vm)
    return 'q ' + ' '.join(f'{v:.5f}'.rstrip('0').rstrip('.') for v in m) + f' cm {name} Do Q\n'


def stamp_page(pdf, page, number, count, elements, maker, name, inks, depth=0, now=None):
    dims = {k: view_matrix(page_box(page, k), page_rotation(page))[1:] for k in BOXES}
    ctx = dict(name=name, number=number, count=count, dims=dims, inks=inks, now=now)
    ops, add = '', {}
    res = page.obj.get('/Resources') or page.resources
    used = set(res.get('/XObject', Dictionary()).keys())
    for i, el in enumerate(elements):
        if not el.get('enabled') or not applies(el, number, count):
            continue
        made = maker.make(el, ctx)
        if not made:
            continue
        nm = f'/PlateMark{i}'
        while nm in used:
            nm += 'x'
        used.add(nm)
        ops += place(page, el, made, nm, number)
        add[nm] = made[0]
    if not add:
        return
    # собственные Resources страницы: унаследованные или общие с другими страницами трогать нельзя
    own = Dictionary({k: v for k, v in res.items()})
    xo = Dictionary({k: v for k, v in res.get('/XObject', Dictionary()).items()})
    for k, v in add.items():
        xo[k] = v if v.is_indirect else pdf.make_indirect(v)
    own.XObject = xo
    page.obj.Resources = own
    page.contents_add(pdf.make_stream(b'q\n'), prepend=True)
    page.contents_add(pdf.make_stream((' Q' * (depth + 1) + '\n' + ops).encode()))
