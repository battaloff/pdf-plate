"""Проверка файла на RGB / ICC и перевод в CMYK — те же шаги, что в списке «IF FILE RGB»:
тёмный RGB → чистый чёрный, RGB/Lab → CMYK, снять ICC-метки, пространство наложения → CMYK.
Пантоны, Separation All и готовый CMYK не меняются.
"""
import glob
import io
import math
import os
import re
import zlib
import numpy as np
import fitz
import pikepdf
from PIL import Image, ImageCms
from pikepdf import Name, Array, Dictionary, Operator

fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)
Image.MAX_IMAGE_PIXELS = None
I = pikepdf.ContentStreamInstruction
ABBR = {'/RGB': '/DeviceRGB', '/G': '/DeviceGray', '/CMYK': '/DeviceCMYK', '/I': '/Indexed'}
ICC_DIRS = [r'C:\Windows\System32\spool\drivers\color',
            r'C:\Program Files (x86)\Common Files\Adobe\Color\Profiles\Recommended',
            r'C:\Program Files (x86)\Common Files\Adobe\Color\Profiles']


def cmyk_profiles():
    """{название файла: путь} CMYK-профилей печати, установленных в Windows."""
    out = {}
    for d in ICC_DIRS:
        for f in glob.glob(os.path.join(d, '*.ic[cm]')):
            try:
                with open(f, 'rb') as h:
                    head = h.read(40)
            except OSError:
                continue
            if head[16:20] == b'CMYK' and head[12:16] == b'prtr':
                out.setdefault(os.path.splitext(os.path.basename(f))[0], f)
    return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))


GOOD = ('CoatedFOGRA39', 'ISOcoated_v2_300_eci', 'ISOcoated_v2_eci', 'PSOcoated_v3')


def default_profile(profiles):
    return next((p for p in GOOD if p in profiles), next(iter(profiles), None))


# ---------- функции PDF (для градиентов и пантонов) ----------
def ps_eval(src, xs):
    toks = src.replace('{', ' { ').replace('}', ' } ').split()

    def block(i):
        out = []
        while toks[i] != '}':
            if toks[i] == '{':
                b, i = block(i + 1)
                out.append(b)
            else:
                out.append(toks[i])
            i += 1
        return out, i
    prog, _ = block(toks.index('{') + 1)
    st = list(xs)
    two = {'add': lambda a, b: a + b, 'sub': lambda a, b: a - b, 'mul': lambda a, b: a * b,
           'div': lambda a, b: a / b if b else 0, 'idiv': lambda a, b: int(a / b) if b else 0,
           'mod': lambda a, b: math.fmod(a, b) if b else 0, 'exp': lambda a, b: a ** b,
           'atan': lambda a, b: math.degrees(math.atan2(a, b)) % 360,
           'eq': lambda a, b: a == b, 'ne': lambda a, b: a != b, 'gt': lambda a, b: a > b, 'ge': lambda a, b: a >= b,
           'lt': lambda a, b: a < b, 'le': lambda a, b: a <= b,
           'and': lambda a, b: a & b, 'or': lambda a, b: a | b, 'xor': lambda a, b: a ^ b}
    one = {'neg': lambda a: -a, 'abs': abs, 'ceiling': math.ceil, 'floor': math.floor, 'round': lambda a: math.floor(a + .5),
           'truncate': int, 'cvi': int, 'cvr': float, 'sqrt': lambda a: math.sqrt(max(a, 0)),
           'sin': lambda a: math.sin(math.radians(a)), 'cos': lambda a: math.cos(math.radians(a)),
           'ln': lambda a: math.log(max(a, 1e-12)), 'log': lambda a: math.log10(max(a, 1e-12)),
           'not': lambda a: (not a) if isinstance(a, bool) else ~a}

    def run(p):
        for i, t in enumerate(p):
            if isinstance(t, list):
                continue
            if t in two:
                b, a = st.pop(), st.pop(); st.append(two[t](a, b))
            elif t in one:
                st.append(one[t](st.pop()))
            elif t == 'if':
                if st.pop():
                    run(p[i - 1])
            elif t == 'ifelse':
                run(p[i - 2] if st.pop() else p[i - 1])
            elif t == 'pop':
                st.pop()
            elif t == 'dup':
                st.append(st[-1])
            elif t == 'exch':
                st[-1], st[-2] = st[-2], st[-1]
            elif t == 'copy':
                n = int(st.pop())
                if n:
                    st.extend(st[-n:])
            elif t == 'index':
                n = int(st.pop()); st.append(st[-1 - n])
            elif t == 'roll':
                j, n = int(st.pop()), int(st.pop())
                if n:
                    j %= n
                    part = st[-n:]
                    st[-n:] = part[-j:] + part[:-j] if j else part
            elif t in ('true', 'false'):
                st.append(t == 'true')
            else:
                st.append(float(t) if '.' in t or 'e' in t.lower() else int(t))
    run(prog)
    return [float(v) for v in st]


def fn_eval(fn, x):
    """Значение функции PDF с одним входом. ValueError — вид не поддержан."""
    if isinstance(fn, Array):
        return [v for f in fn for v in fn_eval(f, x)]
    dom = [float(v) for v in fn.Domain]
    if len(dom) != 2:
        raise ValueError('функция нескольких переменных')
    x = min(max(x, dom[0]), dom[1])
    t = int(fn.FunctionType)
    if t == 2:
        c0 = [float(v) for v in fn.get('/C0', [0])]
        c1 = [float(v) for v in fn.get('/C1', [1])]
        p = x ** float(fn.N) if x > 0 else (1.0 if float(fn.N) == 0 else 0.0)
        out = [a + p * (b - a) for a, b in zip(c0, c1)]
    elif t == 3:
        b = [float(v) for v in fn.Bounds]
        e = [float(v) for v in fn.Encode]
        i = sum(x >= v for v in b)
        i = min(i, len(fn.Functions) - 1)
        lo, hi = ([dom[0]] + b)[i], (b + [dom[1]])[i]
        u = e[2 * i] if hi == lo else e[2 * i] + (x - lo) * (e[2 * i + 1] - e[2 * i]) / (hi - lo)
        out = fn_eval(fn.Functions[i], u)
    elif t == 0:
        size, bps = int(fn.Size[0]), int(fn.BitsPerSample)
        rng = [float(v) for v in fn.Range]
        n = len(rng) // 2
        enc = [float(v) for v in fn.get('/Encode', [0, size - 1])]
        dec = [float(v) for v in fn.get('/Decode', rng)]
        bits = np.unpackbits(np.frombuffer(fn.read_bytes(), np.uint8))
        u = enc[0] + (x - dom[0]) * (enc[1] - enc[0]) / ((dom[1] - dom[0]) or 1)
        u = min(max(u, 0), size - 1)
        i = min(int(u), max(size - 2, 0))

        def smp(i, j):
            o = (i * n + j) * bps
            return int(''.join(map(str, bits[o:o + bps])), 2) / (2 ** bps - 1)
        out = []
        for j in range(n):
            a = smp(i, j); b = smp(min(i + 1, size - 1), j)
            out.append(dec[2 * j] + (a + (u - i) * (b - a)) * (dec[2 * j + 1] - dec[2 * j]))
    elif t == 4:
        out = ps_eval(fn.read_bytes().decode('latin1'), [x])
    else:
        raise ValueError(f'функция типа {t}')
    if '/Range' in fn:
        r = [float(v) for v in fn.Range]
        out = [min(max(v, r[2 * i]), r[2 * i + 1]) for i, v in enumerate(out)]
    return out


REWRITE = re.compile(rb'(?<![A-Za-z])(rg|RG|cs|CS|scn?|SCN?|BI)(?![A-Za-z])')      # после них команды могут замениться


class Report:
    def __init__(self):
        self.rgb_vector = 0        # сколько раз в тексте и векторе задан цвет RGB/Lab
        self.rgb_images = 0
        self.rgb_shadings = 0
        self.rgb_groups = 0
        self.icc = 0               # объектов CMYK/серых с ICC-меткой
        self.intent = False
        self.spots = []
        self.warnings = []

    @property
    def has_rgb(self):
        return bool(self.rgb_vector or self.rgb_images or self.rgb_shadings or self.rgb_groups or self.intent)

    @property
    def needs(self):
        return self.has_rgb or bool(self.icc)

    def warn(self, t):
        if t not in self.warnings:
            self.warnings.append(t)

    def text(self):
        p = []
        if self.rgb_images: p.append(f'картинок RGB: {self.rgb_images}')
        if self.rgb_vector: p.append(f'цветов RGB в тексте и векторе: {self.rgb_vector}')
        if self.rgb_shadings: p.append(f'градиентов RGB: {self.rgb_shadings}')
        if self.rgb_groups: p.append(f'наложений в RGB: {self.rgb_groups}')
        if self.intent: p.append('профиль вывода RGB')
        if self.icc: p.append(f'ICC-меток на CMYK и сером: {self.icc}')
        return ', '.join(p)


class Color:
    """Цветовые преобразования через ICC (относительный колориметрический + компенсация чёрной точки, как в Adobe)."""

    def __init__(self, profile):
        self.dst = ImageCms.getOpenProfile(profile)
        self.srgb = ImageCms.createProfile('sRGB')
        self.tr, self.cache = {}, {}

    def transform(self, icc=None, mode='RGB'):
        key = (mode, hash(icc) if icc else None)
        if key not in self.tr:
            src = self.srgb
            if mode == 'LAB':
                src = ImageCms.createProfile('LAB', 5000)
            elif icc:
                try:
                    src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
                    if src.profile.xcolor_space.strip() != 'RGB':
                        src = self.srgb
                except Exception:
                    src = self.srgb
            self.tr[key] = ImageCms.buildTransform(src, self.dst, mode, 'CMYK', renderingIntent=1,
                                                   flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
        return self.tr[key]

    def image(self, im, icc=None):
        return ImageCms.applyTransform(im, self.transform(icc, im.mode))

    def rgb(self, v, icc=None):
        px = tuple(int(round(min(max(c, 0), 1) * 255)) for c in v)
        key = (px, hash(icc) if icc else None)
        if key not in self.cache:
            out = (0, 0, 0, 0) if px == (255, 255, 255) else self.image(Image.new('RGB', (1, 1), px), icc).getpixel((0, 0))
            self.cache[key] = tuple(round(c / 255, 3) for c in out)
        return self.cache[key]

    def lab(self, v):
        im = Image.merge('LAB', [Image.new('L', (1, 1), int(round(c))) for c in
                                 (min(max(v[0], 0), 100) * 2.55, (int(round(v[1])) & 255), (int(round(v[2])) & 255))])
        return tuple(round(c / 255, 3) for c in self.image(im).getpixel((0, 0)))


class Cs:
    """Разобранное цветовое пространство."""
    __slots__ = ('kind', 'n', 'icc', 'tagged', 'obj', 'base', 'names', 'alt', 'lut')

    def __init__(self, kind, n, icc=None, tagged=False, obj=None, base=None, names=(), alt=None, lut=None):
        self.kind, self.n, self.icc, self.tagged, self.obj = kind, n, icc, tagged, obj
        self.base, self.names, self.alt, self.lut = base, names, alt, lut


GRAY, CMYK, RGB = Cs('gray', 1), Cs('cmyk', 4), Cs('rgb', 3)
UNKNOWN = Cs('unknown', 0)


class Worker:
    """convert=False — только проверка (файл не меняется), True — ещё и перевод."""

    def __init__(self, pdf, doc, color=None, convert=False, black=.15, progress=None):
        self.pdf, self.doc, self.color, self.convert = pdf, doc, color, convert
        self.black, self.progress = black, progress or (lambda *a: None)
        self.rep = Report()
        self.done, self.images, self.shadings, self.seps = {}, {}, {}, set()
        self.spot_cs, self.page_inks, self.page_depth = {}, [], []
        self.fixed_cs = {}

    # ---- цветовые пространства ----
    def cs(self, o, res=None, depth=0):
        if o is None or depth > 8:
            return UNKNOWN
        try:
            if isinstance(o, Name):
                spaces = res.get('/ColorSpace', Dictionary()) if res is not None else Dictionary()
                n = str(o) if str(o) in spaces else ABBR.get(str(o), str(o))      # краска в файле может называться и /G
                base = {'/DeviceRGB': (RGB, '/DefaultRGB'), '/DeviceCMYK': (CMYK, '/DefaultCMYK'),
                        '/DeviceGray': (GRAY, '/DefaultGray'), '/CalRGB': (RGB, ''), '/CalGray': (GRAY, '')}
                if n in base:
                    c, d = base[n]
                    if d in spaces and not isinstance(spaces[d], Name):
                        return self.cs(spaces[d], None, depth + 1)
                    return c
                if n == '/Pattern':
                    return Cs('pattern', 0)
                return self.cs(spaces[n], res, depth + 1) if n in spaces else UNKNOWN
            fam = ABBR.get(str(o[0]), str(o[0]))
            if fam == '/ICCBased':
                n = int(o[1].get('/N', 3))
                if n == 3:
                    alt = o[1].get('/Alternate')
                    if isinstance(alt, Array) and str(alt[0]) == '/Lab':
                        return self.cs(alt, res, depth + 1)
                    return Cs('rgb', 3, icc=o[1].read_bytes(), tagged=True)
                return Cs('cmyk' if n == 4 else 'gray', n, tagged=True)
            if fam == '/CalRGB': return Cs('rgb', 3, tagged=True)
            if fam == '/CalGray': return Cs('gray', 1, tagged=True)
            if fam == '/Lab': return Cs('lab', 3, tagged=True, obj=o)
            if fam == '/Indexed':
                base = self.cs(o[1], res, depth + 1)
                lut = bytes(o[3]) if isinstance(o[3], pikepdf.String) else o[3].read_bytes()
                return Cs('indexed', 1, base=base, lut=lut, obj=o)
            if fam in ('/Separation', '/DeviceN'):
                names = [str(o[1])[1:]] if fam == '/Separation' else [str(x)[1:] for x in o[1]]
                return Cs('sep', len(names), names=names, alt=self.cs(o[2], res, depth + 1), obj=o)
            if fam == '/Pattern':
                return Cs('pattern', 0, base=self.cs(o[1], res, depth + 1) if len(o) > 1 else None)
            return self.cs(o[0], res, depth + 1)
        except Exception as e:
            self.rep.warn(f'непонятное цветовое пространство: {e}')
            return UNKNOWN

    def value(self, c, v, gray, vector=True):
        """Цвет RGB/Lab → 4 числа CMYK (или 1 серое в маске прозрачности)."""
        if c.kind == 'lab':
            if gray:
                return (round(min(max(v[0] / 100, 0), 1), 4),)
            return self.color.lab(v) if self.color else (.5,) * 4
        if gray:
            return (round(.3 * v[0] + .59 * v[1] + .11 * v[2], 4),)
        if vector and self.black is not None and max(v) <= self.black:
            return (0, 0, 0, 1)
        return self.color.rgb(v, c.icc) if self.color else (.5,) * 4

    def ink(self, inks, c, v=None):
        """Какие краски даёт цвет c со значением v (None — любые)."""
        if c.kind == 'gray':
            if v is None or v[0] < 1: inks.add('Black')
        elif c.kind == 'cmyk':
            for i, n in enumerate(('Cyan', 'Magenta', 'Yellow', 'Black')):
                if v is None or (i < len(v) and v[i] > 0): inks.add(n)
        elif c.kind == 'sep':
            for i, n in enumerate(c.names):
                if n in ('All', 'None') or (v is not None and i < len(v) and v[i] <= 0): continue
                inks.add(n)
                if n not in self.spot_cs and n not in ('Cyan', 'Magenta', 'Yellow', 'Black'):
                    self.spot_cs[n] = self.spot_space(c, i)
        elif c.kind in ('rgb', 'lab'):
            inks.update(('Cyan', 'Magenta', 'Yellow', 'Black'))
        elif c.kind == 'indexed':
            n = c.base.n
            if n and c.lut:
                for i in range(0, len(c.lut) - n + 1, n):
                    self.ink(inks, c.base, [b / 255 for b in c.lut[i:i + n]])

    def spot_space(self, c, i):
        if len(c.names) == 1:
            return c.obj
        # отдельная краска из DeviceN: берём её Separation из Colorants, иначе условный серый показ
        try:
            return c.obj[4].Colorants[Name('/' + c.names[i])]
        except Exception:
            return Array([Name.Separation, Name('/' + c.names[i]), Name.DeviceCMYK,
                          Dictionary(FunctionType=2, Domain=[0, 1], C0=[0, 0, 0, 0], C1=[0, 0, 0, 1], N=1)])

    def fix_sep(self, c):
        """Пантон остаётся пантоном; меняется только его запасной цвет, если он в RGB или с ICC."""
        key = c.obj.objgen if c.obj.is_indirect else id(c.obj)
        if not self.convert or key in self.seps or c.alt is None:
            return
        self.seps.add(key)
        a = c.alt
        if a.kind == 'cmyk' and a.tagged:
            c.obj[2] = Name.DeviceCMYK
        elif a.kind == 'gray' and a.tagged:
            c.obj[2] = Name.DeviceGray
        elif a.kind == 'rgb':
            try:
                if c.n != 1: raise ValueError
                fn = self.sample(c.obj[3], lambda v: self.value(a, v, False, vector=False), 256)
                c.obj[2], c.obj[3] = Name.DeviceCMYK, fn
            except Exception:
                self.rep.warn('у краски «' + ', '.join(c.names) + '» запасной цвет в RGB (на формы не влияет)')

    def sample(self, fn, conv, n=1024, ncomp=4):
        f0 = fn[0] if isinstance(fn, Array) else fn
        d0, d1 = (float(v) for v in f0.Domain)
        rows = [conv(fn_eval(fn, d0 + (d1 - d0) * i / (n - 1))) for i in range(n)]
        data = (np.clip(np.array(rows), 0, 1) * 65535).round().astype('>u2').tobytes()
        return self.pdf.make_stream(data, FunctionType=0, Domain=[d0, d1], Range=[0, 1] * ncomp, Size=[n], BitsPerSample=16)

    # ---- объекты ----
    def shading(self, sh, res, gray, inks):
        key = (sh.objgen if sh.is_indirect else id(sh), gray)
        if key in self.shadings:
            inks |= self.shadings[key]
            return
        mine = set()
        self.shadings[key] = mine
        d = sh
        c = self.cs(d.get('/ColorSpace'), res)
        if c.kind == 'sep':
            self.fix_sep(c)
        self.ink(mine, c)
        inks |= mine
        if c.kind in ('cmyk', 'gray') and c.tagged:
            self.rep.icc += 1
            if self.convert:
                d.ColorSpace = Name.DeviceCMYK if c.kind == 'cmyk' else Name.DeviceGray
        if c.kind not in ('rgb', 'lab'):
            return
        self.rep.rgb_shadings += 1
        if not self.convert:
            return
        try:
            if '/Function' not in d:
                raise ValueError('сетка без функции')
            n = 1 if gray else 4
            fn = self.sample(d.Function, lambda v: self.value(c, v, gray, vector=False), ncomp=n)
            bg = [float(v) for v in d.Background] if '/Background' in d else None
            d.Function = fn
            d.ColorSpace = Name.DeviceGray if gray else Name.DeviceCMYK
            if bg:
                d.Background = Array([float(v) for v in self.value(c, bg, gray, vector=False)])
        except Exception as e:
            self.rep.warn(f'градиент-сетка осталась в RGB ({e}), переведите её в исходной программе')

    def pixmap(self, im):
        return fitz.Pixmap(self.doc, im.objgen[0])

    def image(self, im, res, gray, inks):
        key = im.objgen
        if key in self.images:
            inks |= self.images[key]
            return
        mine = set()
        self.images[key] = mine
        if bool(im.get('/ImageMask', False)):
            return
        try:
            self._image(im, res, gray, mine)
        except Exception as e:
            self.ink(mine, CMYK)
            self.rep.warn(f'картинка (объект {key[0]}) не обработана: {e}')
        inks |= mine

    def _image(self, im, res, gray, inks):
        jpx = '/JPXDecode' in str(im.get('/Filter'))
        c = self.cs(im.get('/ColorSpace'), res) if '/ColorSpace' in im else UNKNOWN
        if c.kind == 'unknown' and jpx:
            n = self.pixmap(im).n
            c = {1: GRAY, 3: RGB, 4: CMYK}.get(n, UNKNOWN)
        if c.kind == 'sep':
            self.fix_sep(c)
        small = int(im.Width) * int(im.Height) < 60_000_000
        if c.kind == 'cmyk' and small:
            p = self.pixmap(im)
            a = np.frombuffer(p.samples_mv, np.uint8).reshape(-1, p.n)
            self.ink(inks, c, [int(v) for v in a.max(axis=0)[:4]])
        else:
            self.ink(inks, c)
        if c.kind in ('cmyk', 'gray') and c.tagged:
            self.rep.icc += 1
            if self.convert:
                im.ColorSpace = Name.DeviceCMYK if c.kind == 'cmyk' else Name.DeviceGray
        if c.kind == 'indexed':
            b = c.base
            if b.kind in ('cmyk', 'gray') and b.tagged:
                self.rep.icc += 1
                if self.convert:
                    im.ColorSpace = Array([Name.Indexed, Name.DeviceCMYK if b.kind == 'cmyk' else Name.DeviceGray, c.obj[2],
                                           pikepdf.String(c.lut)])
            elif b.kind in ('rgb', 'lab'):
                self.rep.rgb_images += 1
                if self.convert:
                    n, out = b.n, bytearray()
                    for i in range(0, len(c.lut) - n + 1, n):
                        v = [x / 255 for x in c.lut[i:i + n]]
                        if b.kind == 'lab':
                            v = self.lab_decode(b, v)
                        out += bytes(int(round(x * 255)) for x in self.value(b, v, gray, vector=False))
                    im.ColorSpace = Array([Name.Indexed, Name.DeviceGray if gray else Name.DeviceCMYK, c.obj[2],
                                           pikepdf.String(bytes(out))])
            return
        if c.kind not in ('rgb', 'lab'):
            return
        self.rep.rgb_images += 1
        if not self.convert:
            return
        p = self.pixmap(im)
        if p.alpha or p.colorspace is None or p.colorspace.n != 3 or c.kind == 'lab':
            p = fitz.Pixmap(fitz.csRGB, p)
            if p.alpha:
                p = fitz.Pixmap(p, 0)
            c = RGB
        w, h = p.width, p.height
        rgb = Image.frombytes('RGB', (w, h), p.samples)
        mask = im.get('/Mask')
        if isinstance(mask, Array):            # прозрачность «по цвету» считается по исходным значениям RGB
            r = [int(v) for v in mask]
            a = np.asarray(rgb)
            hit = np.all([(a[..., i] >= r[2 * i]) & (a[..., i] <= r[2 * i + 1]) for i in range(3)], axis=0)
            im.Mask = self.pdf.make_stream(np.packbits(hit, axis=1).tobytes(), Type=Name.XObject, Subtype=Name.Image,
                                           Width=w, Height=h, ImageMask=True, BitsPerComponent=1)
        out = rgb.convert('L') if gray else self.color.image(rgb, c.icc)
        lossy = any(f in str(im.get('/Filter')) for f in ('/DCTDecode', '/JPXDecode'))
        for k in ('/Decode', '/DecodeParms', '/Alternates', '/SMaskInData'):
            if k in im: del im[k]
        im.Width, im.Height, im.BitsPerComponent = w, h, 8
        im.ColorSpace = Name.DeviceGray if gray else Name.DeviceCMYK
        if lossy:
            b = io.BytesIO()
            out.save(b, 'JPEG', quality=95, subsampling=0)
            im.write(b.getvalue(), filter=Name.DCTDecode)
            if not gray:                       # JPEG CMYK по традиции Adobe хранится инвертированным
                im.Decode = Array([1, 0] * 4)
        else:
            im.write(zlib.compress(out.tobytes(), 6), filter=Name.FlateDecode)

    @staticmethod
    def lab_decode(b, v):
        r = [float(x) for x in b.obj[1].get('/Range', [-100, 100, -100, 100])]
        return [v[0] * 100, r[0] + v[1] * (r[1] - r[0]), r[2] + v[2] * (r[3] - r[2])]

    def group(self, holder, res, gray):
        g = holder.get('/Group')
        if g is None or '/CS' not in g:
            return
        c = self.cs(g.CS, res)
        if c.kind in ('rgb', 'lab'):
            self.rep.rgb_groups += 1
        if self.convert and (c.kind in ('rgb', 'lab') or c.tagged):
            g.CS = Name.DeviceGray if gray or c.kind == 'gray' else Name.DeviceCMYK

    def gstate(self, gs, res, inks):
        if '/Font' in gs:
            self.font(gs.Font[0], res, inks)
        if float(gs.get('/ca', 1)) < 1 or float(gs.get('/CA', 1)) < 1:
            self.transparent = True
        bm = gs.get('/BM')
        if bm is not None and str(bm) not in ('/Normal', '/Compatible'):
            self.transparent = True
        m = gs.get('/SMask')
        if isinstance(m, Dictionary) and '/G' in m:
            self.transparent = True
            lum = str(m.get('/S')) == '/Luminosity'
            if lum and '/BC' in m and '/Group' in m.G and '/CS' in m.G.Group:
                c = self.cs(m.G.Group.CS, m.G.get('/Resources'))
                if c.kind in ('rgb', 'lab') and self.convert:
                    m.BC = Array([float(v) for v in self.value(c, [float(v) for v in m.BC], True)])
            self.form(m.G, res, lum, set())     # сама маска красок не добавляет

    def font(self, f, res, inks):
        if str(f.get('/Subtype')) == '/Type3' and '/CharProcs' in f:
            for s in f.CharProcs.values():
                self.stream(s, f.get('/Resources', res), False, inks)

    def pattern(self, p, res, gray, inks):
        if int(p.get('/PatternType', 0)) == 2:
            self.shading(p.Shading, res, gray, inks)
            if '/ExtGState' in p:
                self.gstate(p.ExtGState, res, inks)
        elif int(p.get('/PatternType', 0)) == 1:
            self.stream(p, p.get('/Resources', res), gray, inks)

    def form(self, f, res, gray, inks, state=None):
        r = f.get('/Resources', res)
        self.group(f, r, gray)
        self.stream(f, r, gray, inks, state)

    def stream(self, s, res, gray, inks, state=None):
        key = (s.objgen, gray)
        if key in self.done:
            inks |= self.done[key]
            return
        mine = set()
        self.done[key] = mine
        out, changed, _ = self.content(s, res, gray, mine, state)
        inks |= mine
        if changed and self.convert:
            s.write(pikepdf.unparse_content_stream(out))

    # ---- поток команд ----
    def commands(self, src):
        """Контуры и текст на цвет не влияют, а в векторе их миллионы: целиком поток читается, только если его придётся переписать."""
        if self.convert:
            c = src.obj.get('/Contents') if isinstance(src, pikepdf.Page) else src
            if any(REWRITE.search(s.read_bytes()) for s in (c if isinstance(c, Array) else [c] if c is not None else [])):
                return pikepdf.parse_content_stream(src)
        return pikepdf.parse_content_stream(src, 'q Q rg RG k K g G cs CS sc scn SC SCN Do gs sh Tf BI ID EI')

    def content(self, src, res, gray, inks, state=None):
        """Возвращает (команды, изменились ли, баланс q/Q)."""
        res = res if res is not None else Dictionary()
        xo, egs, pat = (res.get(k, Dictionary()) for k in ('/XObject', '/ExtGState', '/Pattern'))
        shd, fonts = res.get('/Shading', Dictionary()), res.get('/Font', Dictionary())
        out, stack, changed, depth = [], [], False, 0
        cur = list(state or (GRAY, GRAY))                 # заливка, обводка
        known, seen = {}, set()
        rep = self.rep
        setop = {4: ('k', 'K'), 1: ('g', 'G')}

        def emit(vals, s):
            out.append(I([round(float(v), 4) for v in vals], Operator(setop[len(vals)][s])))

        for ins in self.commands(src):
            op = str(ins.operator)
            a = ins.operands
            if op == 'q':
                stack.append(list(cur)); depth += 1
            elif op == 'Q':
                if stack: cur = stack.pop()
                depth -= 1
            elif op in ('rg', 'RG'):
                s = op == 'RG'
                c = self.cs(Name.DeviceRGB, res) if '/ColorSpace' in res else RGB
                cur[s] = c
                rep.rgb_vector += 1
                v = [float(x) for x in a]
                nv = self.value(c, v, gray)
                self.ink(inks, GRAY if len(nv) == 1 else CMYK, nv)
                emit(nv, s); changed = True
                continue
            elif op in ('k', 'K', 'g', 'G'):
                c = CMYK if op in 'kK' else GRAY
                cur[op in 'KG'] = c
                key = (op.lower(), tuple(map(str, a)))
                if key not in seen:
                    seen.add(key)
                    self.ink(inks, c, [float(x) for x in a])
            elif op in ('cs', 'CS'):
                s = op == 'CS'
                n = str(a[0])
                if n not in known:
                    known[n] = self.cs(a[0], res)
                c = cur[s] = known[n]
                if c.kind in ('rgb', 'lab') or (c.kind in ('cmyk', 'gray') and c.tagged):
                    if c.kind in ('cmyk', 'gray') and n not in seen:
                        rep.icc += 1; seen.add(n)
                    emit((0,) if c.kind == 'gray' or gray and c.kind != 'cmyk' else (0, 0, 0, 1), s); changed = True
                    continue
                if c.kind == 'indexed' and (c.base.kind in ('rgb', 'lab') or c.base.tagged):
                    changed = True
                    self.index(c, 0, gray, inks, emit, s)
                    continue
                if c.kind == 'sep':
                    self.fix_sep(c)
                if c.kind == 'pattern' and c.base is not None and c.base.kind in ('rgb', 'lab'):
                    if self.convert:
                        nm = Name('/CSPatGray' if gray else '/CSPatCMYK')
                        if '/ColorSpace' not in res: res.ColorSpace = Dictionary()
                        res.ColorSpace[nm] = Array([Name.Pattern, Name.DeviceGray if gray else Name.DeviceCMYK])
                        out.append(I([nm], ins.operator))
                    changed = True
                    continue
            elif op in ('sc', 'scn', 'SC', 'SCN'):
                s = op in ('SC', 'SCN')
                c = cur[s]
                if len(a) and isinstance(a[-1], Name):
                    n = str(a[-1])
                    if n in pat and (n, gray) not in seen:
                        seen.add((n, gray))
                        self.pattern(pat[n], res, gray, inks)
                    if c.base is not None and len(a) > 1:
                        v = [float(x) for x in a[:-1]]
                        if c.base.kind in ('rgb', 'lab'):
                            rep.rgb_vector += 1
                            nv = self.value(c.base, v, gray)
                            self.ink(inks, GRAY if len(nv) == 1 else CMYK, nv)
                            out.append(I([float(x) for x in nv] + [a[-1]], ins.operator)); changed = True
                            continue
                        self.ink(inks, c.base, v)
                else:
                    v = [float(x) for x in a]
                    if c.kind == 'unknown':
                        c = {1: GRAY, 3: RGB, 4: CMYK}.get(len(v), UNKNOWN)
                        if c.kind != 'rgb':
                            out.append(ins); self.ink(inks, c, v); continue
                    if c.kind in ('rgb', 'lab') and len(v) == 3:
                        rep.rgb_vector += 1
                        nv = self.value(c, v, gray)
                        self.ink(inks, GRAY if len(nv) == 1 else CMYK, nv)
                        emit(nv, s); changed = True
                        continue
                    if c.kind in ('cmyk', 'gray') and c.tagged:
                        self.ink(inks, c, v)
                        emit(v, s); changed = True
                        continue
                    if c.kind == 'indexed' and v and (c.base.kind in ('rgb', 'lab') or c.base.tagged):
                        self.index(c, int(v[0]), gray, inks, emit, s); changed = True
                        continue
                    self.ink(inks, c, v)
            elif op == 'Do':
                n = str(a[0])
                x = xo.get(n)
                if x is not None and (n, gray) not in seen:
                    seen.add((n, gray))
                    if str(x.get('/Subtype')) == '/Image':
                        if '/SMask' in x: self.transparent = True
                        self.image(x, res, gray, inks)
                    elif str(x.get('/Subtype')) == '/Form':
                        self.form(x, res, gray, inks, cur)
            elif op == 'gs':
                n = str(a[0])
                if n in egs and n not in seen:
                    seen.add(n)
                    self.gstate(egs[n], res, inks)
            elif op == 'sh':
                n = str(a[0])
                if n in shd: self.shading(shd[n], res, gray, inks)
            elif op == 'Tf':
                n = str(a[0])
                if n in fonts and ('f', n) not in seen:
                    seen.add(('f', n))
                    self.font(fonts[n], res, inks)
            elif op == 'INLINE IMAGE':
                r = self.inline(ins, res, gray, inks)
                if r is not None:
                    out.append(r); changed = True
                    continue
            out.append(ins)
        return out, changed, depth

    def index(self, c, i, gray, inks, emit, s):
        b = c.base
        v = [x / 255 for x in c.lut[i * b.n:(i + 1) * b.n]] or [0] * b.n
        if b.kind in ('rgb', 'lab'):
            self.rep.rgb_vector += 1
            v = self.value(b, self.lab_decode(b, v) if b.kind == 'lab' else v, gray)
        self.ink(inks, GRAY if len(v) == 1 else CMYK, v)
        emit(v, s)

    def inline(self, ins, res, gray, inks):
        im = ins.iimage
        d = im.obj
        if bool(d.get('/IM', d.get('/ImageMask', False))):
            return None
        c = self.cs(d.get('/CS', d.get('/ColorSpace')), res)
        base = c.base if c.kind == 'indexed' else c
        if base.kind not in ('rgb', 'lab'):
            self.ink(inks, c)
            return None
        self.rep.rgb_images += 1
        self.ink(inks, base)
        if not self.convert:
            return None
        try:
            pil = self.inline_rgb(im, d, c, base)
            out = pil.convert('L') if gray else self.color.image(pil, base.icc)
            x = self.pdf.make_stream(out.tobytes(), Type=Name.XObject, Subtype=Name.Image, Width=out.width, Height=out.height,
                                     ColorSpace=Name.DeviceGray if gray else Name.DeviceCMYK, BitsPerComponent=8)
            if '/XObject' not in res: res.XObject = Dictionary()
            i = 0
            while f'/InlCMYK{i}' in res.XObject: i += 1
            nm = Name(f'/InlCMYK{i}')
            res.XObject[nm] = x
            return I([nm], Operator('Do'))
        except Exception as e:
            self.rep.warn(f'встроенная картинка осталась в RGB: {e}')
            return None

    def inline_rgb(self, im, d, c, base):
        w, h = int(d.get('/W', d.get('/Width'))), int(d.get('/H', d.get('/Height')))
        bpc = int(d.get('/BPC', d.get('/BitsPerComponent', 8)))
        full = {'/AHx': '/ASCIIHexDecode', '/A85': '/ASCII85Decode', '/LZW': '/LZWDecode', '/Fl': '/FlateDecode',
                '/RL': '/RunLengthDecode', '/DCT': '/DCTDecode', '/CCF': '/CCITTFaxDecode'}
        flt, parms = d.get('/F', d.get('/Filter')), d.get('/DP', d.get('/DecodeParms'))
        flt = [Name(full.get(str(f), str(f))) for f in (flt if isinstance(flt, Array) else [flt])] if flt is not None else []
        data = im._data._inline_image_raw_bytes()
        if flt and str(flt[-1]) == '/DCTDecode' and len(flt) == 1:
            return Image.open(io.BytesIO(data)).convert('RGB')
        s = self.pdf.make_stream(data)
        if flt:
            s.Filter = Array(flt)
            if parms is not None:
                s.DecodeParms = parms if isinstance(parms, Array) else Array([parms])
        raw = np.frombuffer(s.read_bytes(), np.uint8)
        row = (w * c.n * bpc + 7) // 8
        raw = raw[:row * h].reshape(h, row)
        if bpc == 8:
            v = raw[:, :w * c.n]
        elif bpc == 16:
            v = raw[:, ::2][:, :w * c.n]
        else:
            bits = np.unpackbits(raw, axis=1)[:, :w * c.n * bpc].reshape(h, w * c.n, bpc)
            v = (bits * (1 << np.arange(bpc - 1, -1, -1))).sum(axis=2).astype(np.uint8)
            if c.kind != 'indexed':
                v = (v.astype(int) * 255 // (2 ** bpc - 1)).astype(np.uint8)
        if c.kind == 'indexed':
            lut = np.frombuffer(c.lut, np.uint8)
            lut = lut[:len(lut) // 3 * 3].reshape(-1, 3)
            v = lut[np.minimum(v, len(lut) - 1)]
        if base.kind == 'lab':
            raise ValueError('Lab')
        dec = d.get('/D', d.get('/Decode'))
        if dec is not None and c.kind != 'indexed' and float(dec[0]) > float(dec[1]):
            v = 255 - v
        return Image.fromarray(np.ascontiguousarray(v.reshape(h, w, 3)), 'RGB')

    def run(self):
        n = len(self.pdf.pages)
        for i, page in enumerate(self.pdf.pages):
            self.progress(i, n)
            self.transparent = False
            res = page.obj.get('/Resources')
            if res is None:
                try: res = page.resources
                except Exception: res = Dictionary()
            if self.convert and '/Resources' not in page.obj:
                page.obj.Resources = res
            inks = set()
            self.group(page.obj, res, False)
            try:
                out, changed, depth = self.content(page, res, False, inks)
                if changed and self.convert:
                    page.obj.Contents = self.pdf.make_stream(pikepdf.unparse_content_stream(out))
            except pikepdf.PdfError as e:
                depth = 0
                self.rep.warn(f'страница {i + 1}: содержимое прочитано не полностью ({e})')
            for an in page.obj.get('/Annots', []):
                ap = an.get('/AP', Dictionary()).get('/N') if isinstance(an, Dictionary) else None
                for s in ([ap] if isinstance(ap, pikepdf.Stream) else list(ap.values()) if isinstance(ap, Dictionary) else []):
                    if isinstance(s, pikepdf.Stream): self.form(s, res, False, inks)
            if self.convert and self.transparent and '/Group' not in page.obj:
                page.obj.Group = Dictionary(Type=Name.Group, S=Name.Transparency, CS=Name.DeviceCMYK)
            order = ['Cyan', 'Magenta', 'Yellow', 'Black']
            self.page_inks.append([k for k in order if k in inks] + sorted(k for k in inks if k not in order))
            self.page_depth.append(max(depth, 0))
        for oi in list(self.pdf.Root.get('/OutputIntents', [])):
            pr = oi.get('/DestOutputProfile')
            if pr is not None and int(pr.get('/N', 4)) == 3:
                self.rep.intent = True
        if self.convert:
            if self.rep.intent:
                del self.pdf.Root['/OutputIntents']
            self.cleanup()
        self.rep.spots = sorted(self.spot_cs)
        return self.rep

    def cleanup(self):
        """После перевода ICC/RGB-пространства в ресурсах уже никто не использует."""
        for o in self.pdf.objects:
            try:
                if not isinstance(o, (Dictionary, pikepdf.Stream)):
                    continue
                for r in (o.get('/Resources'), o):
                    spaces = r.get('/ColorSpace') if isinstance(r, Dictionary) else None
                    if not isinstance(spaces, Dictionary):
                        continue
                    for k in list(spaces.keys()):
                        c = self.cs(spaces[k])
                        if k in ('/DefaultRGB', '/DefaultCMYK', '/DefaultGray'):
                            del spaces[k]
                        elif c.kind in ('rgb', 'lab', 'cmyk') and c.tagged or c.kind == 'rgb':
                            spaces[k] = Name.DeviceCMYK
                        elif c.kind == 'gray' and c.tagged:
                            spaces[k] = Name.DeviceGray
            except Exception:
                continue

    def inks(self, i):
        return [(n, self.spot_cs.get(n)) for n in self.page_inks[i]]
