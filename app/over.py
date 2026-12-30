"""Оверпринт чёрного: чистый K от заданного процента печатается поверх других красок, без выворотки.

Берутся текст, заливки, обводки и однобитные картинки, где C, M и Y равны нулю. Составной чёрный, картинки,
градиенты и чёрный в RGB не трогаются. Чёрный из DeviceGray заменяется на 0 0 0 K: серое по правилам PDF
выбивает фон даже с включённым оверпринтом. Всё, что было с оверпринтом в файле, так и остаётся.
"""
import pikepdf
from pikepdf import Array, Dictionary, Name, Operator
from convert import CMYK, GRAY, RGB, Worker

I = pikepdf.ContentStreamInstruction
PATH = {'m', 're', 'l', 'c', 'v', 'y', 'h'}
FILL, STROKE, BOTH = {'f', 'F', 'f*'}, {'S', 's'}, {'B', 'B*', 'b', 'b*'}
TEXT = {'Tj', 'TJ', "'", '"'}
START = (False, False, 0)                          # OP (обводка), op (заливка), OPM


class Ink:
    """Текущий цвет заливки или обводки."""
    __slots__ = ('c', 'space', 'v', 'forced')

    def __init__(self, c=GRAY, space=Name.DeviceGray, v=(0.,), forced=False):
        self.c, self.space, self.v, self.forced = c, space, v, forced

    def black(self, least):
        """Сколько K, если это чистый чёрный; иначе None."""
        c, v = self.c, self.v
        if v is None: return None
        if c.kind == 'gray' and len(v) == 1: k = 1 - v[0]
        elif c.kind == 'cmyk' and len(v) == 4 and max(v[:3]) < .005: k = v[3]
        elif c.kind == 'sep' and list(c.names) == ['Black'] and len(v) == 1: k = v[0]
        else: return None
        return k if k >= least - 1e-6 else None


class Overprint:
    def __init__(self, pdf, least=.98, progress=None):
        self.pdf, self.least, self.progress = pdf, least, progress or (lambda *a: None)
        self.count, self.rgb = 0, 0
        self.spaces = Worker(pdf, None)
        self.made, self.source = {}, {}

    def run(self):
        n = len(self.pdf.pages)
        for i, page in enumerate(self.pdf.pages):
            self.progress(i, n)
            if '/Resources' not in page.obj:
                page.obj.Resources = page.resources if '/Parent' in page.obj else Dictionary()
            was = self.count
            out = self.content(page, page.obj.Resources, (Ink(), Ink()), START)
            if self.count > was or out[1]:
                page.obj.Contents = self.pdf.make_stream(pikepdf.unparse_content_stream(out[0]))
        return self.count

    def form(self, x, res, inks, orig):
        """Форма рисуется с цветом, который был снаружи, поэтому для другого цвета делается своя копия."""
        k = tuple((i.black(self.least), i.c.kind) for i in inks) + orig
        key = x.objgen
        done = self.made.setdefault(key, {})
        if k in done: return done[k]
        if key not in self.source: self.source[key] = x.read_bytes()
        f = x
        if done:
            f = self.pdf.make_stream(self.source[key])
            for n, v in x.items():
                if n not in ('/Length', '/Filter', '/DecodeParms'): f[n] = v
        done[k] = f
        out, changed = self.content(self.pdf.make_stream(self.source[key]), x.get('/Resources', res), inks, orig)
        if changed: f.write(pikepdf.unparse_content_stream(out))
        return f

    def content(self, src, res, inks, orig):
        res = res if res is not None else Dictionary()
        out, stack, changed = [], [], False
        ink, now, mode, start = [Ink(i.c, i.space, i.v, i.forced) for i in inks], orig, 0, None
        egs, xo = res.get('/ExtGState', Dictionary()), res.get('/XObject', Dictionary())

        def need(fill, stroke, at=None):
            """Включить нужный оверпринт перед рисованием; at — место перед началом контура."""
            nonlocal now, changed
            b = [ink[0].black(self.least) if fill else None, ink[1].black(self.least) if stroke else None]
            want = (orig[0] or b[1] is not None, orig[1] or b[0] is not None, 1 if b != [None, None] else orig[2])
            add = []
            if want != now:
                n = Name('/PlateOver%d%d%d' % want)
                if '/ExtGState' not in res: res.ExtGState = Dictionary()
                if n not in res.ExtGState: res.ExtGState[n] = Dictionary(OP=want[0], op=want[1], OPM=want[2])
                add.append(I([n], Operator('gs')))
                now = want
            for s in (0, 1):
                if b[s] is not None and ink[s].c.kind != 'sep' and (ink[s].c is not CMYK) and not ink[s].forced:
                    add.append(I([0, 0, 0, round(b[s], 4)], Operator('kK'[s])))
                    ink[s] = Ink(ink[s].c, ink[s].space, ink[s].v, True)
            if b != [None, None] and (b[0] is not None and not orig[1] or b[1] is not None and not orig[0]): self.count += 1
            for s, use in ((0, fill), (1, stroke)):
                if use and ink[s].c.kind == 'rgb' and ink[s].v and max(ink[s].v) < .1: self.rgb += 1
            if add:
                changed = True
                if at is None: out.extend(add)
                else: out[at:at] = add

        for ins in pikepdf.parse_content_stream(src):
            op, a = str(ins.operator), ins.operands
            if op in PATH:
                if start is None: start = len(out)
            elif op in FILL or op in STROKE or op in BOTH:
                need(op not in STROKE, op not in FILL, start if start is not None else None)
                start = None
            elif op == 'n':
                start = None
            elif op == 'q':
                stack.append((list(ink), orig, now, mode))
            elif op == 'Q':
                if stack: ink, orig, now, mode = stack.pop(); ink = list(ink)
            elif op in ('g', 'G', 'k', 'K', 'rg', 'RG'):
                c, sp = {'g': (GRAY, Name.DeviceGray), 'k': (CMYK, Name.DeviceCMYK), 'r': (RGB, Name.DeviceRGB)}[op[0].lower()]
                if '/ColorSpace' in res: c = self.spaces.cs(sp, res)
                ink[op.isupper()] = Ink(c, sp, tuple(float(x) for x in a))
            elif op in ('cs', 'CS'):
                c = self.spaces.cs(a[0], res)
                v = {'gray': (0.,), 'cmyk': (0., 0., 0., 1.), 'rgb': (0., 0., 0.)}.get(c.kind, (1.,) * c.n if c.kind == 'sep' else None)
                ink[op == 'CS'] = Ink(c, a[0], v)
            elif op in ('sc', 'scn', 'SC', 'SCN'):
                s = op in ('SC', 'SCN')
                if ink[s].forced:                  # цвет был подменён на CMYK, возвращаем его пространство
                    out.append(I([ink[s].space], Operator('CS' if s else 'cs')))
                v = None if len(a) and isinstance(a[-1], Name) else tuple(float(x) for x in a)
                ink[s] = Ink(ink[s].c, ink[s].space, v)
            elif op == 'Tr':
                mode = int(a[0])
            elif op in TEXT:
                if mode % 4 != 3: need(mode % 4 in (0, 2), mode % 4 in (1, 2))
            elif op == 'gs' and a[0] in egs:
                g = egs[a[0]]
                if any(k in g for k in ('/OP', '/op', '/OPM')):
                    def put(t):
                        P = bool(g.OP) if '/OP' in g else t[0]
                        return P, bool(g['/op']) if '/op' in g else P if '/OP' in g else t[1], int(g.get('/OPM', t[2]))
                    orig, now = put(orig), put(now)
            elif op == 'Do':
                x = xo.get(a[0])
                if x is not None and str(x.get('/Subtype')) == '/Form':
                    need(False, False)
                    f = self.form(x, res, ink, orig)
                    if f is not x:
                        n = Name('/PlateF%d' % f.objgen[0])
                        res.XObject[n] = f
                        out.append(I([n], Operator('Do'))); changed = True
                        continue
                else:
                    need(x is not None and bool(x.get('/ImageMask', False)), False)
            elif op == 'INLINE IMAGE':
                d = ins.iimage.obj
                need(bool(d.get('/IM', d.get('/ImageMask', False))), False)
            elif op == 'sh':
                need(False, False)
            out.append(ins)
        return out, changed
